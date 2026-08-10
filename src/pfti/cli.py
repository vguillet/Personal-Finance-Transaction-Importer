"""Command line entry point.

Thin by design: it resolves configuration, calls one component, and turns the
result into an exit code and a message. No logic lives here.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .config import Config, load_config
from .errors import PftiError
from .reader import read_workbook
from .structure import check_structure
from .workbook.writer.id_column import provision_id_column

EXIT_OK = 0
EXIT_STRUCTURE = 1
EXIT_CONFIG = 2
EXIT_WRITE_FAILED = 3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pfti",
        description="Reconcile financial sources against your personal finance workbook.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="path to a pfti.toml, bypassing the usual discovery order",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)
    subcommands.add_parser("check", help="verify the workbook has the expected structure")
    subcommands.add_parser(
        "init-id-column", help="add the Importer ID column to tbl_Transactions, if absent"
    )
    subcommands.add_parser(
        "read", help="read transactions and the account/budget-position vocabularies"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
    except PftiError as error:
        print(error, file=sys.stderr)
        return EXIT_CONFIG

    if args.command == "check":
        return _check(config.workbook_path)
    if args.command == "init-id-column":
        return _init_id_column(config)
    if args.command == "read":
        return _read(config.workbook_path)

    raise AssertionError(f"Unhandled command {args.command!r}")  # pragma: no cover


def _check(workbook_path: Path) -> int:
    report = check_structure(workbook_path)
    if report.ok:
        print(report.describe())
        return EXIT_OK
    print(report.describe(), file=sys.stderr)
    return EXIT_STRUCTURE


def _init_id_column(config: Config) -> int:
    report = check_structure(config.workbook_path)
    if not report.ok:
        print(report.describe(), file=sys.stderr)
        return EXIT_STRUCTURE

    try:
        result = provision_id_column(config.workbook_path, config.backup_dir)
    except PftiError as error:
        print(error, file=sys.stderr)
        return EXIT_WRITE_FAILED

    if result.added:
        print(f"Importer ID column added to {result.path}. Backup: {result.backup_path}")
    else:
        print(f"{result.path} already has the Importer ID column; nothing to do.")
    return EXIT_OK


def _read(workbook_path: Path) -> int:
    report = check_structure(workbook_path)
    if not report.ok:
        print(report.describe(), file=sys.stderr)
        return EXIT_STRUCTURE

    model = read_workbook(workbook_path)
    print(f"Transactions: {len(model.transactions)}")
    print(f"Accounts: {len(model.accounts.by_name)}")
    print(f"Budget positions: {len(model.budget_positions.by_key)}")
    for issue in sorted(model.issues, key=lambda i: i.row):
        print(f"  row {issue.row}: [{issue.kind}] {issue.message}")
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
