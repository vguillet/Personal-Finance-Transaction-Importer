"""Configuration resolution — REQ-09, DEC-07, VM-08 PC-05."""

from __future__ import annotations

import pytest

from pfti.config import BACKUP_DIR_NAME, candidate_paths, load_config
from pfti.errors import ConfigNotFound, WorkbookNotFound


def _toml(workbook, backup_dir=None) -> str:
    body = f'workbook_path = "{workbook}"\n'
    if backup_dir is not None:
        body += f'backup_dir = "{backup_dir}"\n'
    return body


@pytest.fixture
def workbook(tmp_path):
    path = tmp_path / "books" / "finance.xlsx"
    path.parent.mkdir()
    path.write_bytes(b"not really a workbook, but it exists")
    return path


# --- discovery order (DC-02) ------------------------------------------------


def test_candidate_order_is_env_then_project_then_user(isolated_environment):
    assert candidate_paths() == [
        isolated_environment.env,
        isolated_environment.cwd,
        isolated_environment.user,
    ]


def test_env_config_wins_over_project_and_user(write_config, workbook, tmp_path):
    chosen = write_config(_toml(workbook), at="env")
    write_config(_toml(tmp_path / "wrong-cwd.xlsx"), at="cwd")
    write_config(_toml(tmp_path / "wrong-user.xlsx"), at="user")

    assert load_config().source == chosen


def test_project_config_wins_over_user(write_config, workbook, tmp_path):
    chosen = write_config(_toml(workbook), at="cwd")
    write_config(_toml(tmp_path / "wrong-user.xlsx"), at="user")

    assert load_config().source == chosen


def test_user_config_is_used_when_it_is_the_only_one(write_config, workbook):
    chosen = write_config(_toml(workbook), at="user")

    assert load_config().source == chosen


def test_an_env_var_naming_a_missing_file_falls_through(write_config, workbook):
    chosen = write_config(_toml(workbook), at="cwd")

    assert load_config().source == chosen


# --- resolution (DC-03) -----------------------------------------------------


def test_configured_path_naming_an_existing_file_is_used(write_config, workbook):
    write_config(_toml(workbook))

    assert load_config().workbook_path == workbook


def test_relative_workbook_path_resolves_against_the_config_file(write_config, tmp_path):
    workbook = tmp_path / "env" / "beside.xlsx"
    workbook.write_bytes(b"x")
    write_config(_toml("beside.xlsx"), at="env")

    assert load_config().workbook_path == workbook


def test_tilde_in_workbook_path_expands(write_config, isolated_environment):
    workbook = isolated_environment.home / "finance.xlsx"
    workbook.write_bytes(b"x")
    write_config(_toml("~/finance.xlsx"))

    assert load_config().workbook_path == workbook


def test_explicit_path_bypasses_discovery(write_config, workbook, tmp_path):
    write_config(_toml(tmp_path / "wrong.xlsx"), at="env")
    explicit = tmp_path / "explicit.toml"
    explicit.write_text(_toml(workbook), encoding="utf-8")

    config = load_config(explicit)

    assert config.source == explicit
    assert config.workbook_path == workbook


# --- backup directory (DC-06) -----------------------------------------------


def test_backup_dir_defaults_beside_the_workbook(write_config, workbook):
    write_config(_toml(workbook))

    assert load_config().backup_dir == workbook.parent / BACKUP_DIR_NAME


def test_configured_backup_dir_is_used(write_config, workbook, tmp_path):
    elsewhere = tmp_path / "backups"
    write_config(_toml(workbook, backup_dir=elsewhere))

    assert load_config().backup_dir == elsewhere


# --- failure paths (DC-04, DC-05 / REQ-09 AC-02, AC-03) ---------------------


def test_missing_workbook_reports_the_path_it_tried(write_config, tmp_path):
    absent = tmp_path / "books" / "gone.xlsx"
    write_config(_toml(absent))

    with pytest.raises(WorkbookNotFound) as raised:
        load_config()

    assert str(absent) in str(raised.value)


def test_no_configuration_anywhere_names_every_path_searched(isolated_environment):
    with pytest.raises(ConfigNotFound) as raised:
        load_config()

    message = str(raised.value)
    for candidate in (
        isolated_environment.env,
        isolated_environment.cwd,
        isolated_environment.user,
    ):
        assert str(candidate) in message


def test_no_configuration_does_not_guess_a_workbook(isolated_environment, workbook):
    """REQ-09 AC-03 — an existing workbook nearby is still not a configured one."""
    with pytest.raises(ConfigNotFound):
        load_config()


def test_configuration_without_workbook_path_is_not_a_configuration(write_config):
    write_config('backup_dir = "somewhere"\n')

    with pytest.raises(ConfigNotFound):
        load_config()
