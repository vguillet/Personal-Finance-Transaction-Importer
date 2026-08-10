"""The byte-preservation primitive (DEC-01).

A bare ``openpyxl`` load/save round-trip reconstructs the package from its own
object model: measured against the demo workbook it drops 60 of 126 ZIP
parts — every chart's style and colour parts, six form controls, the
validation extensions enforcing the workbook's own vocabularies — and leaves
only 1 of the 66 survivors byte-identical. None of that has an object-model
representation to round-trip, so no flag avoids it.

The alternative implemented here never asks openpyxl to write anything.
Modification means rewriting the .xlsx ZIP part by part: the handful of parts
actually being changed are transformed, and every other part streams through
byte-for-byte, in its original order, with its original compression method.
"""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable, Collection, Mapping
from pathlib import Path

WORKBOOK_PART = "xl/workbook.xml"
WORKBOOK_RELS_PART = "xl/_rels/workbook.xml.rels"


def locate_parts(src: Path, sheet: str, table: str) -> tuple[str, str]:
    """Resolve which ZIP parts hold ``sheet`` and its ``table``.

    Walks ``xl/workbook.xml`` -> ``xl/_rels/workbook.xml.rels`` -> the sheet's
    own rels -> ``tableParts``, so no part number is hard-coded (DC-01). Part
    numbering is not stable across workbook versions — DEC-01's own
    consequence — so a name lookup at every hop is the only thing that
    survives a re-saved workbook.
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


def rewrite_package(
    src: Path,
    dst: Path,
    rewrites: Mapping[str, Callable[[bytes], bytes]],
    *,
    drop: Collection[str] = (),
) -> None:
    """Write ``dst`` as a copy of ``src`` with only the named parts changed.

    Every part not named in ``rewrites`` (or ``drop``) is byte-identical in
    ``dst``, in the same order, with the same compression method (DC-02).
    ``dst`` is written whole; ``src`` is never opened for writing.

    ``drop`` removes a part entirely rather than transforming it. Production
    code never uses it — provisioning only ever widens a table, never removes
    one — but the test fixture variant builder shares this exact code path
    (DEC-06) to build the 'missing table' broken workbook, and a second,
    independently-written rewriter would defeat the point of sharing it.
    """
    every_key = set(rewrites) | set(drop)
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

    missing = every_key - seen
    if missing:
        raise LookupError(f"Parts named for rewriting are absent from {src}: {sorted(missing)}")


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
