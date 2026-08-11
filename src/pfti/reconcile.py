"""Reconciliation: classifying an incoming batch against the workbook (REQ-01..05).

Pure logic, no I/O (CON-04). assign_batch_identities runs first and on its
own: it assigns an identity to every incoming row and groups within-batch
collisions, so a colliding record structurally never reaches classification
(DEC-03).
"""

from __future__ import annotations

import datetime
import decimal
from collections import defaultdict
from dataclasses import dataclass

from .identity import derive_identity
from .model import BudgetType, IncomingTransaction


@dataclass(frozen=True)
class RawIncomingRow:
    """An incoming row already parsed into its canonical field types, awaiting
    an identity — the input to ``assign_batch_identities``.
    """

    date: datetime.date
    amount: decimal.Decimal
    details: str
    account: str | None
    budget_type: BudgetType | None
    budget_position: str | None
    importer_id: str | None


@dataclass(frozen=True)
class BatchCollision:
    """Two or more incoming rows in one batch that derive the same identity (REQ-05)."""

    identity: str
    transactions: list[IncomingTransaction]


def assign_batch_identities(
    raw_rows: list[RawIncomingRow],
) -> tuple[list[IncomingTransaction], list[BatchCollision]]:
    """Assign an identity to every incoming row and group within-batch collisions.

    A row with a non-empty importer ID takes that ID as identity, mirroring
    MS-01's assign_identities. Otherwise the identity is derived via MS-01's
    derive_identity, over the same four normalised fields. Two rows sharing an
    identity are grouped into a BatchCollision and excluded from the returned
    transaction list (REQ-05 AC-01) — never classified.
    """
    assigned: list[IncomingTransaction] = []
    for raw in raw_rows:
        importer_id = (raw.importer_id or "").strip() or None
        if importer_id is not None:
            identity = importer_id
            source = "importer-id"
        else:
            identity = derive_identity(raw.date, raw.amount, raw.details, raw.account)
            source = "derived"

        assigned.append(
            IncomingTransaction(
                date=raw.date,
                amount=raw.amount,
                details=raw.details,
                account=raw.account,
                budget_type=raw.budget_type,
                budget_position=raw.budget_position,
                importer_id=raw.importer_id,
                identity=identity,
                identity_source=source,
            )
        )

    by_identity: dict[str, list[IncomingTransaction]] = defaultdict(list)
    for transaction in assigned:
        by_identity[transaction.identity].append(transaction)

    transactions: list[IncomingTransaction] = []
    collisions: list[BatchCollision] = []
    for identity, group in by_identity.items():
        if len(group) >= 2:
            collisions.append(BatchCollision(identity=identity, transactions=group))
        else:
            transactions.append(group[0])

    return transactions, collisions
