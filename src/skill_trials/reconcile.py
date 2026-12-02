"""Reconcile two comma-separated exports by literal record identifiers."""

import csv
from io import StringIO

from .checks import Invalid, MAX_BYTES


def _records(text, side, keys, expected_fields=None):
    if not isinstance(text, str) or len(text.encode("utf-8")) > MAX_BYTES:
        raise Invalid(f"{side} must be CSV text of at most {MAX_BYTES} UTF-8 bytes")
    reader = csv.reader(StringIO(text.removeprefix("\ufeff"), newline=""), strict=True)
    start = 1
    try:
        header = next(reader, None)
        if not header or any(not name.strip() for name in header):
            raise Invalid(f"{side} requires a header with a name for every column")
        positions = {name: index for index, name in enumerate(header)}
        if len(positions) != len(header):
            raise Invalid(f"{side} contains duplicate column names")
        missing = [key for key in keys if key not in positions]
        if missing:
            raise Invalid(f"{side} is missing key columns {missing!r}")

        key_set = set(keys)
        fields = [name for name in header if name not in key_set]
        if expected_fields is not None:
            if set(fields) != set(expected_fields):
                raise Invalid("The two exports must contain the same named columns")
            fields = expected_fields
        key_indices = [positions[name] for name in keys]
        value_indices = [positions[name] for name in fields]
        records = {}
        start = reader.line_num + 1
        for row in reader:
            if len(row) != len(header):
                raise Invalid(
                    f"{side} line {start} has {len(row)} columns, expected {len(header)}"
                )
            key = tuple(row[i] for i in key_indices)
            if any(not value.strip() for value in key):
                raise Invalid(f"{side} line {start} has a blank key component")
            if key in records:
                first = records[key][0]
                raise Invalid(f"{side} lines {first} and {start} have the same key")
            records[key] = (start, tuple(row[i] for i in value_indices))
            start = reader.line_num + 1
    except csv.Error as exc:
        raise Invalid(f"{side} CSV record starting at line {start}: {exc}") from exc
    return fields, records


def reconcile_csv_exports(
    before_csv: str, after_csv: str, key_columns: list[str]
) -> dict[str, object]:
    """Compare two CSV texts with the same named columns using a unique, possibly composite key.

    Return record counts and a discrepancy_csv containing added, removed and changed rows.
    Values remain text. Blank or duplicate keys fail with the source side and physical line.
    """
    if (
        not isinstance(key_columns, list)
        or not key_columns
        or any(not isinstance(name, str) or not name.strip() for name in key_columns)
    ):
        raise Invalid("key_columns must list one or more named columns")
    if len(set(key_columns)) != len(key_columns):
        raise Invalid("key_columns must use distinct column names")
    fields, before = _records(before_csv, "before_csv", key_columns)
    _, after = _records(after_csv, "after_csv", key_columns, fields)

    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "change",
            "before_line",
            "after_line",
            *["key:" + name for name in key_columns],
            *["before:" + name for name in fields],
            *["after:" + name for name in fields],
        ]
    )
    counts = {"added": 0, "removed": 0, "changed": 0, "unchanged": 0}
    blank = ("",) * len(fields)
    for key, (line, values) in before.items():
        if key not in after:
            counts["removed"] += 1
            writer.writerow(["removed", line, "", *key, *values, *blank])
            continue
        new_line, new_values = after[key]
        if values == new_values:
            counts["unchanged"] += 1
        else:
            counts["changed"] += 1
            writer.writerow(["changed", line, new_line, *key, *values, *new_values])
    for key, (line, values) in after.items():
        if key not in before:
            counts["added"] += 1
            writer.writerow(["added", "", line, *key, *blank, *values])

    return {
        "key_columns": list(key_columns),
        "before_rows": len(before),
        "after_rows": len(after),
        "counts": counts,
        "discrepancy_csv": output.getvalue(),
    }
