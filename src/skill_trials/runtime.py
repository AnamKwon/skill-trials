"""Execute explicitly selected tool calls over a local MCP stdio connection."""

from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import AsyncExitStack, asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
import sys
from typing import Any

import anyio
from mcp import ClientSession, StdioServerParameters, types
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import MCPError

from .checks import _number, _object


_TRANSPORT_LOGGERS = ("mcp.client.stdio", "mcp.shared.jsonrpc_dispatcher", "client")


class RuntimeFailure(Exception):
    """A failure safe to include in a report without arguments or server output."""

    def __init__(self, code: str, phase: str, *, rpc_code: int | None = None):
        self.code = code
        self.phase = phase
        self.rpc_code = rpc_code
        super().__init__(f"{phase}: {code}")


@dataclass(frozen=True)
class ToolReply:
    is_error: bool
    source: str
    content_types: tuple[str, ...]
    value: Any = field(repr=False)


def _reply(result: types.CallToolResult) -> ToolReply:
    blocks = result.content
    kinds = tuple(block.type for block in blocks)
    if "structured_content" in result.model_fields_set:
        return ToolReply(
            result.is_error, "structured", kinds, result.structured_content
        )
    if len(blocks) == 1 and isinstance(blocks[0], types.TextContent):
        text = blocks[0].text
        try:
            value = json.loads(text, object_pairs_hook=_object, parse_float=_number, parse_constant=_number)
        except (ValueError, RecursionError):
            return ToolReply(result.is_error, "text", kinds, text)
        return ToolReply(result.is_error, "json_text", kinds, value)
    value = [
        block.model_dump(mode="json", by_alias=True, exclude_unset=True)
        for block in blocks
    ]
    return ToolReply(result.is_error, "content", kinds, value)


@contextmanager
def _phase(name: str) -> Iterator[None]:
    try:
        yield
    except RuntimeFailure:
        raise
    except TimeoutError:
        raise RuntimeFailure("timeout", name) from None
    except MCPError as exc:
        code = {
            types.REQUEST_TIMEOUT: "timeout",
            types.CONNECTION_CLOSED: "connection_closed",
        }.get(exc.code, "protocol_error")
        raise RuntimeFailure(
            code, name, rpc_code=exc.code if code == "protocol_error" else None
        ) from None
    except Exception:
        raise RuntimeFailure(
            "start_failed" if name == "start" else "protocol_error", name
        ) from None


@dataclass(frozen=True)
class Client:
    input_schemas: dict[str, dict[str, Any]] = field(repr=False)
    server_name: str
    server_version: str
    protocol_version: str
    _session: ClientSession = field(repr=False)
    _timeout: float = field(repr=False)

    @property
    def tools(self) -> tuple[str, ...]:
        return tuple(self.input_schemas)

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolReply:
        if name not in self.input_schemas:
            raise RuntimeFailure("tool_not_found", "call")
        with _phase("call"), anyio.fail_after(self._timeout):
            result = await self._session.call_tool(name, arguments)
            if not isinstance(result, types.CallToolResult):
                raise RuntimeFailure("unexpected_result", "call")
            return _reply(result)


async def _list_tools(session: ClientSession) -> dict[str, dict[str, Any]]:
    schemas: dict[str, dict[str, Any]] = {}
    cursors: set[str] = set()
    params = None
    while True:
        page = await session.list_tools(params=params)
        for tool in page.tools:
            if tool.name in schemas:
                raise RuntimeFailure("duplicate_tool", "list_tools")
            schemas[tool.name] = tool.input_schema
        if page.next_cursor is None:
            return schemas
        if page.next_cursor in cursors:
            raise RuntimeFailure("cursor_cycle", "list_tools")
        cursors.add(page.next_cursor)
        params = types.PaginatedRequestParams(cursor=page.next_cursor)


@asynccontextmanager
async def connect(
    argv: Sequence[str], *, cwd: Path | None = None, timeout: float = 10.0
) -> AsyncIterator[Client]:
    """Start a trusted executable with literal argv. Exiting closes its session and process."""
    if (
        not isinstance(argv, Sequence)
        or isinstance(argv, (str, bytes))
        or not argv
        or not all(isinstance(arg, str) and "\0" not in arg for arg in argv)
        or not argv[0]
    ):
        raise RuntimeFailure("invalid_argv", "start")
    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not 0 < timeout <= sys.float_info.max
    ):
        raise RuntimeFailure("invalid_timeout", "start")

    stack = AsyncExitStack()
    try:
        with _phase("start"):
            params = StdioServerParameters(
                command=argv[0], args=list(argv[1:]), cwd=cwd
            )
            errlog = stack.enter_context(open(os.devnull, "w"))
            # On malformed stdout the SDK logs a Pydantic exception carrying the
            # original line. Limit the filter to this connection's background tasks.
            private = ContextVar("trial_transport", default=False)

            def show_record(record: logging.LogRecord) -> bool:
                return not private.get()

            for name in _TRANSPORT_LOGGERS:
                logger = logging.getLogger(name)
                logger.addFilter(show_record)
                stack.callback(logger.removeFilter, show_record)
            token = private.set(True)
            try:
                reader, writer = await stack.enter_async_context(
                    stdio_client(params, errlog=errlog)
                )
                session = await stack.enter_async_context(ClientSession(reader, writer))
            finally:
                private.reset(token)
        with _phase("initialize"), anyio.fail_after(timeout):
            info = await session.initialize()
        with _phase("list_tools"), anyio.fail_after(timeout):
            schemas = await _list_tools(session)
        yield Client(
            schemas,
            info.server_info.name,
            info.server_info.version,
            info.protocol_version,
            session,
            timeout,
        )
    finally:
        # Close SDK task groups in their originating task, without wrapping exceptions
        # raised by the caller in transport-specific ExceptionGroups.
        with _phase("close"):
            await stack.aclose()
