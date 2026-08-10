"""The committed fixture and the variants derived from it — DEC-06, CON-08.

These tests guard the test data itself. If the fixture is ever replaced, or a
variant silently stops being broken in the way its name claims, every test that
depends on it becomes vacuous — so the fixture is pinned by digest and each
variant asserts the specific damage it is supposed to carry.
"""

from __future__ import annotations

import hashlib
import zipfile

import pytest

from conftest import DEMO_WORKBOOK, FIXTURES
from fixtures import variants

# 'Ultimate Personal Finance Suite (Demo).xlsx', vendor-shipped, copied verbatim.
DEMO_SHA256 = "908e85534164d7d769b6ae83317e466d368381943f33ca021d0b2b47bda5669d"
DEMO_PART_COUNT = 126


# --- the committed fixture (DC-07) ------------------------------------------


def test_fixture_is_the_vendor_demo_workbook_verbatim():
    digest = hashlib.sha256(DEMO_WORKBOOK.read_bytes()).hexdigest()
    assert digest == DEMO_SHA256


def test_fixture_opens_with_the_expected_part_count():
    with zipfile.ZipFile(DEMO_WORKBOOK) as archive:
        assert len(archive.namelist()) == DEMO_PART_COUNT


def test_fixture_lives_inside_the_fixtures_directory():
    """CON-08 — nothing in the suite reaches outside tests/fixtures or tmp_path."""
    assert DEMO_WORKBOOK.is_relative_to(FIXTURES)


def test_locate_parts_resolves_the_transactions_sheet_and_table():
    sheet_part, table_part = variants.locate_parts(
        DEMO_WORKBOOK, variants.TRANSACTIONS_SHEET, variants.TRANSACTIONS_TABLE
    )

    assert sheet_part == "xl/worksheets/sheet6.xml"
    assert table_part == "xl/tables/table13.xml"


def test_locate_parts_raises_for_an_unknown_sheet():
    with pytest.raises(LookupError):
        variants.locate_parts(DEMO_WORKBOOK, "No Such Sheet", variants.TRANSACTIONS_TABLE)


# --- the four variants (DC-08) ----------------------------------------------


def test_all_four_variants_are_built(variant_workbooks):
    assert set(variant_workbooks) == set(variants.VARIANTS)
    assert all(path.is_file() for path in variant_workbooks.values())


@pytest.mark.parametrize("kind", variants.VARIANTS)
def test_a_variant_changes_only_the_parts_it_claims_to(kind, variant_workbooks):
    """Everything the builder does not target is streamed through byte-for-byte."""
    expected_changed = {
        "empty-table": {"xl/worksheets/sheet6.xml", "xl/tables/table13.xml"},
        "missing-table": {
            "xl/worksheets/sheet6.xml",
            "xl/worksheets/_rels/sheet6.xml.rels",
            "[Content_Types].xml",
            "xl/tables/table13.xml",
        },
        "missing-account-column": {"xl/tables/table13.xml"},
        "non-date-cell": {"xl/worksheets/sheet6.xml"},
    }[kind]

    with zipfile.ZipFile(DEMO_WORKBOOK) as original, zipfile.ZipFile(
        variant_workbooks[kind]
    ) as variant:
        variant_names = set(variant.namelist())
        changed = {
            name
            for name in original.namelist()
            if name not in variant_names or original.read(name) != variant.read(name)
        }

    assert changed == expected_changed


def test_empty_table_variant_has_a_header_and_no_data_rows(variant_workbooks):
    with zipfile.ZipFile(variant_workbooks["empty-table"]) as archive:
        sheet = archive.read("xl/worksheets/sheet6.xml").decode("utf-8")
        table = archive.read("xl/tables/table13.xml").decode("utf-8")

    rows = {int(m.group(1) or m.group(2)) for m in variants._ROW_RE.finditer(sheet)}
    assert variants.HEADER_ROW in rows
    assert max(rows) == variants.HEADER_ROW
    assert 'ref="C15:N15"' in table


def test_missing_table_variant_has_no_transactions_table(variant_workbooks):
    with zipfile.ZipFile(variant_workbooks["missing-table"]) as archive:
        assert "xl/tables/table13.xml" not in archive.namelist()
        sheet = archive.read("xl/worksheets/sheet6.xml").decode("utf-8")
        rels = archive.read("xl/worksheets/_rels/sheet6.xml.rels").decode("utf-8")

    assert "<tableParts" not in sheet
    assert "table13.xml" not in rels


def test_missing_account_column_variant_drops_only_that_column(variant_workbooks):
    with zipfile.ZipFile(variant_workbooks["missing-account-column"]) as archive:
        table = archive.read("xl/tables/table13.xml").decode("utf-8")

    assert 'name="Account"' not in table
    assert 'name="Date"' in table
    assert 'name="Budget Position"' in table
    assert '<tableColumns count="11">' in table
    assert 'ref="C15:M974"' in table


def test_non_date_cell_variant_puts_text_in_the_first_date_cell(variant_workbooks):
    with zipfile.ZipFile(variant_workbooks["non-date-cell"]) as archive:
        sheet = archive.read("xl/worksheets/sheet6.xml").decode("utf-8")

    start = sheet.index('<c r="C16"')
    cell = sheet[start : sheet.index("</c>", start)]
    assert 't="inlineStr"' in cell
    assert "not a date" in cell


def test_an_unknown_variant_name_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        variants.build_variant("no-such-variant", DEMO_WORKBOOK, tmp_path / "out.xlsx")
