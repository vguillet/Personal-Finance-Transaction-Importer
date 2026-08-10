"""Shared fixtures.

CON-08: no test may go near the user's real workbook or real configuration.
Every path a test sees is either under ``tests/fixtures`` or under ``tmp_path``,
and ``isolated_environment`` is autouse so that holds even for a test that
forgets to ask for it.
"""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
DEMO_WORKBOOK = FIXTURES / "workbooks" / "demo.xlsx"

sys.path.insert(0, str(FIXTURES.parent))

from fixtures import variants  # noqa: E402


@dataclass(frozen=True)
class ConfigLocations:
    """Where each of the three discovery candidates lives, for this test."""

    env: Path
    cwd: Path
    home: Path

    @property
    def user(self) -> Path:
        return self.home / ".config" / "pfti" / "config.toml"


@pytest.fixture(autouse=True)
def isolated_environment(tmp_path, monkeypatch):
    """Point configuration discovery at an empty directory.

    The three discovery locations are given three *distinct* directories under
    ``tmp_path`` — ``env/``, ``cwd/`` and ``home/`` — so a test can tell which
    one ``load_config`` actually picked.
    """
    env_dir = tmp_path / "env"
    cwd = tmp_path / "cwd"
    home = tmp_path / "home"
    for directory in (env_dir, cwd, home):
        directory.mkdir()

    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("PFTI_CONFIG", str(env_dir / "pfti.toml"))
    monkeypatch.chdir(cwd)
    return ConfigLocations(env=env_dir / "pfti.toml", cwd=cwd / "pfti.toml", home=home)


@pytest.fixture(scope="session")
def demo_workbook_source() -> Path:
    """The committed fixture itself. Read-only — never write through this path."""
    assert DEMO_WORKBOOK.is_file(), f"Missing committed fixture: {DEMO_WORKBOOK}"
    return DEMO_WORKBOOK


@pytest.fixture
def demo_workbook(tmp_path, demo_workbook_source) -> Path:
    """A fresh writable copy of the demo workbook, one per test."""
    destination = tmp_path / "demo.xlsx"
    shutil.copyfile(demo_workbook_source, destination)
    return destination


@pytest.fixture(scope="session")
def variant_workbooks(tmp_path_factory) -> dict[str, Path]:
    """All four broken variants, built once per session.

    Session-scoped because each build rewrites a 1.1 MB package; tests that
    need to mutate one should copy it into their own ``tmp_path`` first.
    """
    directory = tmp_path_factory.mktemp("variants")
    built: dict[str, Path] = {}
    for kind in variants.VARIANTS:
        built[kind] = variants.build_variant(kind, DEMO_WORKBOOK, directory / f"{kind}.xlsx")
    return built


@pytest.fixture
def write_config(isolated_environment):
    """Write a configuration file at one of the three discovery locations."""
    locations = isolated_environment

    def _write(body: str, at: str = "env") -> Path:
        path = {"env": locations.env, "cwd": locations.cwd, "user": locations.user}[at]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return path

    return _write
