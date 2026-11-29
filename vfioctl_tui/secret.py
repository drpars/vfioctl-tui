"""The masked password's way to vfioctl: a 0600 file, never argv.

--password would put the password in the process table for anyone running
ps; --password-file reads it from disk instead. The file lives under
$XDG_RUNTIME_DIR (tmpfs, owned by the user, gone at logout) and is removed
as soon as the run finishes, whatever the outcome.

Not the guest's work directory: `build --force` wipes that, and vfioctl
reads the password before --force runs, but a file the TUI owns belongs in a
directory the TUI owns.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or tempfile.gettempdir()
    path = Path(base) / "vfioctl-tui"
    path.mkdir(mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def write_password(password: str) -> Path:
    fd, name = tempfile.mkstemp(prefix="password-", dir=runtime_dir())  # 0600
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(password)
    return Path(name)


def remove(path: Path | None) -> None:
    if path is not None:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
