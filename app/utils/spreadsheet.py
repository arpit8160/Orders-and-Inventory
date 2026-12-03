"""
Spreadsheet (CSV) downloads: Excel and Google Sheets open these directly.
"""

import csv
import io
import re
from urllib.parse import quote

from fastapi import Response

from app.utils.datetime_input import to_app_timezone


CSV_RESPONSE = {200: {
    "content": {"text/csv": {}},
    "description": "CSV spreadsheet file (opens in Excel or Google Sheets)"
}}


def ist_text(value) -> str:
    """A stored time as India time, e.g. 25-11-2026 10:00 AM."""

    return to_app_timezone(value).strftime("%d-%m-%Y %I:%M %p") if value else ""


def slug(text: str) -> str:
    """Safe file-name part from a title."""

    return re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_") or "workshop"


def csv_download(filename: str, header: list, rows: list[list]) -> Response:
    """Build a CSV file response that downloads as `filename`."""

    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(header)

    for row in rows:
        writer.writerow([
            safe_cell(cell) if isinstance(cell, str) else cell
            for cell in row
        ])

    # BOM so Excel reads names with non-English letters correctly
    content = "\ufeff" + buffer.getvalue()

    return Response(
        content=content.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{filename}"; '
                f"filename*=UTF-8''{quote(filename)}"
            )
        }
    )


def safe_cell(value: str) -> str:
    """
    Stop spreadsheet apps running a cell as a formula: a name such as
    '=HYPERLINK(...)' typed by a student is shown as text instead.
    """

    if value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value

    return value
