"""The structure gate (REQ-08).

Everything else in pfti assumes the workbook has a particular shape. A future
version of the suite, a renamed column, or simply the wrong file would
otherwise be read into a plausible-looking but wrong model — and the first
thing built on a wrong model is a write. So nothing reads and nothing writes
until this passes.

The expected shape is IFC-workbook-structure's tolerances, transcribed below.
"""

from __future__ import annotations

import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import openpyxl
from openpyxl.workbook.workbook import Workbook

TRANSACTIONS_SHEET = "Transactions"
TRANSACTIONS_TABLE = "tbl_Transactions"

#: The six columns the user fills in. Absence of any one is a hard failure.
TRANSACTION_USER_COLUMNS: tuple[str, ...] = (
    "Date",
    "Amount",
    "Details",
    "Account",
    "Budget Type",
    "Budget Position",
)

#: The six the workbook computes. Also required — the importer must not widen a
#: table whose calculated columns are not the ones it was designed against.
TRANSACTION_CALCULATED_COLUMNS: tuple[str, ...] = (
    "Effective Date",
    "Budget Category",
    "Account Type",
    "Account Category",
    "Account Horizon",
    "Is Available Cash",
)


@dataclass(frozen=True)
class ExpectedTable:
    """One table the importer requires, and the columns it requires of it."""

    name: str
    sheet: str
    columns: tuple[str, ...]


EXPECTED_TABLES: tuple[ExpectedTable, ...] = (
    ExpectedTable(
        name=TRANSACTIONS_TABLE,
        sheet=TRANSACTIONS_SHEET,
        columns=TRANSACTION_USER_COLUMNS + TRANSACTION_CALCULATED_COLUMNS,
    ),
    # The account vocabulary.
    ExpectedTable(name="tbl_Assets", sheet="Net Worth", columns=("Category", "Asset")),
    ExpectedTable(name="tbl_Liabilities", sheet="Net Worth", columns=("Category", "Liability")),
    # The budget position vocabulary, one table per budget type.
    ExpectedTable(name="tbl_Income", sheet="Budget", columns=("Category", "Income")),
    ExpectedTable(name="tbl_Expenses", sheet="Budget", columns=("Category", "Expenses")),
    ExpectedTable(name="tbl_Savings", sheet="Budget", columns=("Category", "Savings")),
    ExpectedTable(name="tbl_Debt", sheet="Budget", columns=("Category", "Debt")),
)


@dataclass(frozen=True)
class MissingItem:
    """One thing the workbook should have had and did not."""

    kind: Literal["sheet", "table", "column"]
    name: str
    sheet: str | None = None
    table: str | None = None

    def __str__(self) -> str:
        if self.kind == "sheet":
            return f"sheet {self.name!r}"
        if self.kind == "table":
            return f"table {self.name!r} on sheet {self.sheet!r}"
        return f"column {self.name!r} of table {self.table!r}"


@dataclass(frozen=True)
class StructureReport:
    """What the check found. ``ok`` is the gate; ``missing`` is the explanation."""

    path: Path
    missing: tuple[MissingItem, ...] = ()
    extra_columns: tuple[MissingItem, ...] = ()
    """Columns present but unknown to the importer. Informational only — an
    extra column is not evidence the expected ones are wrong (REQ-08 AC-04)."""

    @property
    def ok(self) -> bool:
        return not self.missing

    def describe(self) -> str:
        if self.ok:
            return f"{self.path}: structure OK"
        lines = [f"{self.path}: unrecognised workbook structure"]
        lines += [f"  missing {item}" for item in self.missing]
        return "\n".join(lines)


def check_structure(path: Path) -> StructureReport:
    """Gate every read and every write on the workbook having the expected shape.

    Opens the workbook read-only in the sense that matters: ``save()`` is never
    called, so the file on disk is untouched whatever this returns.
    """
    path = Path(path)
    with _opened(path) as workbook:
        return _check(path, workbook)


def _check(path: Path, workbook: Workbook) -> StructureReport:
    missing: list[MissingItem] = []
    extra: list[MissingItem] = []

    sheet_names = set(workbook.sheetnames)
    for sheet in dict.fromkeys(table.sheet for table in EXPECTED_TABLES):
        if sheet not in sheet_names:
            missing.append(MissingItem(kind="sheet", name=sheet))

    for expected in EXPECTED_TABLES:
        if expected.sheet not in sheet_names:
            # The sheet is already reported; naming its tables too would be noise.
            continue

        worksheet = workbook[expected.sheet]
        if expected.name not in worksheet.tables:
            missing.append(MissingItem(kind="table", name=expected.name, sheet=expected.sheet))
            continue

        table = worksheet.tables[expected.name]
        present = [column.name for column in table.tableColumns]
        for column in expected.columns:
            if column not in present:
                missing.append(
                    MissingItem(
                        kind="column", name=column, sheet=expected.sheet, table=expected.name
                    )
                )
        for column in present:
            if column not in expected.columns:
                extra.append(
                    MissingItem(
                        kind="column", name=column, sheet=expected.sheet, table=expected.name
                    )
                )

    return StructureReport(path=path, missing=tuple(missing), extra_columns=tuple(extra))


@contextmanager
def _opened(path: Path) -> Iterator[Workbook]:
    """Open a workbook for inspection only.

    openpyxl warns that it will drop the suite's data-validation, conditional
    formatting and chart extensions. That is true of anything it *saves*, and
    pfti never saves through openpyxl — the one write path in this work item
    rewrites the OOXML package directly — so the warnings are noise here.
    """
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
        workbook = openpyxl.load_workbook(path, data_only=False, keep_links=False)
    try:
        yield workbook
    finally:
        workbook.close()
