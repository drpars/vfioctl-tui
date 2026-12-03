"""F2: every command has a form, the form covers spec.py exactly, every
command runs from its form, and the confirmations behave."""

import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.widgets import Input, ListView, RichLog, Static

from vfioctl_tui import form, gates, spec
from vfioctl_tui.app import ENV_VFIOCTL, TASKS, VfioctlTUI
from vfioctl_tui.history import History
from vfioctl_tui.screens import ActionsScreen, ConfirmScreen, FormScreen

FAKE = [sys.executable, str(Path(__file__).with_name("fake_vfioctl.py"))]


class Coverage(unittest.TestCase):
    def test_form_is_every_option_on_the_way_to_the_command(self):
        for c in spec.runnable():
            want = [(s, o.flags) for s in form.scopes(c) for o in spec.command(*s).options]
            got = [(f.scope, f.option.flags) for f in form.fields(c)]
            self.assertEqual(got, want, c.name)
            ids = [f.widget_id for f in form.fields(c)]
            self.assertEqual(len(ids), len(set(ids)), f"{c.name}: widget id clash")

    def test_every_spec_option_reaches_some_form(self):
        reached = {(f.scope, f.option.flags)
                   for c in spec.runnable() for f in form.fields(c)}
        every = {(c.path, o.flags) for c in spec.COMMANDS for o in c.options}
        self.assertEqual(reached, every)


class Argv(unittest.TestCase):
    def test_scopes_land_in_order(self):
        c = spec.command("guest", "smbios")
        argv = form.build_argv(c, {":--profile": "g14", "guest:--name": "w",
                                   "guest smbios:--off": True}, None)
        self.assertEqual(argv, ["--profile", "g14", "guest", "--name", "w",
                                "smbios", "--off"])

    def test_empty_sends_nothing(self):
        c = spec.command("guest", "setup")
        self.assertEqual(form.build_argv(c, {}, None), ["guest", "setup"])

    def test_secret_becomes_password_file(self):
        c = spec.command("guest", "autologon")
        values = {"guest autologon:--password": "gizli", "guest autologon:--user": "u"}
        argv = form.build_argv(c, values, "/run/pw")
        self.assertIn("--password-file", argv)
        self.assertNotIn("gizli", argv)
        self.assertNotIn("--password", argv)
        self.assertEqual(form.secret_value(c, values), "gizli")
        values["guest autologon:--password-file"] = "/x"
        self.assertTrue(form.problems(c, values))

    def test_command_of_skips_flag_values(self):
        self.assertEqual(gates.command_of(["guest", "--name", "setup", "status"]).path,
                         ("guest", "status"))
        self.assertIsNone(gates.command_of(["guest"]))

    def test_refusal_needs_mark_flag_and_nonzero(self):
        c = spec.command("guest", "secureboot")
        out = ["Bilerek isteniyorsa: vfioctl guest secureboot --yes"]
        self.assertEqual(gates.refusal(c, ["guest", "secureboot"], 1, out), "--yes")
        self.assertIsNone(gates.refusal(c, ["guest", "secureboot"], 0, out))
        self.assertIsNone(gates.refusal(c, ["guest", "secureboot", "--yes"], 1, out))
        self.assertIsNone(gates.refusal(c, ["guest", "secureboot"], 1, ["başka hata"]))

    def test_build_has_two_gates_read_by_the_hint_last_word(self):
        c = spec.command("guest", "build")
        argv = ["guest", "build", "--system-nvme", "0000:03:00.0"]
        wipe = ["HATA: … Bilerek isteniyorsa: vfioctl guest build --system-nvme "
                "0000:03:00.0 --confirm-wipe"]
        self.assertEqual(gates.refusal(c, argv, 1, wipe), "--confirm-wipe")
        undefine = ["HATA: … Bilerek isteniyorsa: vfioctl guest build --system-nvme "
                    "0000:03:00.0 --force --confirm-wipe --confirm-undefine"]
        self.assertEqual(gates.refusal(c, argv + ["--force", "--confirm-wipe"], 1,
                                       undefine), "--confirm-undefine")
        # A flag mentioned elsewhere in the hint is not the one asked for.
        self.assertIsNone(gates.refusal(c, argv + ["--confirm-wipe"], 1, wipe))

    def kinds(self, *path):
        return {f.flag: f for f in form.fields(spec.command(*path))}

    def test_kinds_follow_the_schema(self):
        build = self.kinds("guest", "build")
        self.assertEqual(build["--name"].kind, "domain")        # type domain_name
        self.assertEqual(build["--memory"].kind, "int")
        self.assertEqual(build["--secure-boot"].kind, "pair")
        self.assertEqual(build["--password"].kind, "secret")
        self.assertEqual(build["--adopt"].kind, "switch")
        self.assertEqual(build["--win-iso"].kind, "text")
        self.assertEqual(self.kinds("selftest")["--domain"].kind, "domain")

    def test_help_is_vfioctls_with_its_default(self):
        f = self.kinds("selftest")["--rounds"]
        self.assertIn(f.option.help, form.help_line(f))
        self.assertIn("(boş: 5)", form.help_line(f))
        hidden = self.kinds("uninstall")["--kvmfr-mb"]
        self.assertTrue(hidden.option.hidden)
        self.assertIn("gizli", form.help_line(hidden))

    def test_choices_become_a_select(self):
        doc = {"parser": {"options": [], "positionals": [], "commands": {"x": {
            "help": "x", "positionals": [], "commands": None, "options": [
                {"dest": "mode", "flags": ["--mode"], "kind": "value", "type": "str",
                 "default": "a", "choices": ["a", "b"], "metavar": None,
                 "help": "kip", "hidden": False}]}}}}
        (_, x) = spec.parse(doc)
        (o,) = x.options
        self.assertEqual((form._kind(x.path, o), o.choices), ("choice", ("a", "b")))

    def test_a_positional_is_refused_loudly(self):
        doc = {"parser": {"options": [], "positionals": [], "commands": {"x": {
            "help": "x", "options": [], "commands": None,
            "positionals": [{"dest": "path"}]}}}}
        with self.assertRaises(spec.SchemaError):
            spec.parse(doc)


class AppForms(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        runtime = Path(self.tmp.name) / "run"
        runtime.mkdir()
        self.runtime = runtime
        for p in (mock.patch.dict(os.environ, {ENV_VFIOCTL: shlex.join(FAKE),
                                               "XDG_RUNTIME_DIR": str(runtime)}),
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

    async def confirm(self, app, pilot):
        self.assertIsInstance(app.screen, ConfirmScreen)
        app.screen.query_one("#confirm-input", Input).value = "EVET"
        app.screen.action_yes()
        await self.settle(app, pilot)

    async def test_every_command_runs_from_its_form(self):
        app = self.app()
        async with app.run_test(size=(120, 50)) as pilot:
            for c in spec.runnable():
                app.open_form(c)
                await pilot.pause()
                self.assertIsInstance(app.screen, FormScreen, c.name)
                app.screen.action_run()
                await pilot.pause()
                if isinstance(app.screen, ConfirmScreen):   # clean, uninstall
                    await self.confirm(app, pilot)
                await self.settle(app, pilot)
                if isinstance(app.screen, ConfirmScreen):   # secureboot's gate
                    await self.confirm(app, pilot)
            ran = {tuple(a for a in e["argv"][len(FAKE):] if not a.startswith("-"))
                   for e in app.history.entries()}
            self.assertEqual(ran, {c.path for c in spec.runnable()})

    async def test_two_step_gate(self):
        app = self.app()
        async with app.run_test(size=(120, 50)) as pilot:
            app.open_form(spec.command("guest", "secureboot"), {"guest:--name": "win-b"})
            await pilot.pause()
            app.screen.action_run()
            await self.settle(app, pilot)
            self.assertIsInstance(app.screen, ConfirmScreen)
            body = "".join(str(w.render()) for w in app.screen.query(Static))
            self.assertIn("sahte BitLocker uyarısı", body)   # vfioctl's words
            # A wrong answer does not go on.
            app.screen.query_one("#confirm-input", Input).value = "evet"
            app.screen.action_yes()
            await pilot.pause()
            self.assertIsInstance(app.screen, ConfirmScreen)
            await self.confirm(app, pilot)
            second, first = app.history.entries()
            self.assertEqual(first["rc"], 1)
            self.assertNotIn("--yes", first["argv"])
            self.assertEqual(second["argv"][-1], "--yes")
            self.assertEqual(second["rc"], 0)

    async def test_clean_asks_first_and_cancel_runs_nothing(self):
        app = self.app()
        async with app.run_test(size=(120, 50)) as pilot:
            app.open_form(spec.command("guest", "clean"), {"guest:--name": "win-a"})
            await pilot.pause()
            app.screen.action_run()
            await pilot.pause()
            self.assertIsInstance(app.screen, ConfirmScreen)
            app.screen.action_no()
            await self.settle(app, pilot)
            self.assertEqual(app.history.entries(), [])

    async def test_manage_picks_domain_then_action(self):
        app = self.app()
        async with app.run_test(size=(120, 50)) as pilot:
            app.query_one("#task-list", ListView).index = \
                [t[0] for t in TASKS].index("manage")
            await pilot.press("enter")
            await pilot.pause()
            self.assertIsInstance(app.screen, ActionsScreen)
            await pilot.press("down", "enter")                # win-b
            labels = [label for label, _, _ in app.screen.actions]
            await pilot.press(*["down"] * labels.index("Host SMBIOS kimliğini kaldır"))
            await pilot.press("enter")
            await pilot.pause()
            self.assertIsInstance(app.screen, FormScreen)
            preview = str(app.screen.query_one("#form-preview", Static).render())
            self.assertIn("guest --name win-b smbios --off", preview)
            app.screen.action_run()
            await self.settle(app, pilot)
            (entry,) = app.history.entries()
            self.assertEqual(entry["argv"][len(FAKE):],
                             ["guest", "--name", "win-b", "smbios", "--off"])
            self.assertIn("fake vfioctl", "\n".join(
                s.text for s in app.query_one("#output", RichLog).lines))

    async def test_autologon_password_through_file(self):
        app = self.app()
        async with app.run_test(size=(120, 50)) as pilot:
            app.open_form(spec.command("guest", "autologon"),
                          {"guest autologon:--user": "u",
                           "guest autologon:--password": "çok gizli"})
            await pilot.pause()
            self.assertNotIn("çok gizli",
                             str(app.screen.query_one("#form-preview", Static).render()))
            app.screen.action_run()
            await self.settle(app, pilot)
            (entry,) = app.history.entries()
            self.assertNotIn("çok gizli", " ".join(entry["argv"]))
            self.assertIn("password-file: çok gizli",
                          Path(entry["log"]).read_text(encoding="utf-8"))
            self.assertEqual(list((self.runtime / "vfioctl-tui").iterdir()), [])


if __name__ == "__main__":
    unittest.main()
