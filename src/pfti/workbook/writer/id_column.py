"""Provisions the Importer ID column (REQ-02).

The one write path in this work item. Widens ``tbl_Transactions`` by one
column via the surgical package rewrite (DEC-01), backing up first and
replacing the file atomically — or does nothing at all when the column is
already there, or the workbook cannot be written to.
"""

from __future__ import annotations

import os
import re
import tempfile
import warnings
from dataclasses import dataclass
from pathlib import Path

import openpyxl

from ...backup import create_backup
from ...errors import WorkbookNotWritable
from ...structure import TRANSACTIONS_SHEET, TRANSACTIONS_TABLE
from .package import locate_parts, rewrite_package

COLUMN_NAME = "Importer ID"


@dataclass(frozen=True)
class ProvisionResult:
    """What provisioning did — or didn't."""

    path: Path
    added: bool
    """False when the column was already present; nothing was written."""
    backup_path: Path | None
    """None exactly when ``added`` is False — no write means no backup."""


def has_id_column(path: Path) -> bool:
    """Decide whether provisioning is a no-op. Performs no write.

    Table definitions are not exposed by openpyxl's read-only worksheets, so
    this opens normally — still never calling ``save()`` — rather than
    read-only.
    """
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
        workbook = openpyxl.load_workbook(path)
    try:
        table = workbook[TRANSACTIONS_SHEET].tables[TRANSACTIONS_TABLE]
        return any(column.name == COLUMN_NAME for column in table.tableColumns)
    finally:
        workbook.close()


def provision_id_column(path: Path, backup_dir: Path) -> ProvisionResult:
    """Add the Importer ID column, or do nothing at all.

    Already present: the file is left byte-for-byte unmodified and no backup
    is taken (REQ-02 AC-02). Not writable: raises ``WorkbookNotWritable`` and
    the file is unchanged (REQ-02 AC-03) — checked before any backup is
    attempted. Otherwise: back up, rewrite to a temporary file in the same
    directory, then ``os.replace`` atomically, so an interrupted run never
    leaves a partial file in the workbook's place.
    """
    path = Path(path)

    if has_id_column(path):
        return ProvisionResult(path=path, added=False, backup_path=None)

    if not os.access(path, os.W_OK) or not os.access(path.parent, os.W_OK):
        raise WorkbookNotWritable(f"Workbook is not writable: {path}")

    backup_path = create_backup(path, backup_dir)

    sheet_part, table_part = locate_parts(path, TRANSACTIONS_SHEET, TRANSACTIONS_TABLE)

    try:
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    except OSError as error:
        raise WorkbookNotWritable(f"Workbook is not writable: {path} ({error})") from error
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        rewrite_package(
            path,
            tmp_path,
            {
                table_part: _widen_table,
                sheet_part: _add_header_cell,
            },
        )
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise

    return ProvisionResult(path=path, added=True, backup_path=backup_path)


# --------------------------------------------------------------------------
# Part transforms
# --------------------------------------------------------------------------


def _widen_table(data: bytes) -> bytes:
    """xl/tables/table13.xml: one tableColumn appended, ref widened by one column."""
    xml = data.decode("utf-8")

    ids = [int(i) for i in re.findall(r'<tableColumn id="(\d+)"', xml)]
    new_id = max(ids) + 1

    new_column = f'<tableColumn id="{new_id}" name="{COLUMN_NAME}"/>'
    xml, count = re.subn(r"</tableColumns>", new_column + "</tableColumns>", xml, count=1)
    if count != 1:
        raise AssertionError("Could not append the Importer ID tableColumn")

    old_count = _require_one(r'<tableColumns count="(\d+)">', xml, "tableColumns count")
    xml, count = re.subn(
        r'<tableColumns count="\d+">',
        f'<tableColumns count="{int(old_count) + 1}">',
        xml,
        count=1,
    )
    if count != 1:
        raise AssertionError("Could not increment tableColumns count")

    xml, ref_count = _widen_refs(xml)
    if ref_count < 1:
        raise AssertionError("Could not widen table ref/autoFilter ref")

    return xml.encode("utf-8")


def _add_header_cell(data: bytes) -> bytes:
    """xl/worksheets/sheet6.xml: one inlineStr header cell in row 15 (DEC-05)."""
    xml = data.decode("utf-8")

    row_match = re.search(r'<row r="15"[^>]*>.*?</row>', xml, flags=re.DOTALL)
    if row_match is None:
        raise AssertionError("Could not find header row 15")
    row_xml = row_match.group()

    n15_match = re.search(r'<c r="N15" s="(\d+)"[^>]*>.*?</c>', row_xml, flags=re.DOTALL)
    if n15_match is None:
        raise AssertionError("Could not find N15 to read its style")
    style = n15_match.group(1)

    new_cell = f'<c r="O15" s="{style}" t="inlineStr"><is><t>{COLUMN_NAME}</t></is></c>'
    new_row_xml = row_xml[: n15_match.end()] + new_cell + row_xml[n15_match.end() :]
    new_row_xml, spans_count = re.subn(r'spans="2:14"', 'spans="2:15"', new_row_xml, count=1)
    if spans_count != 1:
        raise AssertionError("Could not widen row 15 spans")

    xml = xml[: row_match.start()] + new_row_xml + xml[row_match.end() :]

    xml, dim_count = re.subn(
        r'<dimension ref="([A-Z]+)1:([A-Z]+)974"/>',
        lambda m: f'<dimension ref="{m.group(1)}1:{_shift_column(m.group(2), 1)}974"/>',
        xml,
        count=1,
    )
    if dim_count != 1:
        raise AssertionError("Could not widen sheet dimension")

    return xml.encode("utf-8")


def _widen_refs(xml: str) -> tuple[str, int]:
    """Widen the table ref and autoFilter ref by one column at their right edge.

    Both share the shape ``C15:<last-column>974`` — the table's full data
    range — which distinguishes them from ``sortState``/``sortCondition``
    refs on the same element that only span a couple of header rows.
    """
    return re.subn(
        r'ref="C15:([A-Z]+)974"',
        lambda m: f'ref="C15:{_shift_column(m.group(1), 1)}974"',
        xml,
    )


def _shift_column(letters: str, delta: int) -> str:
    index = 0
    for char in letters:
        index = index * 26 + (ord(char) - ord("A") + 1)
    index += delta
    if index < 1:
        raise ValueError(f"Column {letters!r} cannot shift by {delta}")
    out = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        out = chr(ord("A") + remainder) + out
    return out


def _require_one(pattern: str, xml: str, what: str) -> str:
    match = re.search(pattern, xml)
    if match is None:
        raise AssertionError(f"Could not find {what}")
    return match.group(1)
