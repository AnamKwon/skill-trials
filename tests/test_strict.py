import unittest

from mcp import types
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.tools import Tool
from pydantic import BaseModel, ConfigDict

from skill_trials.strict import NamedArgumentsMCPServer


class Nested(BaseModel):
    model_config = ConfigDict(extra="forbid")
    count: int


class NamedArgumentTests(unittest.IsolatedAsyncioTestCase):
    async def test_typo_rejected_before_side_effect_and_followup_succeeds(self):
        server = NamedArgumentsMCPServer("strict")
        invoked = []

        @server.tool()
        def render(resolution: int = 96) -> int:
            invoked.append(resolution)
            return resolution

        entry, = await server.list_tools()
        self.assertIs(entry.input_schema["additionalProperties"], False)
        with self.assertRaisesRegex(ValueError, "resolution"):
            await server.call_tool("render", {"resoluton": 64})
        self.assertEqual(invoked, [])
        await server.call_tool("render", {"resolution": 64})
        await server.call_tool("render", {})
        self.assertEqual(invoked, [64, 96])

    async def test_zero_named_parameters_and_reregistration(self):
        server = NamedArgumentsMCPServer("strict")
        calls = []
        server.add_tool(lambda: calls.append(0), name="run")
        entry, = await server.list_tools()
        self.assertEqual(entry.input_schema["properties"], {})
        self.assertIs(entry.input_schema["additionalProperties"], False)
        with self.assertRaises(ValueError):
            await server.call_tool("run", {"unused": 1})
        self.assertEqual(calls, [])
        await server.call_tool("run", {})
        self.assertEqual(calls, [0])
        server.remove_tool("run")
        with self.assertRaises(ToolError):
            await server.call_tool("run", {"unused": 1})

        def replacement(count: int):
            calls.append(count)

        server.add_tool(replacement, name="run")
        await server.call_tool("run", {"count": 2})
        self.assertEqual(calls, [0, 2])

    async def test_native_nested_and_typed_validation_preserved(self):
        server = NamedArgumentsMCPServer("strict")
        calls = []

        @server.tool()
        def submit(values: dict[str, int], item: Nested):
            calls.append((values, item.count))

        entry, = await server.list_tools()
        nested = entry.input_schema["properties"]["values"]
        self.assertEqual(nested["additionalProperties"]["type"], "integer")
        await server.call_tool("submit", {"values": {"any-label": 9}, "item": {"count": 2}})
        for bad in ({"values": {"key": "x"}, "item": {"count": 1}},
                    {"values": {"key": 1}, "item": {"count": 1, "extra": 8}}):
            with self.assertRaises(ToolError):
                await server.call_tool("submit", bad)
        self.assertEqual(calls, [({"any-label": 9}, 2)])

    async def test_explicitly_open_and_composed_schemas_keep_sdk_behavior(self):
        def read(fixed: str = "default") -> str:
            return fixed

        for overlay in ({"additionalProperties": True}, {"additionalProperties": {"type": "string"}},
                        {"patternProperties": {"^label-": {"type": "string"}}},
                        {"allOf": [{"type": "object"}]}):
            with self.subTest(overlay=overlay):
                tool = Tool.from_function(read)
                tool.parameters = {**tool.parameters, **overlay}
                baseline = MCPServer("original", tools=[tool])
                server = NamedArgumentsMCPServer("strict", tools=[tool])
                self.assertEqual((await baseline.list_tools())[0].input_schema,
                                 (await server.list_tools())[0].input_schema)
                self.assertEqual(await baseline.call_tool("read", {"label-one": "text"}),
                                 await server.call_tool("read", {"label-one": "text"}))

    async def test_variadic_callable_keeps_sdk_schema(self):
        def options(**kwargs: str) -> str:
            return str(len(kwargs))

        tool = Tool.from_function(options)
        baseline = MCPServer("original", tools=[tool])
        server = NamedArgumentsMCPServer("strict", tools=[tool])
        self.assertEqual((await baseline.list_tools())[0].input_schema,
                         (await server.list_tools())[0].input_schema)
        self.assertEqual(await baseline.call_tool("options", {"kwargs": "value", "x": 1}),
                         await server.call_tool("options", {"kwargs": "value", "x": 1}))

    async def test_custom_dynamic_tool_can_receive_names_outside_properties(self):
        class DynamicTool(Tool):
            async def run(self, arguments, context, convert_result=False):
                return types.CallToolResult(content=[], structured_content={"received": arguments})

        tool = DynamicTool.from_function(lambda: None, name="labels")
        server = NamedArgumentsMCPServer("strict", tools=[tool])
        entry, = await server.list_tools()
        self.assertNotIn("additionalProperties", entry.input_schema)
        result = await server.call_tool("labels", {"new-label": 3})
        self.assertEqual(result.structured_content, {"received": {"new-label": 3}})

    async def test_listing_isolated_from_other_server_using_same_registration(self):
        def read(fixed: int = 3):
            return fixed

        tool = Tool.from_function(read)
        baseline = MCPServer("original", tools=[tool])
        server = NamedArgumentsMCPServer("strict", tools=[tool])
        before = (await baseline.list_tools())[0].input_schema
        self.assertIs((await server.list_tools())[0].input_schema["additionalProperties"], False)
        self.assertEqual(before, (await baseline.list_tools())[0].input_schema)
        self.assertNotIn("additionalProperties", tool.parameters)
