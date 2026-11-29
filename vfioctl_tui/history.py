"""Every run's full command, exit code and output, kept on disk.

Layout under $XDG_STATE_HOME/vfioctl-tui (default ~/.local/state):
    index.jsonl          one line per finished run
    runs/<stamp>.log     that run's output

The directory is 0700 and the files 0600, since vfioctl's output names the
machine, its drives and its serials. A password never reaches this file: the
TUI passes it through --password-file, and redact() masks a --password value
anyway in case one arrives some other way.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO

SECRET_FLAGS = ("--password",)
MASK = "***"


def redact(argv: list[str]) -> list[str]:
    out: list[str] = []
    hide_next = False
    for arg in argv:
        if hide_next:
            out.append(MASK)
            hide_next = False
        elif arg in SECRET_FLAGS:
            out.append(arg)
            hide_next = True
        elif any(arg.startswith(f + "=") for f in SECRET_FLAGS):
            out.append(arg.split("=", 1)[0] + "=" + MASK)
        else:
            out.append(arg)
    return out


def default_root() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state")
    return Path(base) / "vfioctl-tui"


@dataclass
class Record:
    argv: list[str]
    started: str
    log_path: Path
    _fh: IO[str] | None = field(default=None, repr=False)

    def write(self, line: str) -> None:
        if self._fh is not None:
            self._fh.write(line + "\n")
            self._fh.flush()


class History:
    def __init__(self, root: Path | None = None):
        self.root = root or default_root()
        self.index = self.root / "index.jsonl"

    def _ensure(self) -> None:
        (self.root / "runs").mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.root, 0o700)

    def begin(self, argv: list[str]) -> Record:
        self._ensure()
        now = datetime.now()
        path = self.root / "runs" / f"{now.strftime('%Y%m%dT%H%M%S%f')}.log"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        return Record(redact(argv), now.isoformat(timespec="seconds"), path,
                      os.fdopen(fd, "w", encoding="utf-8"))

    def finish(self, record: Record, rc: int | None) -> None:
        if record._fh is not None:
            record._fh.close()
            record._fh = None
        entry = {
            "argv": record.argv,
            "started": record.started,
            "ended": datetime.now().isoformat(timespec="seconds"),
            "rc": rc,
            "log": str(record.log_path),
        }
        fd = os.open(self.index, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")

    def entries(self) -> list[dict]:
        """Newest first. A malformed line is skipped, not fatal."""
        if not self.index.exists():
            return []
        out = []
        for line in self.index.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return out[::-1]
