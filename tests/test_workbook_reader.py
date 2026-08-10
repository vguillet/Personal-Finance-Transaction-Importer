"""Transaction reader — REQ-01, DEC-01, DEC-03, VM-01."""

from __future__ import annotations

import decimal
import warnings

import openpyxl

from pfti.reader import read_transactions, read_workbook
from pfti.structure import TRANSACTIONS_SHEET, TRANSACTIONS_TABLE

EXPECTED_ROW_COUNT = 959  # tbl_Transactions ref C15:N974 -> 974 - 15 data rows


def _open(path):
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
        return openpyxl.load_workbook(path, data_only=True)


# --- the whole read path (DC-01, DC-02 / AC-01) -----------------------------


def test_read_workbook_yields_exactly_959_transactions(demo_workbook):
    model = read_workbook(demo_workbook)

    assert len(model.transactions) == EXPECTED_ROW_COUNT


def test_read_workbook_also_populates_both_vocabularies(demo_workbook):
    """TASK-05 — read_workbook returns a populated WorkbookModel, not transactions alone."""
    model = read_workbook(demo_workbook)

    assert len(model.accounts.by_name) == 18
    assert len(model.budget_positions.by_key) == 30
    assert model.accounts.recognises("Bank Account")
    assert model.budget_positions.recognises("Employment (Net)")


def test_a_spot_checked_row_matches_the_fixture_exactly(demo_workbook):
    model = read_workbook(demo_workbook)

    first = model.transactions[0]
    assert first.row == 16
    assert first.date.isoformat() == "2025-12-27"
    assert first.amount == decimal.Decimal("4000")
    assert isinstance(first.amount, decimal.Decimal)
    assert first.details == "Paycheck"
    assert first.account == "Bank Account"
    assert first.budget_type == "Income"
    assert first.budget_position == "Employment (Net)"


def test_read_transactions_directly_against_ws_and_table(demo_workbook):
    workbook = _open(demo_workbook)
    ws = workbook[TRANSACTIONS_SHEET]
    table = ws.tables[TRANSACTIONS_TABLE]

    transactions, issues = read_transactions(ws, table)

    assert len(transactions) == EXPECTED_ROW_COUNT
    assert all(isinstance(t.amount, decimal.Decimal) for t in transactions)
    workbook.close()


# --- empty table (DC-03 / AC-02) --------------------------------------------


def test_empty_table_yields_zero_transactions_without_raising(variant_workbooks):
    model = read_workbook(variant_workbooks["empty-table"])

    assert model.transactions == []


# --- empty Budget Position is None, not defaulted (DC-04 / AC-03) ----------


def test_a_row_with_an_empty_budget_position_reads_as_none(demo_workbook):
    model = read_workbook(demo_workbook)

    without_position = [t for t in model.transactions if t.budget_position is None]
    assert without_position, "fixture is expected to contain rows with no Budget Position"
    for transaction in without_position:
        assert transaction.budget_position is None


# --- unreadable Date cell (DC-05 / AC-04) -----------------------------------


def test_a_non_date_cell_is_reported_and_reading_continues(variant_workbooks):
    model = read_workbook(variant_workbooks["non-date-cell"])

    unreadable = [i for i in model.issues if i.kind == "unreadable-value"]
    assert len(unreadable) == 1
    assert unreadable[0].row == 16
    assert unreadable[0].column == "Date"
    # every other row still reads: 959 rows minus the one bad Date cell
    assert len(model.transactions) == EXPECTED_ROW_COUNT - 1


# --- byte preservation (DC-06 / DEC-01) -------------------------------------


def test_reading_leaves_the_file_byte_for_byte_unchanged(demo_workbook):
    before = demo_workbook.read_bytes()

    read_workbook(demo_workbook)

    assert demo_workbook.read_bytes() == before


def test_reader_module_never_calls_openpyxl_save():
    import ast

    import pfti.reader as reader_module

    with open(reader_module.__file__, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())

    calls = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "save" not in calls
