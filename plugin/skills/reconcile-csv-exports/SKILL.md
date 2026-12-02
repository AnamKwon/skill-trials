---
name: reconcile-csv-exports
description: Compare two CSV exports by order ID, SKU, or another stable key and deliver a discrepancy CSV showing added, removed and changed records with their old and new values. Use for requests such as 주문 내역 대조 or 두 재고표의 차이.
---

Use the user's earlier export as `before_csv` and the later export as `after_csv`. Choose the identifier they specified. Headers such as order number and line item can form a composite key when one order has multiple lines. If two plausible keys mean different business entities, resolve which entity the user wants to track.

For local files, run `skill-trials reconcile before.csv after.csv --key 주문번호 -o differences.csv`. Repeat `--key` for a composite identifier. In an MCP host, read the decoded text preserving embedded line endings, then pass both texts and the exact header names in `key_columns` to `reconcile_csv_exports`. The inputs are comma-separated exports, each at most 1 MiB of UTF-8 text, with the same set of named columns. Order of columns and records can differ. Identifiers and other cell values retain spelling, spacing and leading zeroes. A changed identifier appears as one removal and one addition.

If the tool reports a blank or duplicate key, quote the indicated source and physical line numbers, then obtain the missing identifier or use a supported composite key. Keep each source record intact. For renamed columns, establish the mapping before aligning a copy.

Save the returned `discrepancy_csv` verbatim as a new CSV in the requested output location and link it. In a chat-only host, supply the complete CSV as a file or a copyable CSV block. Each changed record occupies one output row. The `before_line` and `after_line` columns locate the source records even when quoted cells contain newlines. When opening in a spreadsheet, import ID and free-text columns as text to preserve their literal values.

Report the two input row counts and the added, removed, changed and unchanged record counts. Reconcile totals: the earlier count equals removed + changed + unchanged, and the later count equals added + changed + unchanged. If there are no differences, the artifact contains the header alone.
