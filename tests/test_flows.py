"""F4b: Kabul testi and Kartlı oturum, and picking a flow up where it stopped."""

import os
import shlex
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.widgets import Button, Input, ListView

from vfioctl_tui import flows
from vfioctl_tui.app import ENV_VFIOCTL, RESUME_ID, TASKS, TaskItem, VfioctlTUI
from vfioctl_tui.history import History
from vfioctl_tui.screens import (
    ConfirmScreen, FlowScreen, FormScreen, NoticeScreen, ResumeScreen,
)

FAKE = [sys.executable, str(Path(__file__).with_name("fake_vfioctl.py"))]


class Steps(unittest.TestCase):
    def test_acceptance_reads_then_moves(self):
        values = {"selftest:--rounds": "1", "selftest:--preflight": True}
        pre, rounds = (s.tail("w", values) for s in flows.ACCEPTANCE.steps)
        self.assertEqual(pre, ["selftest", "--rounds", "1", "--domain", "w", "--preflight"])
        self.assertEqual(rounds, ["selftest", "--rounds", "1", "--domain", "w"])
        self.assertEqual([s.card for s in flows.ACCEPTANCE.steps], [False, True])

    def test_flow_domain_wins_over_form(self):
        (pre, _) = (s.tail("w", {"selftest:--domain": "other"})
                    for s in flows.ACCEPTANCE.steps)
        self.assertEqual(pre, ["selftest", "--domain", "w", "--preflight"])

    def test_card_session(self):
        self.assertEqual([s.tail("w", {}) for s in flows.CARD_SESSION.steps], [
            ["guest", "--name", "w", "passthrough"],
            ["selftest", "--domain", "w", "--preflight"],
            ["guest", "--name", "w", "setup", "--start"],
        ])
        self.assertEqual([s.card for s in flows.CARD_SESSION.steps],
                         [False, False, True])

    def test_every_flow_is_a_menu_task(self):
        ids = {t[0] for t in TASKS}
        self.assertLessEqual(set(flows.FLOWS), ids)


class Store(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = flows.FlowStore(Path(self.tmp.name) / "state")

    def test_round_trip_private(self):
        self.store.save(flows.FlowState("acceptance", "w", {"selftest:--rounds": "2"}, 1))
        self.assertEqual(stat.S_IMODE(self.store.path.stat().st_mode), 0o600)
        state = self.store.load()
        self.assertEqual((state.flow, state.domain, state.step), ("acceptance", "w", 1))
        self.assertEqual(state.values, {"selftest:--rounds": "2"})
        self.store.clear()
        self.assertIsNone(self.store.load())
        self.store.clear()                                  # twice is fine

    def test_stale_file_is_not_resumed(self):
        self.store.path.parent.mkdir(parents=True)
        for text in ("{", '{"flow": "gone", "domain": "w"}',
                     '{"flow": "acceptance", "domain": "w", "step": 7}'):
            self.store.path.write_text(text)
            self.assertIsNone(self.store.load(), text)


class FlowApp(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for p in (mock.patch.dict(os.environ, {ENV_VFIOCTL: shlex.join(FAKE)}),
                  mock.patch("vfioctl_tui.domains.list_domains",
                             return_value=["fail", "win-b"])):
            p.start()
            self.addCleanup(p.stop)

    def app(self):
        return VfioctlTUI(history=History(Path(self.tmp.name) / "state"),
                          load_help=False)

    def session(self, inside: bool):
        return mock.patch("vfioctl_tui.gates.in_session_terminal", return_value=inside)

    async def settle(self, app, pilot):
        for _ in range(3):
            await pilot.pause()
            await app.workers.wait_for_complete()
        await pilot.pause()

    def argvs(self, app):
        return [e["argv"][len(FAKE):] for e in reversed(app.history.entries())]

    def task_ids(self, app):
        return [i.task_id for i in app.query_one("#task-list", ListView).query(TaskItem)]

    async def open_task(self, app, pilot, task_id, domain):
        tasks = app.query_one("#task-list", ListView)
        tasks.focus()
        tasks.index = self.task_ids(app).index(task_id)
        await pilot.press("enter")
        await pilot.pause()
        if task_id == RESUME_ID:
            return
        self.assertIsInstance(app.screen, FlowScreen)
        await pilot.press(*["down"] * ["fail", "win-b"].index(domain), "enter")
        await pilot.pause()

    async def evet(self, app, pilot):
        self.assertIsInstance(app.screen, ConfirmScreen)
        app.screen.query_one("#confirm-input", Input).value = "EVET"
        app.screen.action_yes()
        await self.settle(app, pilot)

    async def test_card_session_stops_before_the_card_in_the_session(self):
        app = self.app()
        with self.session(True):
            async with app.run_test(size=(120, 50)) as pilot:
                await self.open_task(app, pilot, "card-session", "win-b")
                await self.settle(app, pilot)
                self.assertIsInstance(app.screen, NoticeScreen)
                self.assertEqual(self.argvs(app), [
                    ["guest", "--name", "win-b", "passthrough"],
                    ["selftest", "--domain", "win-b", "--preflight"],
                ])
                state = app.flow_store.load()
                self.assertEqual((state.flow, state.domain, state.step),
                                 ("card-session", "win-b", 2))
                self.assertEqual(self.task_ids(app)[0], RESUME_ID)

        # The TUI opened on the VT picks it up from the card step.
        app = self.app()
        with self.session(False):
            async with app.run_test(size=(120, 50)) as pilot:
                self.assertEqual(self.task_ids(app)[0], RESUME_ID)
                await self.open_task(app, pilot, RESUME_ID, None)
                self.assertIsInstance(app.screen, ResumeScreen)
                app.screen.query_one("#resume-go", Button).press()
                await self.settle(app, pilot)
                await self.evet(app, pilot)              # vfioctl's plain-VT gate
                self.assertEqual(self.argvs(app)[2:], [
                    ["guest", "--name", "win-b", "setup", "--start"],
                    ["guest", "--name", "win-b", "setup", "--start", "--yes"],
                ])
                self.assertIsNone(app.flow_store.load())
                self.assertNotIn(RESUME_ID, self.task_ids(app))

    async def test_acceptance_on_a_vt(self):
        app = self.app()
        with self.session(False):
            async with app.run_test(size=(120, 50)) as pilot:
                await self.open_task(app, pilot, "acceptance", "win-b")
                self.assertIsInstance(app.screen, FormScreen)
                self.assertEqual(app.screen.values["selftest:--domain"], "win-b")
                app.screen.values["selftest:--rounds"] = "1"
                app.screen.action_run()
                await self.settle(app, pilot)
                await self.evet(app, pilot)
                self.assertEqual(self.argvs(app), [
                    ["selftest", "--rounds", "1", "--domain", "win-b", "--preflight"],
                    ["selftest", "--rounds", "1", "--domain", "win-b"],
                    ["selftest", "--rounds", "1", "--domain", "win-b", "--yes"],
                ])
                self.assertIsNone(app.flow_store.load())

    async def test_a_failed_step_stops_and_stays_resumable(self):
        app = self.app()
        with self.session(False):
            async with app.run_test(size=(120, 50)) as pilot:
                await self.open_task(app, pilot, "card-session", "fail")
                await self.settle(app, pilot)
                self.assertEqual(self.argvs(app), [["guest", "--name", "fail", "passthrough"]])
                self.assertEqual(app.flow_store.load().step, 0)

    async def test_refused_gate_keeps_the_step(self):
        app = self.app()
        with self.session(False):
            async with app.run_test(size=(120, 50)) as pilot:
                await self.open_task(app, pilot, "card-session", "win-b")
                await self.settle(app, pilot)
                self.assertIsInstance(app.screen, ConfirmScreen)
                app.screen.action_no()
                await self.settle(app, pilot)
                self.assertEqual(len(self.argvs(app)), 3)
                self.assertEqual(app.flow_store.load().step, 2)

    async def test_drop(self):
        app = self.app()
        app.flow_store.save(flows.FlowState("acceptance", "win-b", {}, 1))
        async with app.run_test(size=(120, 50)) as pilot:
            await self.open_task(app, pilot, RESUME_ID, None)
            app.screen.query_one("#resume-drop", Button).press()
            await self.settle(app, pilot)
            self.assertIsNone(app.flow_store.load())
            self.assertNotIn(RESUME_ID, self.task_ids(app))
            self.assertEqual(app.history.entries(), [])


if __name__ == "__main__":
    unittest.main()
