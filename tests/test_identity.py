"""Transaction identity derivation and assignment — REQ-03, DEC-02, DEC-03."""

from __future__ import annotations

import datetime
import decimal

import pytest

from pfti.identity import RawTransactionRow, assign_identities, derive_identity

DATE = datetime.date(2026, 1, 15)
AMOUNT = decimal.Decimal("42.50")


def _row(row=1, **overrides) -> RawTransactionRow:
    fields = dict(
        row=row,
        date=DATE,
        amount=AMOUNT,
        details="Coffee shop",
        account="Checking",
        budget_type="Expenses",
        budget_position="Dining",
        importer_id=None,
    )
    fields.update(overrides)
    return RawTransactionRow(**fields)


# --- importer-id rows take that ID verbatim (DC-01 / AC-01) ----------------


def test_a_row_with_an_importer_id_uses_it_verbatim():
    transactions, issues = assign_identities([_row(importer_id="abc-123")])

    assert transactions[0].identity == "abc-123"
    assert transactions[0].identity_source == "importer-id"
    assert issues == []


def test_a_row_with_a_blank_importer_id_derives_instead():
    transactions, _ = assign_identities([_row(importer_id="   ")])

    assert transactions[0].identity_source == "derived"
    assert transactions[0].identity.startswith("d-")


# --- derive_identity determinism and prefix (DC-02 / AC-02) ----------------


def test_derive_identity_is_deterministic():
    first = derive_identity(DATE, AMOUNT, "Coffee shop", "Checking")
    second = derive_identity(DATE, AMOUNT, "Coffee shop", "Checking")

    assert first == second


def test_every_derived_identity_is_prefixed():
    identity = derive_identity(DATE, AMOUNT, "Coffee shop", "Checking")

    assert identity.startswith("d-")


def test_different_amounts_derive_different_identities():
    a = derive_identity(DATE, decimal.Decimal("10.00"), "x", "Checking")
    b = derive_identity(DATE, decimal.Decimal("10.01"), "x", "Checking")

    assert a != b


# --- whitespace normalisation (DC-03 / AC-04) -------------------------------


def test_surrounding_and_repeated_internal_whitespace_does_not_change_identity():
    a = derive_identity(DATE, AMOUNT, "Coffee   shop", "Checking")
    b = derive_identity(DATE, AMOUNT, "  Coffee shop  ", "Checking")

    assert a == b


def test_differing_case_does_change_identity():
    a = derive_identity(DATE, AMOUNT, "Coffee Shop", "Checking")
    b = derive_identity(DATE, AMOUNT, "coffee shop", "Checking")

    assert a != b


# --- collision reporting (DC-04 / AC-03) ------------------------------------


def test_two_identical_rows_are_both_returned_and_flagged_as_a_collision():
    rows = [_row(row=5), _row(row=9)]

    transactions, issues = assign_identities(rows)

    assert len(transactions) == 2
    assert transactions[0].identity == transactions[1].identity
    collisions = [i for i in issues if i.kind == "identity-collision"]
    assert len(collisions) == 1
    assert "5" in collisions[0].message and "9" in collisions[0].message


def test_rows_differing_in_any_hashed_field_do_not_collide():
    rows = [_row(row=1), _row(row=2, details="Different shop")]

    _, issues = assign_identities(rows)

    assert [i for i in issues if i.kind == "identity-collision"] == []


def test_three_way_collision_is_a_single_issue_naming_all_rows():
    rows = [_row(row=1), _row(row=2), _row(row=3)]

    _, issues = assign_identities(rows)

    collisions = [i for i in issues if i.kind == "identity-collision"]
    assert len(collisions) == 1
    assert all(str(r) in collisions[0].message for r in (1, 2, 3))


def test_importer_id_rows_do_not_collide_with_unrelated_derived_rows():
    rows = [_row(row=1, importer_id="fixed-id"), _row(row=2)]

    _, issues = assign_identities(rows)

    assert [i for i in issues if i.kind == "identity-collision"] == []


# --- incomplete identity inputs (DC-05 / AC-05) -----------------------------


def test_an_empty_account_still_derives_deterministically_and_is_flagged():
    transactions, issues = assign_identities([_row(row=7, account=None)])

    transaction = transactions[0]
    assert transaction.identity.startswith("d-")
    assert transaction.incomplete_identity_inputs is True
    flags = [i for i in issues if i.kind == "incomplete-identity-inputs"]
    assert len(flags) == 1
    assert flags[0].row == 7


def test_a_blank_account_string_is_also_incomplete():
    transactions, _ = assign_identities([_row(account="   ")])

    assert transactions[0].incomplete_identity_inputs is True


def test_a_present_account_is_not_flagged_incomplete():
    transactions, issues = assign_identities([_row(account="Checking")])

    assert transactions[0].incomplete_identity_inputs is False
    assert [i for i in issues if i.kind == "incomplete-identity-inputs"] == []


def test_an_importer_id_row_with_no_account_is_not_flagged_incomplete():
    """Incompleteness is about the *derived* identity's inputs, not the row generally."""
    transactions, issues = assign_identities([_row(account=None, importer_id="fixed-id")])

    assert transactions[0].incomplete_identity_inputs is False
    assert issues == []


# --- purity (DC-06) ---------------------------------------------------------


def test_amount_is_decimal_throughout():
    transactions, _ = assign_identities([_row()])

    assert isinstance(transactions[0].amount, decimal.Decimal)


def test_module_imports_no_io_or_openpyxl():
    """DC-06 — the module's own import statements name neither openpyxl nor a filesystem API."""
    import ast

    import pfti.identity as identity_module

    with open(identity_module.__file__, encoding="utf-8") as handle:
        tree = ast.parse(handle.read())

    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])

    assert "openpyxl" not in imported
    assert not imported & {"pathlib", "os", "io"}
