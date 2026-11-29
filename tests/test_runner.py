import asyncio
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

from vfioctl_tui.history import History, redact
from vfioctl_tui.runner import Run

PY = sys.executable


def alive(pid: int) -> bool:
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except FileNotFoundError:
        return False
    return state != "Z"


class RunnerTest(unittest.IsolatedAsyncioTestCase):
    async def test_streams_before_exit_without_flush(self):
        # print() without flush=True: only PYTHONUNBUFFERED makes this live.
        run = Run([PY, "-c", "import time; print('one'); time.sleep(1.0); print('two')"])
        t0 = time.monotonic()
        await run.start()
        seen = []
        async for line in run.lines():
            seen.append((line, time.monotonic() - t0))
        self.assertEqual(await run.wait(), 0)
        self.assertEqual([l for l, _ in seen], ["one", "two"])
        self.assertLess(seen[0][1], 0.8, "first line arrived only at exit")
        self.assertGreaterEqual(seen[1][1], 1.0)

    async def test_rc_stderr_merged_and_no_tty(self):
        code = ("import sys,os; print('out'); print('err', file=sys.stderr); "
                "print('tty' if os.isatty(0) else 'notty'); sys.exit(3)")
        run = Run([PY, "-c", code])
        await run.start()
        lines = [l async for l in run.lines()]
        self.assertEqual(await run.wait(), 3)
        self.assertEqual(sorted(lines), ["err", "notty", "out"])

    async def test_partial_last_line_and_long_line(self):
        run = Run([PY, "-c", "import sys; sys.stdout.write('x'*200000 + '\\nend')"])
        await run.start()
        lines = [l async for l in run.lines()]
        await run.wait()
        self.assertEqual([len(lines[0]), lines[1]], [200000, "end"])

    async def test_stop_kills_the_whole_tree(self):
        code = ("import subprocess,time; "
                "p=subprocess.Popen(['sleep','30']); print(p.pid); time.sleep(30)")
        run = Run([PY, "-c", code])
        await run.start()
        it = run.lines()
        child = int(await it.__anext__())
        self.assertTrue(alive(child))
        self.assertTrue(run.stop())
        rc = await asyncio.wait_for(run.wait(), 5)
        self.assertLess(rc, 0)
        for _ in range(50):
            if not alive(child):
                break
            await asyncio.sleep(0.05)
        self.assertFalse(alive(child), "grandchild survived stop()")

    async def test_missing_binary_raises_oserror(self):
        with self.assertRaises(OSError):
            await Run(["/nonexistent/vfioctl"]).start()


class HistoryTest(unittest.TestCase):
    def test_redact(self):
        self.assertEqual(redact(["v", "--password", "s3cret", "--user", "u"]),
                         ["v", "--password", "***", "--user", "u"])
        self.assertEqual(redact(["v", "--password=s3cret"]), ["v", "--password=***"])
        self.assertEqual(redact(["v", "--password-file", "/run/x"]),
                         ["v", "--password-file", "/run/x"])

    def test_round_trip_and_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = History(Path(tmp) / "state")
            rec = h.begin(["vfioctl", "doctor", "--password", "p"])
            rec.write("line")
            h.finish(rec, 0)
            (entry,) = h.entries()
            self.assertEqual(entry["argv"], ["vfioctl", "doctor", "--password", "***"])
            self.assertEqual(entry["rc"], 0)
            self.assertEqual(Path(entry["log"]).read_text(), "line\n")
            self.assertEqual(os.stat(h.root).st_mode & 0o777, 0o700)
            self.assertEqual(os.stat(entry["log"]).st_mode & 0o777, 0o600)
            self.assertEqual(os.stat(h.index).st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
