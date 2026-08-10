"""The error hierarchy every pfti component raises from.

One base class so a caller — the CLI above all — can catch everything pfti
raises deliberately and distinguish it from a genuine bug.
"""

from __future__ import annotations

from pathlib import Path


class PftiError(Exception):
    """Base of every error pfti raises deliberately."""


class ConfigNotFound(PftiError):
    """No configuration file was found at any of the paths searched.

    REQ-09 AC-03: the importer stops and says where it looked, rather than
    guessing a workbook path.
    """

    def __init__(self, searched: list[Path]) -> None:
        self.searched = list(searched)
        joined = ", ".join(str(p) for p in self.searched)
        super().__init__(
            "No pfti configuration found. Searched: "
            f"{joined}. Create one of these declaring workbook_path."
        )


class WorkbookNotFound(PftiError):
    """The configured workbook path does not name an existing file.

    REQ-09 AC-02: the message carries the path that was tried.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        super().__init__(f"Configured workbook path does not exist: {self.path}")


class StructureError(PftiError):
    """The workbook does not have the shape the importer requires."""


class BackupFailed(PftiError):
    """The pre-modification backup could not be taken, so nothing was written."""


class WorkbookNotWritable(PftiError):
    """The workbook cannot be written, and was left unchanged."""
