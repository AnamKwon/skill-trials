"""Opt-in top-level parameter checks for Python callables registered with MCP SDK 2.0."""

from difflib import get_close_matches
from inspect import Parameter, signature

from mcp.server import MCPServer
from mcp.server.mcpserver.tools import Tool


# These are the top-level keywords in the SDK's generated argument object.
# Other schemas may accept names through patterns, compositions or custom rules.
_NAMED_SCHEMA_KEYS = {
    "type",
    "properties",
    "required",
    "title",
    "description",
    "$defs",
    "additionalProperties",
}


def _names(tool):
    if tool is None or type(tool).run is not Tool.run:
        return None
    schema = tool.parameters
    if (
        schema.get("type") != "object"
        or not isinstance(schema.get("properties"), dict)
        or schema.keys() - _NAMED_SCHEMA_KEYS
        or schema.get("additionalProperties", False) is not False
    ):
        return None
    if any(
        p.kind in (Parameter.VAR_KEYWORD, Parameter.VAR_POSITIONAL)
        for p in signature(tool.fn).parameters.values()
    ):
        return None
    return schema["properties"].keys()


class NamedArgumentsMCPServer(MCPServer):
    """Reject undeclared top-level arguments on fixed-signature SDK tools.

    Explicitly open, composed, variadic and custom-shaped schemas retain their
    SDK behavior. Nested objects and all other validation stay with the SDK.
    """

    async def list_tools(self):
        tools = await super().list_tools()
        for entry in tools:
            if _names(self._tool_manager.get_tool(entry.name)) is not None:
                entry.input_schema = {
                    **entry.input_schema,
                    "additionalProperties": False,
                }
        return tools

    async def call_tool(self, name, arguments, context=None):
        # Use the same live registration as MCPServer.call_tool in the pinned SDK.
        # This covers initial, added, removed and re-registered tools.
        names = _names(self._tool_manager.get_tool(name))
        if names is not None:
            for supplied in arguments:
                if supplied not in names:
                    hint = get_close_matches(supplied, names, n=1, cutoff=0.75)
                    detail = (
                        f"Did you mean '{hint[0]}'?"
                        if hint
                        else "Use the advertised parameter names."
                    )
                    raise ValueError("Unexpected argument. " + detail)
        return await super().call_tool(name, arguments, context)
