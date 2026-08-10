"""The byte-preservation guarantee and REQ-04's integrity checks — DEC-01, VM-04, VM-09.

Written against the committed fixture directly rather than a derived variant
(DEC-06's own consequence): the variant builder and this production code share
``rewrite_package``, so a bug there could otherwise mask itself in every test
that only ever sees a variant.
"""

from __future__ import annotations

import warnings
import zipfile

import openpyxl
import pytest

from pfti.workbook.writer.id_column import provision_id_column
from pfti.workbook.writer.package import locate_parts, rewrite_package

CALCULATED_COLUMNS = (
    "Effective Date",
    "Budget Category",
    "Account Type",
    "Account Category",
    "Account Horizon",
    "Is Available Cash",
)
ARRAY_FORMULA_COLUMNS = ("Account Horizon", "Is Available Cash")


def _open(path, **kwargs):
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
        return openpyxl.load_workbook(path, **kwargs)


# --- locate_parts (DC-01) ---------------------------------------------------


def test_locate_parts_resolves_the_transactions_sheet_and_table(demo_workbook_source):
    sheet_part, table_part = locate_parts(demo_workbook_source, "Transactions", "tbl_Transactions")

    assert sheet_part == "xl/worksheets/sheet6.xml"
    assert table_part == "xl/tables/table13.xml"


def test_locate_parts_hard_codes_no_part_filename():
    import ast

    from pfti.workbook.writer import package as package_module

    with open(package_module.__file__, encoding="utf-8") as handle:
        source = handle.read()

    assert "sheet6.xml" not in source
    assert "table13.xml" not in source
    # Sanity: locate_parts is at least defined via AST, not accidentally absent.
    tree = ast.parse(source)
    assert any(
        isinstance(node, ast.FunctionDef) and node.name == "locate_parts" for node in ast.walk(tree)
    )


def test_locate_parts_raises_for_an_unknown_table(demo_workbook_source):
    with pytest.raises(LookupError):
        locate_parts(demo_workbook_source, "Transactions", "tbl_NoSuchTable")


# --- rewrite_package preserves everything untouched (DC-02) ----------------


def test_rewrite_package_preserves_untouched_parts_byte_for_byte(demo_workbook_source, tmp_path):
    dst = tmp_path / "out.xlsx"

    rewrite_package(demo_workbook_source, dst, {"xl/workbook.xml": lambda data: data})

    with zipfile.ZipFile(demo_workbook_source) as original, zipfile.ZipFile(dst) as rewritten:
        assert original.namelist() == rewritten.namelist()
        for info in original.infolist():
            assert original.read(info.filename) == rewritten.read(info.filename)


def test_rewrite_package_preserves_part_order_and_compression(demo_workbook_source, tmp_path):
    dst = tmp_path / "out.xlsx"

    rewrite_package(demo_workbook_source, dst, {"xl/workbook.xml": lambda data: data})

    with zipfile.ZipFile(demo_workbook_source) as original, zipfile.ZipFile(dst) as rewritten:
        assert [i.filename for i in original.infolist()] == [i.filename for i in rewritten.infolist()]
        assert [i.compress_type for i in original.infolist()] == [
            i.compress_type for i in rewritten.infolist()
        ]


def test_rewrite_package_raises_when_a_named_part_is_absent(demo_workbook_source, tmp_path):
    with pytest.raises(LookupError):
        rewrite_package(
            demo_workbook_source, tmp_path / "out.xlsx", {"xl/no-such-part.xml": lambda data: data}
        )


# --- exactly two parts change (DC-03) ---------------------------------------


def test_provisioning_the_fixture_changes_exactly_two_of_its_126_parts(demo_workbook, tmp_path):
    with zipfile.ZipFile(demo_workbook) as before:
        original_bytes = {name: before.read(name) for name in before.namelist()}
        assert len(original_bytes) == 126

    provision_id_column(demo_workbook, tmp_path / "backups")

    with zipfile.ZipFile(demo_workbook) as after:
        changed = {
            name
            for name, data in original_bytes.items()
            if after.read(name) != data
        }

    assert changed == {"xl/worksheets/sheet6.xml", "xl/tables/table13.xml"}


# --- specific parts are untouched (DC-04) -----------------------------------


def test_shared_and_chart_and_control_parts_are_byte_identical_after_provisioning(
    demo_workbook, tmp_path
):
    always_untouched = ("xl/sharedStrings.xml", "xl/metadata.xml", "xl/calcChain.xml")

    with zipfile.ZipFile(demo_workbook) as before:
        names = before.namelist()
        chart_and_control_parts = [
            n for n in names if n.startswith("xl/charts/") or n.startswith("xl/ctrlProps/")
        ]
        assert chart_and_control_parts, "fixture is expected to carry chart and ctrlProps parts"
        watched = list(always_untouched) + chart_and_control_parts
        before_bytes = {name: before.read(name) for name in watched}

    provision_id_column(demo_workbook, tmp_path / "backups")

    with zipfile.ZipFile(demo_workbook) as after:
        for name in watched:
            assert after.read(name) == before_bytes[name], f"{name} changed"


# --- functional integrity survives (DC-07 / REQ-04 AC-02) -------------------


def test_all_fifteen_sheets_survive_with_original_visibility(demo_workbook, tmp_path):
    before = _open(demo_workbook)
    sheet_visibility_before = {ws.title: ws.sheet_state for ws in before.worksheets}
    before.close()

    provision_id_column(demo_workbook, tmp_path / "backups")

    after = _open(demo_workbook)
    sheet_visibility_after = {ws.title: ws.sheet_state for ws in after.worksheets}
    after.close()

    assert len(sheet_visibility_after) == 15
    assert sheet_visibility_after == sheet_visibility_before


def test_calculated_columns_still_hold_formulas_not_literals(demo_workbook, tmp_path):
    provision_id_column(demo_workbook, tmp_path / "backups")

    workbook = _open(demo_workbook, data_only=False)
    ws = workbook["Transactions"]
    table = ws.tables["tbl_Transactions"]
    offsets = {c.name: i for i, c in enumerate(table.tableColumns)}

    for name in CALCULATED_COLUMNS:
        column_index = 3 + offsets[name]  # table starts at column C (index 3)
        value = ws.cell(row=16, column=column_index).value
        is_formula = isinstance(value, str) and value.startswith("=") or hasattr(value, "text")
        assert is_formula, f"{name} at row 16 is not a formula: {value!r}"
    workbook.close()


def test_the_two_array_formula_columns_are_still_array_formulas(demo_workbook, tmp_path):
    from openpyxl.worksheet.formula import ArrayFormula

    provision_id_column(demo_workbook, tmp_path / "backups")

    workbook = _open(demo_workbook, data_only=False)
    ws = workbook["Transactions"]
    table = ws.tables["tbl_Transactions"]
    offsets = {c.name: i for i, c in enumerate(table.tableColumns)}

    for name in ARRAY_FORMULA_COLUMNS:
        column_index = 3 + offsets[name]
        value = ws.cell(row=16, column=column_index).value
        assert isinstance(value, ArrayFormula), f"{name} at row 16 is no longer an array formula"
    workbook.close()


def test_every_named_range_still_resolves(demo_workbook, tmp_path):
    """'Resolves' means: the same name maps to the same formula text as before.

    openpyxl's own ``DefinedName.destinations`` cannot parse a structured
    table reference like ``tbl_Assets[Category]`` — several of this
    workbook's own names use that form, and it raises the same way on the
    *original*, unmodified fixture. Comparing ``attr_text`` sidesteps that
    pre-existing limitation while still asserting nothing about any name's
    target changed.
    """
    before = _open(demo_workbook)
    formulas_before = {
        name: defined_name.attr_text for name, defined_name in before.defined_names.items()
    }
    before.close()

    provision_id_column(demo_workbook, tmp_path / "backups")

    after = _open(demo_workbook)
    formulas_after = {
        name: defined_name.attr_text for name, defined_name in after.defined_names.items()
    }
    assert formulas_after == formulas_before
    assert len(formulas_after) == 128
    after.close()
