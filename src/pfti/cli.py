"""Command line entry point.

Thin by design: it resolves configuration, calls one component, and turns the
result into an exit code and a message. No logic lives here.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from .config import load_config
from .errors import PftiError
from .structure import check_structure

EXIT_OK = 0
EXIT_STRUCTURE = 1
EXIT_CONFIG = 2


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

    raise AssertionError(f"Unhandled command {args.command!r}")  # pragma: no cover


def _check(workbook_path: Path) -> int:
    report = check_structure(workbook_path)
    if report.ok:
        print(report.describe())
        return EXIT_OK
    print(report.describe(), file=sys.stderr)
    return EXIT_STRUCTURE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
