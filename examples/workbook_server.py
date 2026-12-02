"""Inspect formula caches in one small, host-selected XLSX over MCP stdio."""

import re
import sys
from contextlib import ExitStack
from io import BytesIO
from math import isfinite
from pathlib import Path
from zipfile import ZipFile

from mcp.server import MCPServer
from openpyxl import load_workbook
from typing_extensions import TypedDict


class FormulaObservation(TypedDict):
    formula: str | None
    cache_state: str
    cached_value: int | float | None


def serve(path: Path) -> None:
    with path.open("rb") as source:
        snapshot = source.read(1024 * 1024 + 1)
    if len(snapshot) > 1024 * 1024:
        raise ValueError("workbook exceeds the 1 MiB input limit")
    with ZipFile(BytesIO(snapshot)) as archive:
        entries = archive.infolist()
        if len(entries) > 128 or sum(entry.file_size for entry in entries) > 8 * 1024 * 1024:
            raise ValueError("workbook exceeds the 128-entry or 8 MiB expanded limit")

    with ExitStack() as stack:
        def open_view(data_only):
            book = load_workbook(BytesIO(snapshot), read_only=True, data_only=data_only,
                                 keep_links=False)
            stack.callback(book.close)
            return book

        formulas = open_view(False)
        values = open_view(True)
        worksheets = {worksheet.title for worksheet in formulas.worksheets}
        server = MCPServer("Workbook formula cache")

        @server.tool()
        def inspect_formula(sheet: str, cell: str) -> FormulaObservation:
            """Read one formula and its stored numeric value. Use A1 to Z1000 on a named sheet."""
            if not re.fullmatch(r"[A-Z](?:[1-9][0-9]{0,2}|1000)", cell):
                raise ValueError("use a single uppercase A1 address in A1:Z1000")
            if sheet not in worksheets:
                raise ValueError("worksheet unavailable")
            source_cell = formulas[sheet][cell]
            if source_cell.data_type != "f":
                return {"formula": None, "cache_state": "not_formula", "cached_value": None}
            if not isinstance(source_cell.value, str):
                raise ValueError("this example supports ordinary formula cells")
            value = values[sheet][cell].value
            integer = isinstance(value, int) and not isinstance(value, bool)
            if integer or (isinstance(value, float) and isfinite(value)):
                return {"formula": source_cell.value, "cache_state": "numeric", "cached_value": value}
            state = "absent" if value is None else "non_numeric"
            return {"formula": source_cell.value, "cache_state": state, "cached_value": None}

        server.run()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: workbook_server.py SMALL_TRUSTED_WORKBOOK.xlsx")
    serve(Path(sys.argv[1]))
