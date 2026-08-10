"""Deterministic transaction identity (REQ-03, DEC-02).

Pure logic, no I/O — this module imports neither openpyxl nor any filesystem
API (DC-06). It derives an identity per row and reports collisions rather than
resolving them; resolving what a shared identity means is MS-02's job, not
this work item's (CON-03).
"""

from __future__ import annotations

import datetime
import decimal
import hashlib
import re
from collections import defaultdict
from dataclasses import dataclass

from .model import BudgetType, ReadIssue, Transaction

_SEPARATOR = "\x1f"
_WHITESPACE_RUN = re.compile(r"\s+")


@dataclass(frozen=True)
class RawTransactionRow:
    """A row already parsed into its canonical field types, awaiting an identity.

    The input to ``assign_identities`` — everything a ``Transaction`` needs
    except the identity fields, which is what this module adds.
    """

    row: int
    date: datetime.date
    amount: decimal.Decimal
    details: str
    account: str | None
    budget_type: BudgetType | None
    budget_position: str | None
    importer_id: str | None


def derive_identity(
    date: datetime.date,
    amount: decimal.Decimal,
    details: str,
    account: str | None,
) -> str:
    """Produce the deterministic identity of a row that carries no importer ID.

    Identical for two calls with the same inputs, and for ``details`` differing
    only in surrounding or repeated internal whitespace. Prefixed ``'d-'`` so a
    derived identity cannot collide with a future importer-written ID.
    """
    normalised_details = _WHITESPACE_RUN.sub(" ", details.strip())
    normalised_account = (account or "").strip()
    payload = _SEPARATOR.join(
        (
            date.isoformat(),
            format(amount, ".2f"),
            normalised_details,
            normalised_account,
        )
    )
    digest = hashlib.blake2b(payload.encode("utf-8"), digest_size=16).hexdigest()
    return f"d-{digest}"


def assign_identities(
    raw_rows: list[RawTransactionRow],
) -> tuple[list[Transaction], list[ReadIssue]]:
    """Attach an identity to every row and surface collisions.

    A row with a non-empty importer ID takes that ID as identity (REQ-03
    AC-01). Otherwise the identity is derived (REQ-03 AC-02, AC-04). Two rows
    that end up sharing an identity are both returned — never collapsed — and
    reported as one ``identity-collision`` issue naming every row involved
    (REQ-03 AC-03). A row deriving its identity from an empty account is
    flagged ``incomplete_identity_inputs`` (REQ-03 AC-05).
    """
    transactions: list[Transaction] = []
    issues: list[ReadIssue] = []

    for raw in raw_rows:
        importer_id = (raw.importer_id or "").strip() or None
        if importer_id is not None:
            identity = importer_id
            source = "importer-id"
            incomplete = False
        else:
            identity = derive_identity(raw.date, raw.amount, raw.details, raw.account)
            source = "derived"
            incomplete = raw.account is None or not raw.account.strip()

        transactions.append(
            Transaction(
                row=raw.row,
                date=raw.date,
                amount=raw.amount,
                details=raw.details,
                account=raw.account,
                budget_type=raw.budget_type,
                budget_position=raw.budget_position,
                importer_id=raw.importer_id,
                identity=identity,
                identity_source=source,
                incomplete_identity_inputs=incomplete,
            )
        )
        if incomplete:
            issues.append(
                ReadIssue(
                    row=raw.row,
                    kind="incomplete-identity-inputs",
                    column="Account",
                    message=f"Row {raw.row}: empty Account; identity derived without it.",
                )
            )

    issues.extend(_collision_issues(transactions))
    return transactions, issues


def _collision_issues(transactions: list[Transaction]) -> list[ReadIssue]:
    by_identity: dict[str, list[Transaction]] = defaultdict(list)
    for transaction in transactions:
        by_identity[transaction.identity].append(transaction)

    issues: list[ReadIssue] = []
    for identity, group in by_identity.items():
        if len(group) < 2:
            continue
        rows = sorted(t.row for t in group)
        row_list = ", ".join(str(r) for r in rows)
        issues.append(
            ReadIssue(
                row=rows[0],
                kind="identity-collision",
                message=f"Rows {row_list} share identity {identity!r}.",
            )
        )
    return issues
