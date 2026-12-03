"""F3: Cihazı misafire ver / geri al -- USB and NVMe as one list each (D7)."""

import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.widgets import Input, ListView, Static

from vfioctl_tui import devices, form, spec
from vfioctl_tui.app import ENV_VFIOCTL, TASKS, VfioctlTUI
from vfioctl_tui.history import History
from vfioctl_tui.screens import (
    DEVICE_ACTIONS, ActionsScreen, ConfirmScreen, DeviceListScreen, FormScreen,
    NoticeScreen,
)

FAKE = [sys.executable, str(Path(__file__).with_name("fake_vfioctl.py"))]


def usb_doc(state, in_guest=(), missing=()):
    def d(ident, ids, verdict, ambiguous=False):
        return {"bus": "usb", "ident": ident, "ids": ids, "title": ident,
                "verdict": verdict, "reasons": [], "note": None,
                "in_guest": ids in in_guest, "ambiguous": ambiguous}
    return {"name": "w", "state": state, "missing_from_host": list(missing),
            "devices": [d("1-1", "aaaa:0001", "candidate"),
                        d("1-2", "aaaa:0002", "warn"),
                        d("1-3", "aaaa:0003", "refuse"),
                        d("1-4", "aaaa:0004", "candidate", ambiguous=True),
                        d("1-5", "aaaa:0004", "candidate", ambiguous=True)]}


class Table(unittest.TestCase):
    def test_every_action_names_real_fields(self):
        for label, path, prefill, *_ in DEVICE_ACTIONS:
            keys = {f.key for f in form.fields(spec.command(*path))}
            for key in prefill:
                self.assertIn(key, keys, label)


class UsbRows(unittest.TestCase):
    """The contract's own rule (docs/JSON.md, guest usb)."""

    def actions(self, doc):
        rows, _ = devices.usb_rows(doc)
        return [(r.flag, r.value) for r in rows]

    def test_running_guest(self):
        self.assertEqual(self.actions(usb_doc("running", in_guest={"aaaa:0002"},
                                              missing=["bbbb:0001"])), [
            ("--attach", "aaaa:0001"),
            ("--detach", "aaaa:0002"),          # in the guest
            (None, "aaaa:0003"),                # refuse
            (None, "aaaa:0004"),                # ambiguous
            (None, "aaaa:0004"),
            ("--detach", "bbbb:0001"),          # pulled out while lent
        ])

    def test_in_guest_wins_over_ambiguous(self):
        acts = self.actions(usb_doc("running", in_guest={"aaaa:0004"}))
        self.assertEqual(acts[3:], [("--detach", "aaaa:0004")] * 2)

    def test_not_running_is_read_only(self):
        rows, head = devices.usb_rows(usb_doc("shut off"))
        self.assertFalse(any(r.selectable for r in rows))
        self.assertIn("salt okunur", head)


class NvmeRows(unittest.TestCase):
    INV = {"pci": [
        {"ident": "0000:01:00.0", "driver": "nvidia", "verdict": "candidate"},
        {"ident": "0000:02:00.0", "driver": "nvme", "verdict": "candidate",
         "reasons": ["disk: X"], "claimed_by": ["other"], "lent_to": []},
        {"ident": "0000:03:00.0", "driver": "nvme", "verdict": "warn"},
        {"ident": "0000:05:00.0", "driver": "nvme", "verdict": "refuse",
         "reasons": ["host'un sistem diski"]},
    ]}

    def status(self, state, nvme=()):
        return {"name": "w", "state": state, "nvme": list(nvme)}

    def test_shut_off(self):
        rows, _ = devices.nvme_rows(self.INV, self.status("shut off", [
            {"address": "0000:03:00.0", "driver": "vfio-pci", "system": False},
            {"address": "0000:04:00.0", "driver": "vfio-pci", "system": True}]))
        self.assertEqual([(r.flag, r.value) for r in rows], [
            ("--detach", "0000:03:00.0"),
            (None, "0000:04:00.0"),             # the domain boots from it
            ("--attach", "0000:02:00.0"),       # 03 is held: listed once
            (None, "0000:05:00.0"),             # refuse
        ])
        self.assertIn("other", rows[2].why)     # in another domain's definition

    def test_running_is_read_only(self):
        rows, head = devices.nvme_rows(self.INV, self.status("running"))
        self.assertFalse(any(r.selectable for r in rows))
        self.assertIn("salt okunur", head)

    def test_wizard_choices(self):
        picks, refused = devices.nvme_choices(self.INV)
        self.assertEqual([a for _, a in picks], ["0000:02:00.0", "0000:03:00.0"])
        self.assertEqual(len(refused), 1)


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
        return VfioctlTUI(history=History(Path(self.tmp.name) / "state"))

    async def settle(self, app, pilot):
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

    async def open_action(self, app, pilot, label, domain_downs=1,
                          screen=FormScreen):
        await self.settle(app, pilot)                      # the dashboard read
        index = [t[0] for t in TASKS].index("devices")
        app.query_one("#task-list", ListView).index = index
        await pilot.press("enter")
        await pilot.pause()
        self.assertIsInstance(app.screen, ActionsScreen)
        await pilot.press(*["down"] * domain_downs, "enter")   # 1: win-b
        labels = [a[0] for a in DEVICE_ACTIONS]
        await pilot.press(*["down"] * labels.index(label))
        await pilot.press("enter")
        await self.settle(app, pilot)
        self.assertIsInstance(app.screen, screen)

    def argvs(self, app):
        return [e["argv"][len(FAKE):] for e in reversed(app.history.entries())]

    def rows(self, app):
        return [i.row for i in app.screen.query("#dev-list ListItem")]

    async def test_usb_list_attach_and_detach(self):
        app = self.app()
        async with app.run_test(size=(120, 50)) as pilot:
            await self.open_action(app, pilot, DEVICE_ACTIONS[1][0],
                                   screen=DeviceListScreen)
            rows = self.rows(app)
            self.assertEqual([(r.flag, r.value) for r in rows], [
                ("--attach", "0b05:19b6"), ("--detach", "8087:0032"),
                (None, "046d:c547"), (None, "1234:0001"), (None, "1234:0001")])
            # The cursor starts on the first row that can be picked; the
            # command it would run is on screen before Enter.
            preview = str(app.screen.query_one("#dev-preview", Static).render())
            self.assertIn("guest --name win-b usb --attach 0b05:19b6", preview)
            # A refused row says why and runs nothing.
            await pilot.press("down", "down", "enter")
            await pilot.pause()
            self.assertIsInstance(app.screen, DeviceListScreen)
            await pilot.press("up", "enter")                     # in the guest
            await self.settle(app, pilot)
            self.assertEqual(self.argvs(app),
                             [["guest", "--name", "win-b", "usb", "--detach", "8087:0032"]])

    async def test_usb_list_of_a_shut_off_guest_runs_nothing(self):
        app = self.app()
        async with app.run_test(size=(120, 50)) as pilot:
            await self.open_action(app, pilot, DEVICE_ACTIONS[1][0], domain_downs=0,
                                   screen=DeviceListScreen)        # win-a
            self.assertTrue(self.rows(app))
            self.assertFalse(any(r.selectable for r in self.rows(app)))
            await pilot.press("enter")
            await self.settle(app, pilot)
            self.assertIsInstance(app.screen, DeviceListScreen)
            self.assertEqual(app.history.entries(), [])

    async def test_nvme_list_of_a_shut_off_guest(self):
        app = self.app()
        async with app.run_test(size=(120, 50)) as pilot:
            await self.open_action(app, pilot, DEVICE_ACTIONS[2][0], domain_downs=0,
                                   screen=DeviceListScreen)        # win-a
            self.assertEqual([(r.flag, r.value) for r in self.rows(app)], [
                ("--detach", "0000:03:00.0"), ("--attach", "0000:02:00.0"),
                (None, "0000:05:00.0")])
            await pilot.press("down", "enter")
            await self.settle(app, pilot)
            self.assertEqual(self.argvs(app),
                             [["guest", "--name", "win-a", "nvme", "--attach", "0000:02:00.0"]])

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
