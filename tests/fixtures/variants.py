"""Derives the deliberately-broken workbooks the suite tests against (DEC-06).

One 1.1 MB binary lives in git — ``workbooks/demo.xlsx``. Every broken variant
is built from it at test time, so the variants can never drift from the fixture
and the fixture keeps the charts, form controls and validation extensions that
make the integrity test meaningful.

The ZIP rewriting here is deliberately self-contained: ``rewrite_package``
arrives with TASK-07, and this module switches onto it then. Until it does,
every edit below asserts that it actually applied, so a fixture update that
invalidates an assumption fails loudly rather than silently yielding a workbook
that is not broken in the way its name claims.
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable, Collection, Mapping
from pathlib import Path

WORKBOOK_PART = "xl/workbook.xml"
WORKBOOK_RELS_PART = "xl/_rels/workbook.xml.rels"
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


# --------------------------------------------------------------------------
# Part resolution
# --------------------------------------------------------------------------


def locate_parts(src: Path, sheet: str, table: str) -> tuple[str, str]:
    """Resolve which ZIP parts hold ``sheet`` and ``table``.

    Walks workbook.xml -> workbook.xml.rels -> the sheet's own rels ->
    tableParts, so no part number is hard-coded and a re-saved fixture that
    renumbers its parts still works.
    """
    with zipfile.ZipFile(src) as archive:
        workbook = archive.read(WORKBOOK_PART).decode("utf-8")
        match = re.search(rf'<sheet[^>]*name="{re.escape(sheet)}"[^>]*/>', workbook)
        if match is None:
            raise LookupError(f"No sheet named {sheet!r} in {src}")
        rel_id = re.search(r'r:id="([^"]+)"', match.group()).group(1)

        sheet_part = "xl/" + _rel_target(archive.read(WORKBOOK_RELS_PART).decode("utf-8"), rel_id)

        sheet_rels_part = _rels_part_for(sheet_part)
        sheet_rels = archive.read(sheet_rels_part).decode("utf-8")
        sheet_xml = archive.read(sheet_part).decode("utf-8")

        for table_rel_id in re.findall(r'<tablePart r:id="([^"]+)"/>', sheet_xml):
            target = _rel_target(sheet_rels, table_rel_id)
            candidate = _normalise_part(sheet_part, target)
            if f'name="{table}"' in archive.read(candidate).decode("utf-8"):
                return sheet_part, candidate

    raise LookupError(f"No table named {table!r} on sheet {sheet!r} in {src}")


def _rel_target(rels_xml: str, rel_id: str) -> str:
    match = re.search(rf'<Relationship[^>]*Id="{re.escape(rel_id)}"[^>]*/>', rels_xml)
    if match is None:
        raise LookupError(f"No relationship {rel_id!r}")
    return re.search(r'Target="([^"]+)"', match.group()).group(1)


def _rels_part_for(part: str) -> str:
    directory, _, name = part.rpartition("/")
    return f"{directory}/_rels/{name}.rels"


def _normalise_part(from_part: str, target: str) -> str:
    """Resolve a relationship target relative to the part that declared it."""
    return _posix_normpath(Path(from_part).parent / target)


def _posix_normpath(path: Path) -> str:
    parts: list[str] = []
    for segment in path.as_posix().split("/"):
        if segment in ("", "."):
            continue
        if segment == "..":
            parts.pop()
        else:
            parts.append(segment)
    return "/".join(parts)


# --------------------------------------------------------------------------
# Package rewriting
# --------------------------------------------------------------------------


def _rewrite(
    src: Path,
    dst: Path,
    rewrites: Mapping[str, Callable[[bytes], bytes]],
    drop: Collection[str] = (),
) -> None:
    """Copy ``src`` to ``dst`` part by part, transforming or dropping named parts.

    Every part not named is streamed through byte-for-byte with its original
    compression method and order — the same guarantee production code will make
    once ``rewrite_package`` exists.
    """
    seen: set[str] = set()
    with zipfile.ZipFile(src) as archive_in, zipfile.ZipFile(dst, "w") as archive_out:
        for item in archive_in.infolist():
            if item.filename in drop:
                seen.add(item.filename)
                continue
            data = archive_in.read(item.filename)
            transform = rewrites.get(item.filename)
            if transform is not None:
                seen.add(item.filename)
                data = transform(data)
            info = zipfile.ZipInfo(item.filename, date_time=item.date_time)
            info.compress_type = item.compress_type
            info.external_attr = item.external_attr
            info.internal_attr = item.internal_attr
            info.create_system = item.create_system
            archive_out.writestr(info, data)

    missing = (set(rewrites) | set(drop)) - seen
    if missing:
        raise LookupError(f"Parts named for rewriting are absent from {src}: {sorted(missing)}")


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

    _rewrite(src, dst, {sheet_part: _text(strip_data_rows), table_part: _text(shrink_table)})


def _build_missing_table(src: Path, dst: Path) -> None:
    """tbl_Transactions removed entirely (REQ-08 AC-02)."""
    sheet_part, table_part = locate_parts(src, TRANSACTIONS_SHEET, TRANSACTIONS_TABLE)
    sheet_rels_part = _rels_part_for(sheet_part)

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

    _rewrite(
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

    _rewrite(src, dst, {table_part: _text(drop_account_column)})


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

    _rewrite(src, dst, {sheet_part: _text(corrupt_date)})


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
