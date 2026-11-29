"""Run vfioctl as a child process and stream what it prints.

stdin is /dev/null, never a terminal: every confirmation vfioctl asks for has
a flag, and without a tty vfioctl refuses and prints the flag rather than
waiting for an answer nobody can give. A pty is deliberately not used -- under
one, vfioctl's "is this a /dev/pts" plain-VT check would always say yes.

stdout and stderr are merged so the panel shows them in the order printed.
vfioctl is Python, and Python block-buffers a pipe; PYTHONUNBUFFERED makes
the stream live instead of arriving in 8 KiB lumps.

The child gets its own session, so stop() signals the whole process group:
stopping only the PID vfioctl started under would leave its children running
and holding the pipe open.
"""

from __future__ import annotations

import asyncio
import os
import signal
from collections.abc import AsyncIterator


class Run:
    def __init__(self, argv: list[str], env: dict[str, str] | None = None):
        self.argv = list(argv)
        self._env_extra = env or {}
        self.proc: asyncio.subprocess.Process | None = None

    async def start(self) -> None:
        env = dict(os.environ)
        env["PYTHONUNBUFFERED"] = "1"
        env.update(self._env_extra)
        self.proc = await asyncio.create_subprocess_exec(
            *self.argv,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
            env=env,
        )

    @property
    def pid(self) -> int | None:
        return self.proc.pid if self.proc else None

    async def lines(self) -> AsyncIterator[str]:
        assert self.proc is not None and self.proc.stdout is not None
        buf = b""
        while chunk := await self.proc.stdout.read(65536):
            buf += chunk
            *done, buf = buf.split(b"\n")
            for raw in done:
                yield raw.decode(errors="replace").rstrip("\r")
        if buf:
            yield buf.decode(errors="replace").rstrip("\r")

    async def wait(self) -> int:
        assert self.proc is not None
        return await self.proc.wait()

    def stop(self, force: bool = False) -> bool:
        """SIGTERM the process group; force=True sends SIGKILL."""
        if self.proc is None or self.proc.returncode is not None:
            return False
        try:
            os.killpg(self.proc.pid, signal.SIGKILL if force else signal.SIGTERM)
        except ProcessLookupError:
            return False
        return True
