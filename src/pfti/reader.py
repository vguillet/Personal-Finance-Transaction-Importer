"""Reads the workbook into the canonical model (REQ-01).

Read-only in the sense that matters: openpyxl's ``save()`` is never called
anywhere in this module, so the file on disk is byte-for-byte unchanged by a
read (REQ-04 AC-01) — that guarantee is checked by TASK-04's own tests, not
merely claimed.

TASK-05 extends ``read_workbook`` to also populate the account and
budget-position vocabularies; here it assembles transactions alone.
"""

from __future__ import annotations

import datetime
import decimal
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import openpyxl
from openpyxl.utils import range_boundaries
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.table import Table
from openpyxl.worksheet.worksheet import Worksheet

from .identity import RawTransactionRow, assign_identities
from .model import ReadIssue, Transaction, WorkbookModel
from .structure import TRANSACTIONS_SHEET, TRANSACTIONS_TABLE

_COLUMN_NAMES = ("Date", "Amount", "Details", "Account", "Budget Type", "Budget Position")


def read_workbook(path: Path) -> WorkbookModel:
    """The whole read path in one call: gate on structure, then read transactions.

    Requires ``check_structure(path)`` to already pass — callers that skip
    that gate get whatever a malformed table happens to produce, which is why
    every path that reaches here in the CLI checks structure first.
    """
    path = Path(path)
    with _opened(path) as workbook:
        worksheet = workbook[TRANSACTIONS_SHEET]
        table = worksheet.tables[TRANSACTIONS_TABLE]
        transactions, issues = read_transactions(worksheet, table)
    return WorkbookModel(transactions=transactions, issues=issues)


def read_transactions(ws: Worksheet, table: Table) -> tuple[list[Transaction], list[ReadIssue]]:
    """Read every data row of ``table`` on ``ws`` into canonical transactions.

    Column positions are resolved from the table's own column order rather
    than hard-coded letters, so a workbook with an extra column elsewhere on
    the row still reads correctly (REQ-08 AC-04's tolerance, honoured here
    too). A row whose Date cell cannot be read is reported and skipped; every
    other row is still read (REQ-01 AC-04).
    """
    min_col, min_row, _, max_row = range_boundaries(table.ref)
    header_row = min_row
    first_data_row = header_row + 1

    offsets = _column_offsets(table)

    raw_rows: list[RawTransactionRow] = []
    issues: list[ReadIssue] = []

    for row in range(first_data_row, max_row + 1):

        def cell(name: str):
            return ws.cell(row=row, column=min_col + offsets[name])

        date_cell = cell("Date")
        date_value = _as_date(date_cell.value)
        if date_value is None:
            issues.append(
                ReadIssue(
                    row=row,
                    column="Date",
                    kind="unreadable-value",
                    message=f"Row {row}: Date cell is not a date ({date_cell.value!r}).",
                )
            )
            continue

        amount_value = cell("Amount").value
        amount = decimal.Decimal(str(amount_value)) if amount_value is not None else decimal.Decimal("0")

        details = str(cell("Details").value or "")
        account = _as_text_or_none(cell("Account").value)
        budget_type = _as_text_or_none(cell("Budget Type").value)
        budget_position = _as_text_or_none(cell("Budget Position").value)

        raw_rows.append(
            RawTransactionRow(
                row=row,
                date=date_value,
                amount=amount,
                details=details,
                account=account,
                budget_type=budget_type,
                budget_position=budget_position,
                importer_id=None,
            )
        )

    transactions, identity_issues = assign_identities(raw_rows)
    issues.extend(identity_issues)
    issues.sort(key=lambda issue: issue.row)
    return transactions, issues


def _column_offsets(table: Table) -> dict[str, int]:
    """Map each of the six user-entered column names to its offset from the table's first column."""
    names = [column.name for column in table.tableColumns]
    offsets: dict[str, int] = {}
    for name in _COLUMN_NAMES:
        try:
            offsets[name] = names.index(name)
        except ValueError as error:
            raise LookupError(
                f"Table {table.name!r} has no column named {name!r}; run check_structure first."
            ) from error
    return offsets


def _as_date(value: object) -> datetime.date | None:
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    return None


def _as_text_or_none(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


@contextmanager
def _opened(path: Path) -> Iterator[Workbook]:
    """Open a workbook for reading only. See structure._opened for why warnings are suppressed."""
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
        workbook = openpyxl.load_workbook(path, data_only=True, keep_links=False)
    try:
        yield workbook
    finally:
        workbook.close()
