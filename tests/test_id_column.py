"""Importer ID column provisioning — REQ-02, DEC-05, VM-02."""

from __future__ import annotations

import shutil
import stat
import warnings

import openpyxl
import pytest

from pfti.cli import EXIT_OK, EXIT_WRITE_FAILED, main
from pfti.errors import WorkbookNotWritable
from pfti.workbook.writer.id_column import COLUMN_NAME, has_id_column, provision_id_column

from conftest import DEMO_WORKBOOK


def _open(path):
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
        return openpyxl.load_workbook(path)


# --- has_id_column is read-only ---------------------------------------------


def test_has_id_column_is_false_on_the_unmodified_fixture(demo_workbook):
    assert has_id_column(demo_workbook) is False


def test_checking_for_the_column_does_not_modify_the_file(demo_workbook, tmp_path):
    before = demo_workbook.read_bytes()

    has_id_column(demo_workbook)

    assert demo_workbook.read_bytes() == before


# --- provisioning adds the column (DC-05, DC-06 / AC-01) -------------------


def test_provisioning_adds_the_column_to_the_table(demo_workbook, tmp_path):
    provision_id_column(demo_workbook, tmp_path / "backups")

    workbook = _open(demo_workbook)
    table = workbook["Transactions"].tables["tbl_Transactions"]
    assert [c.name for c in table.tableColumns][-1] == COLUMN_NAME
    workbook.close()


def test_the_new_column_id_is_one_more_than_the_previous_max(demo_workbook, tmp_path):
    workbook_before = _open(demo_workbook)
    ids_before = [c.id for c in workbook_before["Transactions"].tables["tbl_Transactions"].tableColumns]
    workbook_before.close()

    provision_id_column(demo_workbook, tmp_path / "backups")

    workbook_after = _open(demo_workbook)
    table = workbook_after["Transactions"].tables["tbl_Transactions"]
    assert table.tableColumns[-1].id == max(ids_before) + 1
    workbook_after.close()


def test_the_table_and_autofilter_ranges_both_widen_by_one_column(demo_workbook, tmp_path):
    provision_id_column(demo_workbook, tmp_path / "backups")

    workbook = _open(demo_workbook)
    table = workbook["Transactions"].tables["tbl_Transactions"]
    assert table.ref == "C15:O974"
    assert table.autoFilter.ref == "C15:O974"
    workbook.close()


def test_header_cell_is_added_reusing_the_neighbours_style(demo_workbook, tmp_path):
    """DEC-05 — the new header cell reuses N15's style *index* (the XML ``s=`` attribute)."""
    before = _open(demo_workbook)
    n15_style_id = before["Transactions"]["N15"]._style
    before.close()

    provision_id_column(demo_workbook, tmp_path / "backups")

    after = _open(demo_workbook)
    ws = after["Transactions"]
    assert ws["O15"].value == COLUMN_NAME
    assert ws["O15"]._style == n15_style_id
    after.close()


def test_no_pre_existing_data_row_gains_a_value_in_the_new_column(demo_workbook, tmp_path):
    provision_id_column(demo_workbook, tmp_path / "backups")

    workbook = _open(demo_workbook)
    ws = workbook["Transactions"]
    values = [ws.cell(row=row, column=15).value for row in range(16, 975)]
    assert all(value is None for value in values)
    workbook.close()


def test_provisioning_returns_the_backup_path_it_took(demo_workbook, tmp_path):
    backup_dir = tmp_path / "backups"

    result = provision_id_column(demo_workbook, backup_dir)

    assert result.added is True
    assert result.backup_path is not None
    assert result.backup_path.is_file()


# --- already present is a strict no-op (DC-08 / AC-02) ----------------------


def test_provisioning_twice_leaves_the_file_byte_for_byte_identical(demo_workbook, tmp_path):
    backup_dir = tmp_path / "backups"
    provision_id_column(demo_workbook, backup_dir)
    once_provisioned = demo_workbook.read_bytes()

    result = provision_id_column(demo_workbook, backup_dir)

    assert demo_workbook.read_bytes() == once_provisioned
    assert result.added is False
    assert result.backup_path is None


def test_provisioning_an_already_provisioned_workbook_takes_no_backup(demo_workbook, tmp_path):
    backup_dir = tmp_path / "backups"
    provision_id_column(demo_workbook, backup_dir)
    backups_after_first_run = set(backup_dir.iterdir())

    provision_id_column(demo_workbook, backup_dir)

    assert set(backup_dir.iterdir()) == backups_after_first_run


# --- unwritable workbook (DC-09 / AC-03) ------------------------------------


def test_an_unwritable_workbook_raises_workbook_not_writable(demo_workbook, tmp_path):
    demo_workbook.chmod(stat.S_IREAD)
    try:
        with pytest.raises(WorkbookNotWritable):
            provision_id_column(demo_workbook, tmp_path / "backups")
    finally:
        demo_workbook.chmod(stat.S_IWRITE | stat.S_IREAD)


def test_an_unwritable_workbook_is_left_unchanged(demo_workbook, tmp_path):
    before = demo_workbook.read_bytes()
    demo_workbook.chmod(stat.S_IREAD)
    try:
        with pytest.raises(WorkbookNotWritable):
            provision_id_column(demo_workbook, tmp_path / "backups")
    finally:
        demo_workbook.chmod(stat.S_IWRITE | stat.S_IREAD)

    assert demo_workbook.read_bytes() == before


def test_an_unwritable_workbook_takes_no_backup(demo_workbook, tmp_path):
    backup_dir = tmp_path / "backups"
    demo_workbook.chmod(stat.S_IREAD)
    try:
        with pytest.raises(WorkbookNotWritable):
            provision_id_column(demo_workbook, backup_dir)
    finally:
        demo_workbook.chmod(stat.S_IWRITE | stat.S_IREAD)

    assert not backup_dir.exists()


def test_a_writable_workbook_in_an_unwritable_directory_raises_workbook_not_writable(tmp_path):
    """The atomic-replace step needs a same-filesystem temp file next to the
    workbook (os.replace), so a read-only directory blocks the write even
    though the workbook file itself is writable — this must not surface as a
    raw PermissionError from tempfile.mkstemp."""
    directory = tmp_path / "readonly"
    directory.mkdir()
    workbook = directory / "demo.xlsx"
    shutil.copyfile(DEMO_WORKBOOK, workbook)
    backup_dir = tmp_path / "backups"

    directory.chmod(stat.S_IREAD | stat.S_IEXEC)
    try:
        with pytest.raises(WorkbookNotWritable):
            provision_id_column(workbook, backup_dir)
    finally:
        directory.chmod(stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)

    assert not backup_dir.exists()


# --- atomic replace (DC-010) -------------------------------------------------


def test_no_temporary_file_is_left_behind_after_a_successful_run(demo_workbook, tmp_path):
    provision_id_column(demo_workbook, tmp_path / "backups")

    leftover_temp_files = list(demo_workbook.parent.glob(f".{demo_workbook.name}.*"))
    assert leftover_temp_files == []


# --- CLI (DC-011 via test_id_column collection, exercised end-to-end) ------


def test_init_id_column_cli_reports_success(write_config, demo_workbook, capsys):
    write_config(f'workbook_path = "{demo_workbook}"\n')

    assert main(["init-id-column"]) == EXIT_OK
    assert "Importer ID column added" in capsys.readouterr().out


def test_init_id_column_cli_reports_write_failure(write_config, demo_workbook, capsys):
    write_config(f'workbook_path = "{demo_workbook}"\n')
    demo_workbook.chmod(stat.S_IREAD)
    try:
        assert main(["init-id-column"]) == EXIT_WRITE_FAILED
    finally:
        demo_workbook.chmod(stat.S_IWRITE | stat.S_IREAD)
    assert "not writable" in capsys.readouterr().err
