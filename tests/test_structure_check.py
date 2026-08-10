"""The structure gate — REQ-08, VM-08 PC-01 to PC-04."""

from __future__ import annotations

import shutil

import pytest

from pfti.cli import EXIT_CONFIG, EXIT_OK, EXIT_STRUCTURE, main
from pfti.structure import (
    EXPECTED_TABLES,
    TRANSACTION_CALCULATED_COLUMNS,
    TRANSACTION_USER_COLUMNS,
    check_structure,
)

from conftest import DEMO_WORKBOOK


@pytest.fixture(scope="session")
def demo_report():
    """The conforming case, computed once — each load parses a 1.1 MB package."""
    return check_structure(DEMO_WORKBOOK)


def _missing_names(report) -> set[str]:
    return {item.name for item in report.missing}


# --- the conforming workbook (DC-01 / AC-01) --------------------------------


def test_the_demo_fixture_passes(demo_report):
    assert demo_report.ok
    assert demo_report.missing == ()


def test_a_passing_report_describes_itself_as_ok(demo_report):
    assert "structure OK" in demo_report.describe()


# --- the expected structure matches the interface contract (DC-05) ----------


def test_expected_tables_match_the_interface_contract():
    """IFC-workbook-structure tolerances, transcribed."""
    assert {table.name: table.sheet for table in EXPECTED_TABLES} == {
        "tbl_Transactions": "Transactions",
        "tbl_Assets": "Net Worth",
        "tbl_Liabilities": "Net Worth",
        "tbl_Income": "Budget",
        "tbl_Expenses": "Budget",
        "tbl_Savings": "Budget",
        "tbl_Debt": "Budget",
    }


def test_transaction_columns_are_the_six_user_entered_and_six_calculated():
    assert TRANSACTION_USER_COLUMNS == (
        "Date",
        "Amount",
        "Details",
        "Account",
        "Budget Type",
        "Budget Position",
    )
    assert TRANSACTION_CALCULATED_COLUMNS == (
        "Effective Date",
        "Budget Category",
        "Account Type",
        "Account Category",
        "Account Horizon",
        "Is Available Cash",
    )


def test_the_vocabulary_tables_declare_their_own_columns():
    by_name = {table.name: table.columns for table in EXPECTED_TABLES}
    assert by_name["tbl_Assets"] == ("Category", "Asset")
    assert by_name["tbl_Liabilities"] == ("Category", "Liability")
    assert by_name["tbl_Income"] == ("Category", "Income")
    assert by_name["tbl_Expenses"] == ("Category", "Expenses")
    assert by_name["tbl_Savings"] == ("Category", "Savings")
    assert by_name["tbl_Debt"] == ("Category", "Debt")


# --- missing table (DC-02 / AC-02) ------------------------------------------


def test_a_workbook_without_the_transactions_table_fails_naming_it(variant_workbooks):
    report = check_structure(variant_workbooks["missing-table"])

    assert not report.ok
    assert "tbl_Transactions" in _missing_names(report)
    assert "tbl_Transactions" in report.describe()


def test_checking_does_not_modify_the_workbook(variant_workbooks, tmp_path):
    """AC-02 — the workbook is not opened for writing, whatever the verdict."""
    subject = tmp_path / "subject.xlsx"
    shutil.copyfile(variant_workbooks["missing-table"], subject)
    before = subject.read_bytes()

    check_structure(subject)

    assert subject.read_bytes() == before


def test_checking_a_conforming_workbook_does_not_modify_it(demo_workbook):
    before = demo_workbook.read_bytes()

    assert check_structure(demo_workbook).ok
    assert demo_workbook.read_bytes() == before


# --- missing column (DC-03 / AC-03) -----------------------------------------


def test_a_workbook_missing_the_account_column_fails_naming_it(variant_workbooks):
    report = check_structure(variant_workbooks["missing-account-column"])

    assert not report.ok
    assert "Account" in _missing_names(report)
    assert "'Account'" in report.describe()


def test_only_the_account_column_is_reported_missing(variant_workbooks):
    report = check_structure(variant_workbooks["missing-account-column"])

    assert _missing_names(report) == {"Account"}


# --- an extra column is tolerated (DC-04 / AC-04) ---------------------------


def test_an_extra_unknown_column_does_not_fail_the_check(monkeypatch, demo_report):
    """The importer's own 'Importer ID' column is the very case this protects."""
    from pfti import structure

    shortened = tuple(
        table
        if table.name != "tbl_Transactions"
        else structure.ExpectedTable(
            name=table.name, sheet=table.sheet, columns=table.columns[:-1]
        )
        for table in structure.EXPECTED_TABLES
    )
    monkeypatch.setattr(structure, "EXPECTED_TABLES", shortened)

    report = structure.check_structure(DEMO_WORKBOOK)

    assert report.ok
    assert "Is Available Cash" in {item.name for item in report.extra_columns}


def test_the_demo_fixture_reports_no_extra_columns(demo_report):
    assert demo_report.extra_columns == ()


# --- the CLI (DC-06) --------------------------------------------------------


def _config_for(write_config, workbook) -> None:
    write_config(f'workbook_path = "{workbook}"\n')


def test_check_exits_zero_on_a_conforming_workbook(write_config, demo_workbook, capsys):
    _config_for(write_config, demo_workbook)

    assert main(["check"]) == EXIT_OK
    assert "structure OK" in capsys.readouterr().out


def test_check_exits_non_zero_naming_what_is_missing(write_config, variant_workbooks, capsys):
    _config_for(write_config, variant_workbooks["missing-table"])

    assert main(["check"]) == EXIT_STRUCTURE
    assert "tbl_Transactions" in capsys.readouterr().err


def test_check_exits_non_zero_without_configuration(capsys):
    assert main(["check"]) == EXIT_CONFIG
    assert "No pfti configuration found" in capsys.readouterr().err


def test_check_honours_an_explicit_config_path(tmp_path, demo_workbook, capsys):
    explicit = tmp_path / "elsewhere.toml"
    explicit.write_text(f'workbook_path = "{demo_workbook}"\n', encoding="utf-8")

    assert main(["--config", str(explicit), "check"]) == EXIT_OK
