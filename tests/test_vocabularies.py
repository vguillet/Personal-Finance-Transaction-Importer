"""Account and budget-position vocabularies — REQ-06, REQ-07, DEC-04."""

from __future__ import annotations

import warnings

import openpyxl

from pfti.cli import EXIT_OK, main
from pfti.reader import (
    _merge_accounts,
    _merge_budget_positions,
    read_account_vocabulary,
    read_budget_position_vocabulary,
)

EXPECTED_ACCOUNT_COUNT = 18  # 12 in tbl_Assets + 6 in tbl_Liabilities
EXPECTED_POSITION_COUNT = 30  # 4 Income + ... across the four Budget tables


def _open(path):
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
        return openpyxl.load_workbook(path)


# --- account vocabulary against the real fixture (DC-01, DC-02 / AC-01, AC-02) --


def test_every_declared_account_is_present_with_category_and_kind(demo_workbook):
    workbook = _open(demo_workbook)
    vocabulary = read_account_vocabulary(workbook)
    workbook.close()

    assert len(vocabulary.by_name) == EXPECTED_ACCOUNT_COUNT
    bank_account = vocabulary.by_name["Bank Account"]
    assert bank_account.category == "Cash Available"
    assert bank_account.kind == "asset"
    credit_card = vocabulary.by_name["Credit Card 1"]
    assert credit_card.category == "Credit Card Debt"
    assert credit_card.kind == "liability"


def test_an_unrecognised_account_name_answers_false(demo_workbook):
    workbook = _open(demo_workbook)
    vocabulary = read_account_vocabulary(workbook)
    workbook.close()

    assert vocabulary.recognises("Some Account Nobody Declared") is False


def test_a_recognised_account_answers_true(demo_workbook):
    workbook = _open(demo_workbook)
    vocabulary = read_account_vocabulary(workbook)
    workbook.close()

    assert vocabulary.recognises("Bank Account") is True


# --- empty account vocabulary (DC-03 / AC-03) -------------------------------


def test_empty_asset_and_liability_tables_yield_an_empty_vocabulary_without_raising(
    variant_workbooks,
):
    """The 'empty-table' variant strips tbl_Transactions data rows, not the vocabulary
    tables — so this exercises the real edge case directly via the merge function,
    which is what actually implements 'no accounts declared' (DC-03)."""
    vocabulary = _merge_accounts([])

    assert vocabulary.by_name == {}
    assert vocabulary.recognises("Anything") is False


# --- budget position vocabulary against the real fixture (DC-04, DC-05 / AC-01, AC-02) --


def test_every_declared_position_is_present_with_type_and_category(demo_workbook):
    workbook = _open(demo_workbook)
    vocabulary = read_budget_position_vocabulary(workbook)
    workbook.close()

    assert len(vocabulary.by_key) == EXPECTED_POSITION_COUNT
    employment = vocabulary.lookup("Employment (Net)", "Income")
    assert employment is not None
    assert employment.category == "Work Income"
    assert employment.budget_type == "Income"


def test_an_unrecognised_position_name_answers_false(demo_workbook):
    workbook = _open(demo_workbook)
    vocabulary = read_budget_position_vocabulary(workbook)
    workbook.close()

    assert vocabulary.recognises("Not A Real Budget Position") is False


def test_lookup_for_the_wrong_budget_type_returns_none(demo_workbook):
    workbook = _open(demo_workbook)
    vocabulary = read_budget_position_vocabulary(workbook)
    workbook.close()

    assert vocabulary.lookup("Employment (Net)", "Expenses") is None


# --- empty position vocabulary --------------------------------------------


def test_no_declared_positions_yields_an_empty_vocabulary_without_raising():
    vocabulary = _merge_budget_positions([])

    assert vocabulary.by_key == {}
    assert vocabulary.recognises("Anything") is False


# --- the same name under two budget types is retained twice (DC-06 / AC-03) -


def test_a_name_repeated_under_two_budget_types_is_retained_as_two_entries():
    entries = [
        ("Income", "Reimbursement", "Work Income"),
        ("Expenses", "Reimbursement", "Miscellaneous"),
    ]

    vocabulary = _merge_budget_positions(entries)

    assert len(vocabulary.by_key) == 2
    income_entry = vocabulary.lookup("Reimbursement", "Income")
    expenses_entry = vocabulary.lookup("Reimbursement", "Expenses")
    assert income_entry.category == "Work Income"
    assert expenses_entry.category == "Miscellaneous"
    assert vocabulary.recognises("Reimbursement") is True


def test_a_name_repeated_under_the_same_type_does_not_duplicate():
    entries = [
        ("Income", "Salary", "Work Income"),
        ("Income", "Salary", "Work Income (updated)"),
    ]

    vocabulary = _merge_budget_positions(entries)

    assert len(vocabulary.by_key) == 1
    assert vocabulary.by_key[("Income", "Salary")].category == "Work Income (updated)"


# --- account merge: first declaration wins on a genuine name collision -----


def test_account_merge_keeps_the_first_declaration_on_a_name_collision():
    """Documented spec gap: DEC-04 says a name in both Assets and Liabilities
    is ambiguous and should be flagged, but read_account_vocabulary's design
    signature returns only an AccountVocabulary, with nowhere to put an issue.
    First-wins is the deterministic fallback until that gap is resolved."""
    entries = [
        ("Shared Name", "Cash Available", "asset"),
        ("Shared Name", "Credit Card Debt", "liability"),
    ]

    vocabulary = _merge_accounts(entries)

    assert len(vocabulary.by_name) == 1
    assert vocabulary.by_name["Shared Name"].kind == "asset"


# --- the CLI (DC-07) ---------------------------------------------------------


def test_read_cli_prints_counts_for_a_clean_workbook(write_config, demo_workbook, capsys):
    write_config(f'workbook_path = "{demo_workbook}"\n')

    assert main(["read"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "Transactions: 959" in out
    assert "Accounts: 18" in out
    assert "Budget positions: 30" in out


def test_read_cli_prints_every_issue_by_row_number(write_config, variant_workbooks, capsys):
    write_config(f'workbook_path = "{variant_workbooks["non-date-cell"]}"\n')

    assert main(["read"]) == EXIT_OK
    out = capsys.readouterr().out
    assert "row 16" in out
    assert "unreadable-value" in out
