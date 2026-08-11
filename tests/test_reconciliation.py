"""Classification of an incoming batch against the workbook — REQ-01..05."""

from __future__ import annotations

import datetime
from decimal import Decimal

from pfti.identity import derive_identity
from pfti.model import Transaction, WorkbookModel
from pfti.reconcile import RawIncomingRow, assign_batch_identities, reconcile

_DATE = datetime.date(2026, 1, 15)
_AMOUNT = Decimal("42.50")
_DETAILS = "Coffee shop"
_ACCOUNT = "Checking"
_BUDGET_TYPE = "Expenses"
_BUDGET_POSITION = "Groceries"


def _workbook_transaction(
    row=16,
    *,
    date=_DATE,
    amount=_AMOUNT,
    details=_DETAILS,
    account=_ACCOUNT,
    budget_type=_BUDGET_TYPE,
    budget_position=_BUDGET_POSITION,
    importer_id=None,
) -> Transaction:
    identity = importer_id or derive_identity(date, amount, details, account)
    source = "importer-id" if importer_id else "derived"
    return Transaction(
        row=row,
        date=date,
        amount=amount,
        details=details,
        account=account,
        budget_type=budget_type,
        budget_position=budget_position,
        importer_id=importer_id,
        identity=identity,
        identity_source=source,
    )


def _incoming(
    *,
    date=_DATE,
    amount=_AMOUNT,
    details=_DETAILS,
    account=_ACCOUNT,
    budget_type=_BUDGET_TYPE,
    budget_position=_BUDGET_POSITION,
    importer_id=None,
):
    transactions, collisions = assign_batch_identities(
        [
            RawIncomingRow(
                date=date,
                amount=amount,
                details=details,
                account=account,
                budget_type=budget_type,
                budget_position=budget_position,
                importer_id=importer_id,
            )
        ]
    )
    assert collisions == []
    return transactions[0]


def _workbook(*transactions: Transaction) -> WorkbookModel:
    return WorkbookModel(transactions=list(transactions))


# --- new (REQ-01) ------------------------------------------------------------


def test_an_unmatched_incoming_transaction_is_new():
    result = reconcile(_workbook(_workbook_transaction()), [_incoming(details="Rent", amount=Decimal("1200"))])

    assert len(result.new) == 1
    assert result.known == []
    assert result.changed == []


def test_every_incoming_transaction_is_new_against_an_empty_workbook():
    batch = [_incoming(details="Coffee"), _incoming(details="Rent", amount=Decimal("1200"))]

    result = reconcile(_workbook(), batch)

    assert len(result.new) == 2


# --- known-unchanged (REQ-02) -------------------------------------------------


def test_an_identical_matching_transaction_is_known_unchanged():
    existing = _workbook_transaction(importer_id="src-001")
    incoming = _incoming(importer_id="src-001")

    result = reconcile(_workbook(existing), [incoming])

    assert result.known == [incoming]
    assert result.new == []
    assert result.changed == []


def test_a_calculated_column_only_difference_is_irrelevant_to_reconciliation():
    """IncomingTransaction/Transaction carry only the six user-entered fields —
    there is no calculated-column field to differ, so this is known-unchanged
    by construction."""
    existing = _workbook_transaction(importer_id="src-001")
    incoming = _incoming(importer_id="src-001")

    result = reconcile(_workbook(existing), [incoming])

    assert result.known == [incoming]


def test_whitespace_only_details_difference_is_known_unchanged():
    existing = _workbook_transaction(importer_id="src-001", details="Coffee  shop")
    incoming = _incoming(importer_id="src-001", details=" Coffee shop ")

    result = reconcile(_workbook(existing), [incoming])

    assert result.known == [incoming]
    assert result.changed == []


# --- changed (REQ-03) ---------------------------------------------------------


def test_a_different_amount_on_a_shared_importer_id_is_changed():
    existing = _workbook_transaction(importer_id="src-001", amount=Decimal("42.50"))
    incoming = _incoming(importer_id="src-001", amount=Decimal("45.00"))

    result = reconcile(_workbook(existing), [incoming])

    assert result.new == []
    assert result.known == []
    assert len(result.changed) == 1
    assert result.changed[0].incoming == incoming
    assert result.changed[0].existing == existing
    assert "amount" in result.changed[0].changed_fields


def test_a_different_budget_position_on_a_shared_importer_id_is_changed():
    existing = _workbook_transaction(importer_id="src-001", budget_position="Groceries")
    incoming = _incoming(importer_id="src-001", budget_position="Dining out")

    result = reconcile(_workbook(existing), [incoming])

    assert len(result.changed) == 1
    assert "budget_position" in result.changed[0].changed_fields


# --- derived identity never tracked as changed (REQ-04) ----------------------


def test_a_derived_identity_transaction_differing_in_amount_is_new_not_changed():
    existing = _workbook_transaction(row=16, amount=Decimal("42.50"))
    incoming = _incoming(amount=Decimal("99.99"))

    result = reconcile(_workbook(existing), [incoming])

    assert result.changed == []
    assert len(result.new) == 1


def test_a_derived_identity_transaction_identical_in_every_field_is_known_unchanged():
    existing = _workbook_transaction(row=16, account="Checking")
    incoming = _incoming(account="Checking")

    result = reconcile(_workbook(existing), [incoming])

    assert result.known == [incoming]
    assert result.new == []


def test_a_derived_identity_match_differing_only_in_budget_position_is_new():
    """date/amount/details/account (the hashed fields) are identical, so the
    identity matches — but budget_position differs and derived identities are
    never tracked as changed (REQ-04), so this is new, not changed."""
    existing = _workbook_transaction(row=16, budget_position="Groceries")
    incoming = _incoming(budget_position="Dining out")

    result = reconcile(_workbook(existing), [incoming])

    assert result.changed == []
    assert len(result.new) == 1


# --- collisions never classified (REQ-05 AC-02) -------------------------------


def test_a_within_batch_collision_matching_the_workbook_is_still_not_classified():
    existing = _workbook_transaction(importer_id="dup-001")
    raw = RawIncomingRow(
        date=_DATE,
        amount=_AMOUNT,
        details=_DETAILS,
        account=_ACCOUNT,
        budget_type=_BUDGET_TYPE,
        budget_position=_BUDGET_POSITION,
        importer_id="dup-001",
    )
    batch, collisions = assign_batch_identities([raw, raw])
    assert batch == []
    assert len(collisions) == 1

    result = reconcile(_workbook(existing), batch)

    assert result.new == []
    assert result.known == []
    assert result.changed == []
