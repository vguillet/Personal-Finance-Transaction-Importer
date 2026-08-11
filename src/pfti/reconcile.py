"""Reconciliation: classifying an incoming batch against the workbook (REQ-01..05).

Pure logic, no I/O (CON-04). assign_batch_identities runs first and on its
own: it assigns an identity to every incoming row and groups within-batch
collisions, so a colliding record structurally never reaches classification
(DEC-03).
"""

from __future__ import annotations

import datetime
import decimal
import re
from collections import defaultdict
from dataclasses import dataclass, field

from .identity import derive_identity
from .model import BudgetType, IncomingTransaction, Transaction, WorkbookModel

_WHITESPACE_RUN = re.compile(r"\s+")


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


@dataclass(frozen=True)
class ChangedTransaction:
    """An incoming transaction paired with the existing workbook row it updates (REQ-03)."""

    incoming: IncomingTransaction
    existing: Transaction
    changed_fields: list[str]


@dataclass(frozen=True)
class ReconciliationResult:
    """The classification of one incoming batch against the workbook."""

    new: list[IncomingTransaction] = field(default_factory=list)
    known: list[IncomingTransaction] = field(default_factory=list)
    changed: list[ChangedTransaction] = field(default_factory=list)
    collisions: list[BatchCollision] = field(default_factory=list)


def _normalise_details(text: str) -> str:
    """Same normalisation DEC-02 (workbook-model) applies for identity derivation.

    Duplicated rather than shared with identity.py's derive_identity, since the
    two operate on different inputs (a single field vs. a joined digest
    payload) — see DEC-02 (reconciliation-engine)'s consequences.
    """
    return _WHITESPACE_RUN.sub(" ", text.strip())


def _changed_fields(incoming: IncomingTransaction, existing: Transaction) -> list[str]:
    """The names of the six user-entered fields that differ (DEC-02's normalisation for details)."""
    differing = []
    if incoming.date != existing.date:
        differing.append("date")
    if incoming.amount != existing.amount:
        differing.append("amount")
    if _normalise_details(incoming.details) != _normalise_details(existing.details):
        differing.append("details")
    if incoming.account != existing.account:
        differing.append("account")
    if incoming.budget_type != existing.budget_type:
        differing.append("budget_type")
    if incoming.budget_position != existing.budget_position:
        differing.append("budget_position")
    return differing


def reconcile(
    workbook: WorkbookModel,
    batch: list[IncomingTransaction],
    collisions: list[BatchCollision] | None = None,
) -> ReconciliationResult:
    """Classify each non-colliding incoming transaction against the workbook.

    Builds the identity index first-occurrence-wins over any pre-existing
    workbook-side collision (DEC-04). A transaction whose identity matches
    nothing is new (REQ-01). A match with none of the six user-entered fields
    differing is known-unchanged (REQ-02). A match sharing an importer ID
    (identity_source == 'importer-id') that differs in any of those fields is
    changed (REQ-03). A match with a derived identity that differs is treated
    as new instead — derived identities are never tracked as changed (REQ-04).
    """
    index: dict[str, Transaction] = {}
    for transaction in workbook.transactions:
        if transaction.identity not in index:
            index[transaction.identity] = transaction

    new: list[IncomingTransaction] = []
    known: list[IncomingTransaction] = []
    changed: list[ChangedTransaction] = []

    for incoming in batch:
        existing = index.get(incoming.identity)
        if existing is None:
            new.append(incoming)
            continue

        differing = _changed_fields(incoming, existing)
        if not differing:
            known.append(incoming)
        elif incoming.identity_source == "importer-id":
            changed.append(
                ChangedTransaction(incoming=incoming, existing=existing, changed_fields=differing)
            )
        else:
            new.append(incoming)

    return ReconciliationResult(new=new, known=known, changed=changed, collisions=collisions or [])
