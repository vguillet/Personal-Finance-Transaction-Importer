"""Reads the workbook into the canonical model (REQ-01, REQ-06, REQ-07).

Read-only in the sense that matters: openpyxl's ``save()`` is never called
anywhere in this module, so the file on disk is byte-for-byte unchanged by a
read (REQ-04 AC-01) — that guarantee is checked by TASK-04's own tests, not
merely claimed.
"""

from __future__ import annotations

import datetime
import decimal
import warnings
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

import openpyxl
from openpyxl.utils import range_boundaries
from openpyxl.workbook.workbook import Workbook
from openpyxl.worksheet.table import Table
from openpyxl.worksheet.worksheet import Worksheet

from .identity import RawTransactionRow, assign_identities
from .model import (
    Account,
    AccountKind,
    AccountVocabulary,
    BudgetPosition,
    BudgetType,
    BudgetPositionVocabulary,
    ReadIssue,
    Transaction,
    WorkbookModel,
)
from .structure import TRANSACTIONS_SHEET, TRANSACTIONS_TABLE

_COLUMN_NAMES = ("Date", "Amount", "Details", "Account", "Budget Type", "Budget Position")

#: (table name, sheet, account kind) — tbl_Assets and tbl_Liabilities on Net Worth.
_ACCOUNT_TABLES: tuple[tuple[str, str, AccountKind], ...] = (
    ("tbl_Assets", "Net Worth", "asset"),
    ("tbl_Liabilities", "Net Worth", "liability"),
)

#: (table name, sheet, budget type) — the four Budget-sheet tables.
_BUDGET_POSITION_TABLES: tuple[tuple[str, str, BudgetType], ...] = (
    ("tbl_Income", "Budget", "Income"),
    ("tbl_Expenses", "Budget", "Expenses"),
    ("tbl_Savings", "Budget", "Savings"),
    ("tbl_Debt", "Budget", "Debt"),
)


def read_workbook(path: Path) -> WorkbookModel:
    """The whole read path in one call: gate on structure, then read everything.

    Requires ``check_structure(path)`` to already pass — callers that skip
    that gate get whatever a malformed table happens to produce, which is why
    every path that reaches here in the CLI checks structure first.
    """
    path = Path(path)
    with _opened(path) as workbook:
        worksheet = workbook[TRANSACTIONS_SHEET]
        table = worksheet.tables[TRANSACTIONS_TABLE]
        transactions, issues = read_transactions(worksheet, table)
        accounts = read_account_vocabulary(workbook)
        budget_positions = read_budget_position_vocabulary(workbook)
    return WorkbookModel(
        transactions=transactions,
        accounts=accounts,
        budget_positions=budget_positions,
        issues=issues,
    )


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


def read_account_vocabulary(wb: Workbook) -> AccountVocabulary:
    """Read the accounts the workbook recognises from tbl_Assets and tbl_Liabilities.

    A table with a header row and no data rows contributes nothing — a
    workbook declaring no accounts at all yields an empty vocabulary without
    raising (REQ-06 AC-03).
    """
    entries: list[tuple[str, str, AccountKind]] = []
    for table_name, sheet_name, kind in _ACCOUNT_TABLES:
        ws = wb[sheet_name]
        table = ws.tables[table_name]
        for category, name in _read_two_column_rows(ws, table):
            if name:
                entries.append((name, category, kind))
    return _merge_accounts(entries)


def read_budget_position_vocabulary(wb: Workbook) -> BudgetPositionVocabulary:
    """Read the budget positions from tbl_Income, tbl_Expenses, tbl_Savings and tbl_Debt.

    The same name declared under two budget types yields two retained
    entries, keyed by (budget_type, name) per DEC-04 — never one overwriting
    the other (REQ-07 AC-03).
    """
    entries: list[tuple[BudgetType, str, str]] = []
    for table_name, sheet_name, budget_type in _BUDGET_POSITION_TABLES:
        ws = wb[sheet_name]
        table = ws.tables[table_name]
        for category, name in _read_two_column_rows(ws, table):
            if name:
                entries.append((budget_type, name, category))
    return _merge_budget_positions(entries)


def _merge_accounts(entries: Iterable[tuple[str, str, AccountKind]]) -> AccountVocabulary:
    """Assemble an ``AccountVocabulary`` from (name, category, kind) triples.

    Kept separate from the workbook-reading loop so the merge behaviour is
    directly unit-testable without an openpyxl fixture. Two entries sharing a
    name is a real ambiguity DEC-04 flags as a consequence rather than a
    tested requirement of this task — the first declaration wins and later
    ones are silently dropped, which is a spec gap (see this execution's
    deviation record) rather than a considered design choice.
    """
    by_name: dict[str, Account] = {}
    for name, category, kind in entries:
        if name in by_name:
            continue
        by_name[name] = Account(name=name, category=category, kind=kind)
    return AccountVocabulary(by_name=by_name)


def _merge_budget_positions(
    entries: Iterable[tuple[BudgetType, str, str]],
) -> BudgetPositionVocabulary:
    """Assemble a ``BudgetPositionVocabulary`` from (budget_type, name, category) triples.

    Kept separate from the workbook-reading loop for the same reason as
    ``_merge_accounts``: DC-06 (a name repeated under two budget types is
    retained twice) is a property of this merge, testable without a
    synthetic workbook.
    """
    by_key: dict[tuple[BudgetType, str], BudgetPosition] = {}
    for budget_type, name, category in entries:
        by_key[(budget_type, name)] = BudgetPosition(
            name=name, budget_type=budget_type, category=category
        )
    return BudgetPositionVocabulary(by_key=by_key)


def _read_two_column_rows(ws: Worksheet, table: Table) -> Iterator[tuple[str, str]]:
    """Yield (category, name) for every data row of a Category/<Type> table.

    Every vocabulary table — tbl_Assets, tbl_Liabilities and the four
    Budget-sheet tables — shares this two-column shape. A row whose second
    column is empty is skipped rather than yielded as a nameless entry.
    """
    min_col, min_row, _, max_row = range_boundaries(table.ref)
    for row in range(min_row + 1, max_row + 1):
        category = ws.cell(row=row, column=min_col).value
        name = ws.cell(row=row, column=min_col + 1).value
        if name is None or not str(name).strip():
            continue
        yield (str(category).strip() if category else "", str(name).strip())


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
