"""Take the copy that makes a modification recoverable (REQ-05).

The workbook is irreplaceable. A backup taken only when convenient is the one
missing on the run that corrupts the file — so this is the first thing any
write path does, and it aborts the whole operation if it cannot.
"""

from __future__ import annotations

import datetime
import shutil
from pathlib import Path

from .errors import BackupFailed

TIMESTAMP_FORMAT = "%Y%m%d-%H%M%S"


def create_backup(workbook: Path, backup_dir: Path, *, now: datetime.datetime | None = None) -> Path:
    """Copy ``workbook`` into ``backup_dir``, named ``<stem>.<YYYYMMDD-HHMMSS>.xlsx``.

    Raises ``BackupFailed`` — before anything about the workbook itself is
    touched — when ``backup_dir`` cannot be created or written to.
    """
    workbook = Path(workbook)
    backup_dir = Path(backup_dir)
    timestamp = (now or datetime.datetime.now()).strftime(TIMESTAMP_FORMAT)

    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise BackupFailed(f"Cannot create backup directory {backup_dir}: {error}") from error

    destination = _unique_destination(backup_dir, workbook.stem, timestamp, workbook.suffix)

    try:
        shutil.copyfile(workbook, destination)
    except OSError as error:
        raise BackupFailed(f"Cannot write backup to {destination}: {error}") from error

    return destination


def _unique_destination(backup_dir: Path, stem: str, timestamp: str, suffix: str) -> Path:
    """Name the backup so two taken within the same second do not collide (DC-04).

    The plain ``<stem>.<timestamp><suffix>`` name is tried first, matching
    DC-01 exactly when only one backup is taken in a given second; a numeric
    suffix is appended only when that name is already taken.
    """
    candidate = backup_dir / f"{stem}.{timestamp}{suffix}"
    if not candidate.exists():
        return candidate
    counter = 2
    while True:
        candidate = backup_dir / f"{stem}.{timestamp}-{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1
