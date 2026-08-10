"""Workbook backup — REQ-05, VM-05."""

from __future__ import annotations

import datetime
import os
import stat

import pytest

from pfti.backup import create_backup
from pfti.errors import BackupFailed

NOW = datetime.datetime(2026, 8, 10, 14, 30, 5)


# --- naming and content (DC-01, DC-02 / AC-01) ------------------------------


def test_backup_is_named_stem_timestamp_suffix(demo_workbook, tmp_path):
    backup_dir = tmp_path / "backups"

    destination = create_backup(demo_workbook, backup_dir, now=NOW)

    assert destination == backup_dir / "demo.20260810-143005.xlsx"


def test_backup_content_is_byte_for_byte_identical(demo_workbook, tmp_path):
    before = demo_workbook.read_bytes()

    destination = create_backup(demo_workbook, tmp_path / "backups", now=NOW)

    assert destination.read_bytes() == before


def test_create_backup_returns_the_destination_path(demo_workbook, tmp_path):
    destination = create_backup(demo_workbook, tmp_path / "backups", now=NOW)

    assert destination.is_file()


def test_backup_directory_is_created_if_absent(demo_workbook, tmp_path):
    backup_dir = tmp_path / "does" / "not" / "exist" / "yet"

    create_backup(demo_workbook, backup_dir, now=NOW)

    assert backup_dir.is_dir()


# --- no backup without a write (DC-nothing-implicit / AC-02) ---------------
# create_backup itself has no opinion on when it is called — AC-02 ("no
# backup when nothing was written") is a property of the *callers* (the
# id-column provisioner in TASK-07), not of create_backup, which only ever
# does what it is told. Nothing to assert here beyond that this module makes
# no write of its own outside an explicit call.


# --- failure before the workbook is touched (DC-03 / AC-03) ----------------


def test_unwritable_backup_directory_raises_backup_failed(demo_workbook, tmp_path):
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    backup_dir.chmod(stat.S_IREAD | stat.S_IEXEC)

    try:
        with pytest.raises(BackupFailed) as raised:
            create_backup(demo_workbook, backup_dir, now=NOW)
        assert str(backup_dir) in str(raised.value)
    finally:
        backup_dir.chmod(stat.S_IRWXU)


def test_failed_backup_leaves_the_workbook_untouched(demo_workbook, tmp_path):
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    backup_dir.chmod(stat.S_IREAD | stat.S_IEXEC)
    before = demo_workbook.read_bytes()

    try:
        with pytest.raises(BackupFailed):
            create_backup(demo_workbook, backup_dir, now=NOW)
    finally:
        backup_dir.chmod(stat.S_IRWXU)

    assert demo_workbook.read_bytes() == before


def test_backup_dir_that_is_actually_a_file_raises_backup_failed(demo_workbook, tmp_path):
    not_a_directory = tmp_path / "backups"
    not_a_directory.write_text("occupied")

    with pytest.raises(BackupFailed):
        create_backup(demo_workbook, not_a_directory, now=NOW)


# --- same-second collisions (DC-04) -----------------------------------------


def test_two_backups_in_the_same_second_do_not_overwrite_one_another(demo_workbook, tmp_path):
    backup_dir = tmp_path / "backups"

    first = create_backup(demo_workbook, backup_dir, now=NOW)
    second = create_backup(demo_workbook, backup_dir, now=NOW)

    assert first != second
    assert first.is_file()
    assert second.is_file()


def test_a_third_same_second_backup_also_gets_a_distinct_name(demo_workbook, tmp_path):
    backup_dir = tmp_path / "backups"

    names = {create_backup(demo_workbook, backup_dir, now=NOW) for _ in range(3)}

    assert len(names) == 3
