"""F3: Cihazı misafire ver / geri al."""

import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.widgets import Input, ListView, Static

from vfioctl_tui import form, spec
from vfioctl_tui.app import ENV_VFIOCTL, TASKS, VfioctlTUI
from vfioctl_tui.history import History
from vfioctl_tui.screens import (
    DEVICE_ACTIONS, ActionsScreen, ConfirmScreen, FormScreen, NoticeScreen,
)

FAKE = [sys.executable, str(Path(__file__).with_name("fake_vfioctl.py"))]


class Table(unittest.TestCase):
    def test_every_action_names_real_fields(self):
        for label, path, prefill, *rest in DEVICE_ACTIONS:
            keys = {f.key for f in form.fields(spec.command(*path))}
            for key in prefill:
                self.assertIn(key, keys, label)
            if rest:
                self.assertIn(rest[0], keys, label)


class DevicesTask(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.dict(os.environ, {ENV_VFIOCTL: shlex.join(FAKE)}),
                  mock.patch("vfioctl_tui.domains.list_domains",
                             return_value=["win-a", "win-b"])):
            p.start()
            self.addCleanup(p.stop)

    def app(self):
        return VfioctlTUI(history=History(Path(self.tmp.name) / "state"),
                          load_help=False)

    async def settle(self, app, pilot):
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

    async def open_action(self, app, pilot, label):
        index = [t[0] for t in TASKS].index("devices")
        app.query_one("#task-list", ListView).index = index
        await pilot.press("enter")
        await pilot.pause()
        self.assertIsInstance(app.screen, ActionsScreen)
        await pilot.press("down", "enter")                 # win-b
        labels = [a[0] for a in DEVICE_ACTIONS]
        await pilot.press(*["down"] * labels.index(label))
        await pilot.press("enter")
        await pilot.pause()
        self.assertIsInstance(app.screen, FormScreen)

    def argvs(self, app):
        return [e["argv"][len(FAKE):] for e in reversed(app.history.entries())]

    async def test_usb_attach_needs_its_address(self):
        app = self.app()
        async with app.run_test(size=(120, 50)) as pilot:
            await self.open_action(app, pilot, "USB — koşan misafire ödünç ver")
            field = app.screen.query_one("#f-guest-usb---attach", Input)
            self.assertIs(app.screen.focused, field)
            app.screen.action_run()                        # empty: no run
            await self.settle(app, pilot)
            self.assertIsInstance(app.screen, FormScreen)
            self.assertEqual(app.history.entries(), [])
            field.value = "8087:0032"
            await pilot.pause()
            app.screen.action_run()
            await self.settle(app, pilot)
            self.assertEqual(self.argvs(app),
                             [["guest", "--name", "win-b", "usb", "--attach", "8087:0032"]])

    async def test_inventory_does_not_carry_the_domain(self):
        app = self.app()
        async with app.run_test(size=(120, 50)) as pilot:
            await self.open_action(app, pilot, "Cihazlar ve host'a bedelleri (inventory)")
            app.screen.action_run()
            await self.settle(app, pilot)
            self.assertEqual(self.argvs(app), [["inventory"]])

    async def test_card_off(self):
        app = self.app()
        async with app.run_test(size=(120, 50)) as pilot:
            await self.open_action(app, pilot, "Kart — geri al (passthrough --off)")
            app.screen.action_run()
            await self.settle(app, pilot)
            self.assertEqual(self.argvs(app),
                             [["guest", "--name", "win-b", "passthrough", "--off"]])

    async def test_card_start_from_session_terminal_is_not_offered(self):
        # User decision (2026-11-29): no EVET from a terminal in the session.
        app = self.app()
        with mock.patch("vfioctl_tui.gates.in_session_terminal", return_value=True):
            async with app.run_test(size=(120, 50)) as pilot:
                await self.open_action(app, pilot,
                                       "Kartla başlat — düz VT'den (setup --start)")
                app.screen.action_run()
                await self.settle(app, pilot)
                self.assertIsInstance(app.screen, NoticeScreen)
                body = "".join(str(w.render()) for w in app.screen.query(Static))
                self.assertIn("düz VT sorusu sorulamıyor", body)
                self.assertIn("Ctrl+Alt+F3", body)
                self.assertEqual(self.argvs(app),
                                 [["guest", "--name", "win-b", "setup", "--start"]])

    async def test_card_start_goes_through_plain_vt_gate(self):
        app = self.app()
        with mock.patch("vfioctl_tui.gates.in_session_terminal", return_value=False):
            await self._card_start_on_vt(app)

    async def _card_start_on_vt(self, app):
        async with app.run_test(size=(120, 50)) as pilot:
            await self.open_action(app, pilot, "Kartla başlat — düz VT'den (setup --start)")
            app.screen.action_run()
            await self.settle(app, pilot)
            self.assertIsInstance(app.screen, ConfirmScreen)
            body = "".join(str(w.render()) for w in app.screen.query(Static))
            self.assertIn("düz VT sorusu sorulamıyor", body)   # vfioctl's words
            self.assertIn("TUI", body)                         # own_tty line
            app.screen.query_one("#confirm-input", Input).value = "EVET"
            app.screen.action_yes()
            await self.settle(app, pilot)
            self.assertEqual(self.argvs(app), [
                ["guest", "--name", "win-b", "setup", "--start"],
                ["guest", "--name", "win-b", "setup", "--start", "--yes"],
            ])


if __name__ == "__main__":
    unittest.main()
