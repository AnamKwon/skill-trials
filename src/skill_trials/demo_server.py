"""Two versions of a synthetic CSV import preview for the installed demo."""

import argparse
import csv
import io

from mcp.server import MCPServer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", choices=("before", "after"))
    args = parser.parse_args()
    server = MCPServer("csv-preview-demo", version=args.version)

    @server.tool()
    def preview_csv(text: str) -> dict[str, object]:
        """Return the ordered IDs and number of data records for a two-column CSV."""
        rows = list(csv.reader(io.StringIO(text, newline=""), strict=True))
        if not rows or any(len(row) != 2 for row in rows):
            raise ValueError("Expected two columns in every record")
        if args.version == "before":
            count = len(text.splitlines()) - 1
        else:
            count = len(rows) - 1
        return {"rows": count, "ids": [row[0] for row in rows[1:]]}

    server.run(transport="stdio")


if __name__ == "__main__":
    main()
