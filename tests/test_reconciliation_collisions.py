"""Within-batch identity collision detection — REQ-05, DEC-01, DEC-03."""

from __future__ import annotations

import datetime
from decimal import Decimal

from pfti.identity import derive_identity
from pfti.reconcile import RawIncomingRow, assign_batch_identities


def _row(
    *,
    date=datetime.date(2026, 1, 15),
    amount=Decimal("10.00"),
    details="Coffee",
    account="Checking",
    budget_type="Expenses",
    budget_position="Groceries",
    importer_id=None,
) -> RawIncomingRow:
    return RawIncomingRow(
        date=date,
        amount=amount,
        details=details,
        account=account,
        budget_type=budget_type,
        budget_position=budget_position,
        importer_id=importer_id,
    )


# --- identity assignment (DC-01, DC-02) -------------------------------------


def test_a_row_with_an_importer_id_uses_it_verbatim():
    transactions, collisions = assign_batch_identities([_row(importer_id="src-001")])

    assert transactions[0].identity == "src-001"
    assert transactions[0].identity_source == "importer-id"
    assert collisions == []


def test_a_row_without_an_importer_id_derives_its_identity():
    row = _row(importer_id=None)

    transactions, _ = assign_batch_identities([row])

    expected = derive_identity(row.date, row.amount, row.details, row.account)
    assert transactions[0].identity == expected
    assert transactions[0].identity_source == "derived"


# --- within-batch collisions (DC-03, DC-04) ---------------------------------


def test_two_rows_sharing_a_derived_identity_are_grouped_as_a_collision():
    row_a = _row(details="Coffee")
    row_b = _row(details="Coffee")

    transactions, collisions = assign_batch_identities([row_a, row_b])

    assert transactions == []
    assert len(collisions) == 1
    assert len(collisions[0].transactions) == 2


def test_two_rows_sharing_an_importer_id_are_also_grouped_as_a_collision():
    row_a = _row(importer_id="dup-001", details="First")
    row_b = _row(importer_id="dup-001", details="Second")

    transactions, collisions = assign_batch_identities([row_a, row_b])

    assert transactions == []
    assert len(collisions) == 1


def test_a_batch_with_no_collisions_returns_every_row_and_no_collisions():
    row_a = _row(details="Coffee")
    row_b = _row(details="Rent", amount=Decimal("1200.00"))

    transactions, collisions = assign_batch_identities([row_a, row_b])

    assert len(transactions) == 2
    assert collisions == []
    assert all(t.identity for t in transactions)


def test_only_the_colliding_rows_are_excluded_others_still_classified():
    colliding_a = _row(details="Coffee")
    colliding_b = _row(details="Coffee")
    clean = _row(details="Rent", amount=Decimal("1200.00"))

    transactions, collisions = assign_batch_identities([colliding_a, colliding_b, clean])

    assert len(transactions) == 1
    assert transactions[0].details == "Rent"
    assert len(collisions) == 1
    assert len(collisions[0].transactions) == 2
