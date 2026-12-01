"""Read CSV / Excel files row by row, keeping sheet name and Excel row number for evidence."""
from __future__ import annotations

import csv
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass
class TableRow:
    sheet: str | None
    row_number: int  # 1-based, as a human sees it in Excel (header = row 1)
    values: dict


def file_timestamp(path: str | Path) -> datetime:
    """When the file's data was captured: its last-modified time (UTC).

    Used as the observation time for prices read from a file, so re-reading an
    unchanged file never looks like a NEW price observation.
    """
    return datetime.fromtimestamp(Path(path).stat().st_mtime, tz=timezone.utc)


def read_table(path: str | Path) -> Iterator[TableRow]:
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as f:
            for i, row in enumerate(csv.DictReader(f), start=2):
                if any((v or "").strip() for v in row.values()):
                    yield TableRow(None, i, row)
    elif suffix in (".xlsx", ".xlsm"):
        from openpyxl import load_workbook  # read_only = low memory, data_only = cached formula values

        wb = load_workbook(path, read_only=True, data_only=True)
        try:
            for ws in wb.worksheets:
                rows = ws.iter_rows(values_only=True)
                header_row_number, headers = _find_header(rows)
                if headers is None:
                    continue
                for offset, values in enumerate(rows, start=header_row_number + 1):
                    if values and any(v not in (None, "") for v in values):
                        yield TableRow(ws.title, offset, dict(zip(headers, values)))
        finally:
            wb.close()
    else:
        raise ValueError(f"unsupported table format: {suffix}")


def _find_header(rows) -> tuple[int, list | None]:
    """Quotations often have a letterhead above the table: use the first row with 3+ text cells."""
    for number, values in enumerate(rows, start=1):
        texts = [v for v in values if isinstance(v, str) and v.strip()]
        if len(texts) >= 3:
            return number, [str(v).strip() if v is not None else f"col{i}" for i, v in enumerate(values)]
        if number > 30:
            break
    return 0, None
