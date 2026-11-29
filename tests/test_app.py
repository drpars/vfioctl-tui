"""Headless run of the app against tests/fake_vfioctl.py."""

import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.widgets import RichLog, Static, TabbedContent

from vfioctl_tui.app import ENV_VFIOCTL, VfioctlTUI
from vfioctl_tui.history import History

FAKE = [sys.executable, str(Path(__file__).with_name("fake_vfioctl.py"))]


def log_text(app) -> str:
    return "\n".join(strip.text for strip in app.query_one("#output", RichLog).lines)


class AppTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {ENV_VFIOCTL: shlex.join(FAKE)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def app(self):
        return VfioctlTUI(history=History(Path(self.tmp.name) / "state"))

    async def test_preview_then_run_streams_and_records(self):
        app = self.app()
        async with app.run_test(size=(120, 40)) as pilot:
            app.query_one(TabbedContent).active = "tab-commands"
            app.query_one("#command-list").focus()
            await pilot.pause()
            preview = str(app.query_one("#preview", Static).render())
            self.assertIn(shlex.join(FAKE + ["doctor"]), preview)

            await pilot.press("r")
            await app.workers.wait_for_complete()
            await pilot.pause()

            text = log_text(app)
            self.assertIn("fake vfioctl: doctor", text)
            self.assertIn("ikinci satır", text)
            self.assertIn("rc=0", str(app.query_one("#status", Static).render()))
            (entry,) = app.history.entries()
            self.assertEqual(entry["argv"][-1], "doctor")
            self.assertEqual(entry["rc"], 0)

    async def test_writing_command_does_not_run_in_f0(self):
        app = self.app()
        async with app.run_test(size=(120, 40)) as pilot:
            app.query_one(TabbedContent).active = "tab-commands"
            app.query_one("#command-list").focus()
            await pilot.pause()
            names = [i.command.name for i in app.query("CommandItem")]
            await pilot.press(*["down"] * names.index("install"))
            self.assertEqual(app.selected.name, "install")
            await pilot.press("r")
            await app.workers.wait_for_complete()
            self.assertEqual(app.history.entries(), [])
            self.assertEqual(log_text(app), "")


if __name__ == "__main__":
    unittest.main()
