"""Configuration resolution (DEC-07).

The workbook usually lives outside this repository, often in a synced folder,
so its location comes from configuration and is never guessed. Discovery order
is ``$PFTI_CONFIG``, then ``./pfti.toml``, then ``~/.config/pfti/config.toml``,
taking the first that exists.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

from .errors import ConfigNotFound, PftiError, WorkbookNotFound

ENV_VAR = "PFTI_CONFIG"
PROJECT_CONFIG_NAME = "pfti.toml"
USER_CONFIG_RELPATH = Path(".config") / "pfti" / "config.toml"

BACKUP_DIR_NAME = ".pfti-backups"


@dataclass(frozen=True)
class Config:
    """Where the workbook is, and where its backups go."""

    workbook_path: Path
    backup_dir: Path
    source: Path
    """The configuration file this Config was read from."""


def candidate_paths() -> list[Path]:
    """The configuration paths that would be searched, in order.

    Exposed so ``ConfigNotFound`` can name them and the CLI can explain itself
    without duplicating the discovery order.
    """
    candidates: list[Path] = []
    from_env = os.environ.get(ENV_VAR)
    if from_env:
        candidates.append(Path(from_env).expanduser())
    candidates.append(Path.cwd() / PROJECT_CONFIG_NAME)
    candidates.append(Path.home() / USER_CONFIG_RELPATH)
    return candidates


def find_config_file() -> Path:
    """Return the first configuration path that exists.

    Raises ``ConfigNotFound`` naming every path searched when none does.
    """
    candidates = candidate_paths()
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise ConfigNotFound(candidates)


def load_config(explicit: Path | None = None) -> Config:
    """Resolve the workbook location from configuration.

    ``explicit`` short-circuits discovery — it is what a ``--config`` flag
    passes in. Everything else follows DEC-07's discovery order.
    """
    if explicit is not None:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise ConfigNotFound([path])
    else:
        path = find_config_file()

    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise PftiError(f"Configuration file is not valid TOML: {path} ({exc})") from exc

    raw_workbook = data.get("workbook_path")
    if not raw_workbook:
        raise ConfigNotFound([path])

    workbook_path = _resolve(raw_workbook, relative_to=path.parent)
    if not workbook_path.is_file():
        raise WorkbookNotFound(workbook_path)

    raw_backup = data.get("backup_dir")
    if raw_backup:
        backup_dir = _resolve(raw_backup, relative_to=path.parent)
    else:
        backup_dir = workbook_path.parent / BACKUP_DIR_NAME

    return Config(workbook_path=workbook_path, backup_dir=backup_dir, source=path)


def _resolve(value: str, *, relative_to: Path) -> Path:
    """Expand ``~`` and resolve a relative path against the config file's directory.

    Resolving against the configuration file rather than the process working
    directory means a checked-in ``pfti.toml`` means the same thing wherever
    the command is invoked from.
    """
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = relative_to / path
    return Path(os.path.normpath(path))
