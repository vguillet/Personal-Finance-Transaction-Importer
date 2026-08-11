"""The canonical data types the rest of pfti speaks in.

Pure dataclasses — no I/O, no openpyxl. Everything that reads the workbook
converts into these; everything downstream reads only these.
"""

from __future__ import annotations

import datetime
import decimal
from dataclasses import dataclass, field
from typing import Literal

BudgetType = Literal["Income", "Expenses", "Savings", "Debt"]
IdentitySource = Literal["importer-id", "derived"]
ReadIssueKind = Literal["unreadable-value", "identity-collision", "incomplete-identity-inputs"]
AccountKind = Literal["asset", "liability"]


@dataclass(frozen=True)
class Transaction:
    """One row of tbl_Transactions in canonical form.

    Carries its worksheet row number so every ``ReadIssue`` about it can be
    reported against a place the user can find in Excel.
    """

    row: int
    date: datetime.date
    amount: decimal.Decimal
    details: str
    account: str | None
    budget_type: BudgetType | None
    budget_position: str | None
    importer_id: str | None
    identity: str
    identity_source: IdentitySource
    incomplete_identity_inputs: bool = False


@dataclass(frozen=True)
class IncomingTransaction:
    """A not-yet-imported transaction — identity-bearing, but with no worksheet
    position (DEC-01, WI-reconciliation-engine). Reconciliation classifies these
    against the workbook's Transactions.
    """

    date: datetime.date
    amount: decimal.Decimal
    details: str
    account: str | None
    budget_type: BudgetType | None
    budget_position: str | None
    importer_id: str | None
    identity: str
    identity_source: IdentitySource


@dataclass(frozen=True)
class Account:
    name: str
    category: str
    kind: AccountKind


@dataclass(frozen=True)
class BudgetPosition:
    name: str
    budget_type: BudgetType
    category: str


@dataclass(frozen=True)
class ReadIssue:
    """Anything the reader could not do cleanly, always anchored to a row."""

    row: int
    kind: ReadIssueKind
    message: str
    column: str | None = None


@dataclass(frozen=True)
class AccountVocabulary:
    """The accounts the workbook recognises, read from tbl_Assets and tbl_Liabilities.

    Keyed by name alone (DEC-04) — the two source tables are disjoint
    namespaces in practice.
    """

    by_name: dict[str, Account] = field(default_factory=dict)

    def recognises(self, name: str) -> bool:
        return name in self.by_name


@dataclass(frozen=True)
class BudgetPositionVocabulary:
    """The budget positions the workbook recognises, read from the four Budget-sheet tables.

    Keyed by (budget_type, name) (DEC-04) so the same name declared under two
    budget types is retained as two entries rather than one overwriting the
    other.
    """

    by_key: dict[tuple[BudgetType, str], BudgetPosition] = field(default_factory=dict)

    def recognises(self, name: str) -> bool:
        return any(key[1] == name for key in self.by_key)

    def lookup(self, name: str, budget_type: BudgetType) -> BudgetPosition | None:
        return self.by_key.get((budget_type, name))


@dataclass(frozen=True)
class WorkbookModel:
    transactions: list[Transaction] = field(default_factory=list)
    accounts: AccountVocabulary = field(default_factory=AccountVocabulary)
    budget_positions: BudgetPositionVocabulary = field(default_factory=BudgetPositionVocabulary)
    issues: list[ReadIssue] = field(default_factory=list)
