import asyncio
import os
from pathlib import Path
import sys
import tempfile
import unittest

from skill_trials.runtime import RuntimeFailure, connect


# Each test launches its own process and keeps its PID and fixtures in its own cwd.
SDK_SERVER = """
from mcp.server import MCPServer
from pathlib import Path
import os, sys

Path("pid").write_text(str(os.getpid()))
server = MCPServer("trial-fixture", version="1.2.3")

@server.tool()
def check(value: str) -> dict[str, str]:
    if not value:
        raise ValueError("private-fixture-error")
    return {"value": value, "argument": sys.argv[1]}

server.run(transport="stdio")
"""


# A wire-level peer controls response shapes and timing that the high-level SDK hides.
WIRE_SERVER = """
import json, os, sys, time
from pathlib import Path

mode = sys.argv[1]
Path("pid").write_text(str(os.getpid()))
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    method = request["method"]
    params = request.get("params", {})
    if mode == method:
        time.sleep(60)
    if method == "initialize":
        if mode == "noisy":
            print("private-fixture-stdout", flush=True)
        result = {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}},
                  "serverInfo": {"name": "wire", "version": "2"}}
    elif method == "tools/list":
        first = not params.get("cursor")
        result = {"tools": [{"name": "echo" if first else "mixed",
                             "inputSchema": {"type": "object", "title": "first" if first else "second"}}]}
        if first or mode == "cycle":
            result["nextCursor"] = "next"
    elif method == "tools/call":
        arguments = params["arguments"]
        if mode == "drop":
            sys.exit()
        if mode == "error":
            print(json.dumps({"jsonrpc": "2.0", "id": request["id"],
                  "error": {"code": -32603, "message": "private-fixture-error"}}), flush=True)
            continue
        result = arguments
    print(json.dumps({"jsonrpc": "2.0", "id": request["id"], "result": result}), flush=True)
"""


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cwd = Path(temp.name)

    def start(self, source, arg="", timeout=5):
        server = self.cwd / "server with space.py"
        server.write_text(source)
        return connect(
            [sys.executable, "-I", str(server), arg], cwd=self.cwd, timeout=timeout
        )

    def assert_process_exited(self):
        if os.name == "posix":
            with self.assertRaises(ProcessLookupError):
                os.kill(int((self.cwd / "pid").read_text()), 0)

    async def test_sdk_tool_error_then_success_and_literal_argv(self):
        literal = "$(touch surprise) & | ; *"
        async with self.start(SDK_SERVER, literal) as client:
            self.assertEqual(client.tools, ("check",))
            self.assertEqual(client.server_name, "trial-fixture")
            self.assertEqual(client.server_version, "1.2.3")
            self.assertTrue(client.protocol_version)
            with self.assertRaises(RuntimeFailure) as missing:
                await client.call("missing", {})
            self.assertEqual(missing.exception.code, "tool_not_found")
            failure = await client.call("check", {"value": ""})
            self.assertTrue(failure.is_error)
            self.assertNotIn("private-fixture-error", repr(failure))
            reply = await client.call("check", {"value": "private-fixture-input"})
            self.assertFalse(reply.is_error)
            self.assertEqual(reply.source, "structured")
            self.assertEqual(
                reply.value, {"value": "private-fixture-input", "argument": literal}
            )
            self.assertNotIn("private-fixture-input", repr(reply))
        self.assertFalse((self.cwd / "surprise").exists())
        self.assert_process_exited()

    async def test_pagination_text_and_mixed_content(self):
        def text(value):
            return {"type": "text", "text": value}

        mixed = [
            text("sheet"),
            {"type": "image", "data": "YWJj", "mimeType": "image/png"},
        ]
        async with self.start(WIRE_SERVER) as client:
            self.assertEqual(client.tools, ("echo", "mixed"))
            self.assertEqual(
                client.input_schemas,
                {
                    "echo": {"type": "object", "title": "first"},
                    "mixed": {"type": "object", "title": "second"},
                },
            )
            for blocks, source, value in [
                ([text('{"n": 0}')], "json_text", {"n": 0}),
                ([text("null")], "json_text", None),
                ([text("a note")], "text", "a note"),
                ([text("NaN")], "text", "NaN"),
                ([text("1e999")], "text", "1e999"),
                ([text('{"n":1,"n":2}')], "text", '{"n":1,"n":2}'),
                (mixed, "content", mixed),
                ([], "content", []),
            ]:
                with self.subTest(source=source, blocks=blocks):
                    reply = await client.call("mixed", {"content": blocks})
                    self.assertEqual((reply.source, reply.value), (source, value))
                    self.assertEqual(
                        reply.content_types, tuple(b["type"] for b in blocks)
                    )
            reply = await client.call(
                "echo", {"structuredContent": {}, "content": [text("other")]}
            )
            self.assertEqual((reply.source, reply.value), ("structured", {}))
        self.assert_process_exited()

    async def test_timeouts_reap_unresponsive_server(self):
        for method, phase in [
            ("initialize", "initialize"),
            ("tools/list", "list_tools"),
            ("tools/call", "call"),
        ]:
            with (
                self.subTest(method=method),
                self.assertRaises(RuntimeFailure) as caught,
            ):
                # Allow a loaded runner to reach the selected 60-second stall.
                async with self.start(WIRE_SERVER, method, timeout=3) as client:
                    await client.call("echo", {})
            self.assertEqual(
                (caught.exception.code, caught.exception.phase), ("timeout", phase)
            )
            self.assert_process_exited()

    async def test_protocol_failure_classes(self):
        for mode, code in [
            ("error", "protocol_error"),
            ("drop", "connection_closed"),
            ("cycle", "cursor_cycle"),
        ]:
            with self.subTest(mode=mode), self.assertRaises(RuntimeFailure) as caught:
                async with self.start(WIRE_SERVER, mode) as client:
                    await client.call("echo", {})
            self.assertEqual(caught.exception.code, code)
            self.assertNotIn("private-fixture-error", str(caught.exception))
            self.assert_process_exited()

    async def test_preserves_caller_exception_and_closes_process(self):
        failure = ValueError("application error")
        with self.assertRaises(ValueError) as caught:
            async with self.start(WIRE_SERVER):
                raise failure
        self.assertIs(caught.exception, failure)
        self.assert_process_exited()

    async def test_sdk_transport_errors_exclude_raw_lines_from_logs(self):
        with self.assertNoLogs("mcp.client.stdio", level="ERROR"):
            async with self.start(WIRE_SERVER, "noisy") as client:
                self.assertIn("echo", client.tools)

    async def test_cancellation_closes_process(self):
        ready = asyncio.Event()

        async def trial():
            async with self.start(WIRE_SERVER, "tools/call", timeout=10) as client:
                ready.set()
                await client.call("echo", {})

        task = asyncio.create_task(trial())
        await asyncio.wait_for(ready.wait(), timeout=5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assert_process_exited()

    async def test_invalid_launch_arguments(self):
        for argv, timeout, code in [
            ("executable -x", 1, "invalid_argv"),
            ([], 1, "invalid_argv"),
            ([""], 1, "invalid_argv"),
            (["tool"], float("inf"), "invalid_timeout"),
            ([str(self.cwd / "missing")], 1, "start_failed"),
        ]:
            with self.subTest(argv=argv), self.assertRaises(RuntimeFailure) as caught:
                async with connect(argv, timeout=timeout):
                    self.fail("expected setup to fail")
            self.assertEqual(
                (caught.exception.code, caught.exception.phase), (code, "start")
            )
