"""Derives the deliberately-broken workbooks the suite tests against (DEC-06).

One 1.1 MB binary lives in git — ``workbooks/demo.xlsx``. Every broken variant
is built from it at test time, so the variants can never drift from the fixture
and the fixture keeps the charts, form controls and validation extensions that
make the integrity test meaningful.

Every edit shares ``rewrite_package``/``locate_parts`` with production code
(DEC-06): a bug in the byte-preservation primitive can therefore mask itself
here too, which is why the integrity test in test_workbook_integrity.py is
written against the committed fixture directly rather than a derived variant.
Every edit below also asserts that it actually applied, so a fixture update
that invalidates an assumption fails loudly rather than silently yielding a
workbook that is not broken in the way its name claims.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

from pfti.workbook.writer.package import locate_parts, rewrite_package

CONTENT_TYPES_PART = "[Content_Types].xml"

TRANSACTIONS_SHEET = "Transactions"
TRANSACTIONS_TABLE = "tbl_Transactions"

HEADER_ROW = 15
FIRST_DATA_ROW = 16

VARIANTS: tuple[str, ...] = (
    "empty-table",
    "missing-table",
    "missing-account-column",
    "non-date-cell",
)


def build_variant(kind: str, src: Path, dst: Path) -> Path:
    """Write the named broken variant of ``src`` to ``dst``."""
    try:
        builder = _BUILDERS[kind]
    except KeyError:
        raise ValueError(f"Unknown variant {kind!r}; expected one of {list(VARIANTS)}") from None
    builder(Path(src), Path(dst))
    return Path(dst)


_ROW_RE = re.compile(r'<row r="(\d+)"[^>]*/>|<row r="(\d+)"[^>]*>.*?</row>', re.DOTALL)


def _sub_once(
    pattern: str,
    replacement: str | Callable[[re.Match[str]], str],
    xml: str,
    *,
    what: str,
    flags: int = 0,
) -> str:
    """Apply exactly one substitution, or say which assumption broke."""
    result, count = re.subn(pattern, replacement, xml, count=1, flags=flags)
    if count != 1:
        raise AssertionError(f"Could not apply {what}: pattern matched {count} times")
    return result


def _text(transform: Callable[[str], str]) -> Callable[[bytes], bytes]:
    return lambda data: transform(data.decode("utf-8")).encode("utf-8")


# --------------------------------------------------------------------------
# The four variants
# --------------------------------------------------------------------------


def _build_empty_table(src: Path, dst: Path) -> None:
    """Header row present, no data rows at all (REQ-01 AC-02)."""
    sheet_part, table_part = locate_parts(src, TRANSACTIONS_SHEET, TRANSACTIONS_TABLE)

    def strip_data_rows(xml: str) -> str:
        def drop(match: re.Match[str]) -> str:
            number = int(match.group(1) or match.group(2))
            return "" if number >= FIRST_DATA_ROW else match.group(0)

        stripped = _ROW_RE.sub(drop, xml)
        if stripped == xml:
            raise AssertionError("Could not strip data rows: no rows matched")
        return _sub_once(
            r'<dimension ref="([A-Z]+)1:([A-Z]+)\d+"/>',
            rf'<dimension ref="\g<1>1:\g<2>{HEADER_ROW}"/>',
            stripped,
            what="dimension shrink",
        )

    def shrink_table(xml: str) -> str:
        return re.sub(
            r'ref="([A-Z]+)(\d+):([A-Z]+)\d+"',
            rf'ref="\g<1>\g<2>:\g<3>{HEADER_ROW}"',
            xml,
        )

    rewrite_package(src, dst, {sheet_part: _text(strip_data_rows), table_part: _text(shrink_table)})


def _build_missing_table(src: Path, dst: Path) -> None:
    """tbl_Transactions removed entirely (REQ-08 AC-02)."""
    sheet_part, table_part = locate_parts(src, TRANSACTIONS_SHEET, TRANSACTIONS_TABLE)
    directory, _, name = sheet_part.rpartition("/")
    sheet_rels_part = f"{directory}/_rels/{name}.rels"

    def drop_table_parts(xml: str) -> str:
        return _sub_once(
            r"<tableParts .*?</tableParts>|<tableParts[^>]*/>",
            "",
            xml,
            what="tableParts removal",
            flags=re.DOTALL,
        )

    def drop_relationship(xml: str) -> str:
        target = Path(table_part).name
        return _sub_once(
            rf'<Relationship[^>]*Target="[^"]*{re.escape(target)}"[^>]*/>',
            "",
            xml,
            what="table relationship removal",
        )

    def drop_content_type(xml: str) -> str:
        return _sub_once(
            rf'<Override PartName="/{re.escape(table_part)}"[^>]*/>',
            "",
            xml,
            what="table content-type override removal",
        )

    rewrite_package(
        src,
        dst,
        {
            sheet_part: _text(drop_table_parts),
            sheet_rels_part: _text(drop_relationship),
            CONTENT_TYPES_PART: _text(drop_content_type),
        },
        drop=[table_part],
    )


def _build_missing_account_column(src: Path, dst: Path) -> None:
    """The Account column dropped from the table definition (REQ-08 AC-03).

    Only the table part is edited: the ``Account`` ``tableColumn`` goes and the
    table narrows by one column at its right edge. The underlying worksheet
    cells are deliberately left where they are — the structure check reads the
    table definition and must fail before anything reads a row, so shifting a
    thousand rows of cells would buy nothing.
    """
    _, table_part = locate_parts(src, TRANSACTIONS_SHEET, TRANSACTIONS_TABLE)

    def drop_account_column(xml: str) -> str:
        without = _sub_once(
            r'<tableColumn [^>]*name="Account"[^>]*/>',
            "",
            xml,
            what="Account column removal",
        )
        count = int(re.search(r'<tableColumns count="(\d+)">', without).group(1))
        narrowed = _sub_once(
            r'<tableColumns count="\d+">',
            f'<tableColumns count="{count - 1}">',
            without,
            what="tableColumns count decrement",
        )
        return re.sub(
            r'ref="([A-Z]+)(\d+):([A-Z]+)(\d+)"',
            lambda m: f'ref="{m.group(1)}{m.group(2)}:{_shift_column(m.group(3), -1)}{m.group(4)}"',
            narrowed,
        )

    rewrite_package(src, dst, {table_part: _text(drop_account_column)})


def _build_non_date_cell(src: Path, dst: Path) -> None:
    """The first data row's Date cell holds text rather than a date (REQ-01 AC-04)."""
    sheet_part, _ = locate_parts(src, TRANSACTIONS_SHEET, TRANSACTIONS_TABLE)
    cell = f"C{FIRST_DATA_ROW}"

    def corrupt_date(xml: str) -> str:
        return _sub_once(
            rf'<c r="{cell}"([^>]*)>.*?</c>',
            lambda m: (
                f'<c r="{cell}"{_without_type(m.group(1))} t="inlineStr">'
                "<is><t>not a date</t></is></c>"
            ),
            xml,
            what=f"{cell} corruption",
            flags=re.DOTALL,
        )

    rewrite_package(src, dst, {sheet_part: _text(corrupt_date)})


def _without_type(attributes: str) -> str:
    return re.sub(r'\s+t="[^"]*"', "", attributes)


def _shift_column(letters: str, delta: int) -> str:
    index = 0
    for char in letters:
        index = index * 26 + (ord(char) - ord("A") + 1)
    index += delta
    if index < 1:
        raise ValueError(f"Column {letters!r} cannot shift by {delta}")
    out = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        out = chr(ord("A") + remainder) + out
    return out


_BUILDERS: dict[str, Callable[[Path, Path], None]] = {
    "empty-table": _build_empty_table,
    "missing-table": _build_missing_table,
    "missing-account-column": _build_missing_account_column,
    "non-date-cell": _build_non_date_cell,
}
