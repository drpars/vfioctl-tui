"""The Windows wizard: no `guest build` flag goes missing, the argv is the one
the summary shows, and a run through the screen reaches vfioctl with the
password in a file that is gone afterwards."""

import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from textual.widgets import Input, RichLog, Static

from vfioctl_tui import spec, wizard
from vfioctl_tui.app import ENV_VFIOCTL, VfioctlTUI
from vfioctl_tui.history import History
from vfioctl_tui.wizard_screen import PASSWORD_FILE_SHOWN, WizardScreen

FAKE = [sys.executable, str(Path(__file__).with_name("fake_vfioctl.py"))]


class Coverage(unittest.TestCase):
    """Every option of `guest` and `guest build` is in a step, in Gelişmiş, or
    named in NOT_IN_WIZARD with a reason -- and in exactly one of them."""

    def test_every_flag_has_exactly_one_place(self):
        flags = [o.flags[0] for scope in (wizard.GUEST, wizard.BUILD)
                 for o in spec.command(*scope).options]
        stepped = [f.key for s in wizard.STEPS for f in s.fields if f.key.startswith("--")]
        advanced = [f.key for f in wizard.advanced_fields()]
        excluded = list(wizard.NOT_IN_WIZARD)
        placed = stepped + advanced + excluded
        self.assertEqual(sorted(placed), sorted(flags))
        self.assertEqual(len(placed), len(set(placed)), "a flag is in two places")

    def test_stepped_flags_exist(self):
        flags = {f for scope in (wizard.GUEST, wizard.BUILD)
                 for o in spec.command(*scope).options for f in o.flags}
        for s in wizard.STEPS:
            for f in s.fields:
                if f.key.startswith("--"):
                    self.assertIn(f.key, flags)

    def test_exclusions_have_reasons(self):
        for flag, reason in wizard.NOT_IN_WIZARD.items():
            self.assertTrue(reason.strip(), flag)


class Argv(unittest.TestCase):
    def values(self, **extra):
        v = wizard.initial_values()
        v.update({"--user": "drpars", wizard.PASSWORD: "x", wizard.PASSWORD_AGAIN: "x"})
        v.update(extra)
        return v

    def test_initial_values_are_sent_and_guest_flags_precede_build(self):
        argv = wizard.build_argv(self.values(), "/run/pw")
        self.assertEqual(argv[:3], ["guest", "--name", "win11-test"])
        b = argv.index("build")
        tail = argv[b + 1:]
        for flag, value in (("--memory", "8192"), ("--vcpu", "8"), ("--size", "64G"),
                            ("--image-name", "Windows 11 Pro"), ("--locale", "tr-TR"),
                            ("--timezone", "Turkey Standard Time"), ("--user", "drpars"),
                            ("--password-file", "/run/pw")):
            self.assertEqual(tail[tail.index(flag) + 1], value)
        self.assertNotIn("--password", argv)
        self.assertNotIn("--win-iso", argv)      # empty = vfioctl searches
        self.assertNotIn("--hostname", argv)

    def test_switches_and_advanced(self):
        argv = wizard.build_argv(self.values(**{
            "--debloat": True, "--setup": True, "--force": True,
            "--timeout": "60", "--disk": "/x.qcow2"}), None)
        b = argv.index("build")
        self.assertIn("--disk", argv[:b])         # guest-scope stays before build
        for flag in ("--debloat", "--setup", "--force", "--timeout"):
            self.assertIn(flag, argv[b:])
        self.assertNotIn("--secure-boot", argv)

    def test_missing(self):
        self.assertEqual(wizard.missing(self.values()), [])
        self.assertTrue(wizard.missing(self.values(**{"--user": " "})))
        self.assertIn("Parolalar aynı değil",
                      wizard.missing(self.values(**{wizard.PASSWORD_AGAIN: "y"})))


class Screen(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        runtime = Path(self.tmp.name) / "run"
        runtime.mkdir()
        self.runtime = runtime
        patcher = mock.patch.dict(os.environ, {ENV_VFIOCTL: shlex.join(FAKE),
                                               "XDG_RUNTIME_DIR": str(runtime)})
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_menu_to_wizard_to_run(self):
        app = VfioctlTUI(history=History(Path(self.tmp.name) / "state"))
        with mock.patch("vfioctl_tui.wizard_screen.find_isos", return_value=[]):
            async with app.run_test(size=(120, 50)) as pilot:
                await pilot.press("enter")          # first menu task: Windows kur qcow2
                await pilot.pause()
                screen = app.screen
                self.assertIsInstance(screen, WizardScreen)

                # Typed keys reach the field, not the app's q (quit) / r (run).
                for _ in range(2):
                    screen.action_next()
                await pilot.pause()
                screen.query_one("#f-user", Input).focus()
                await pilot.press("q", "r")
                self.assertEqual(screen.query_one("#f-user", Input).value, "qr")
                self.assertIs(app.screen, screen)
                await pilot.press("tab")        # focus off the input: q must still not quit
                await pilot.press("q")
                self.assertIs(app.screen, screen)
                self.assertTrue(app.is_running)

                screen.query_one("#f-user", Input).value = "drpars"
                screen.query_one("#f-password", Input).value = "gizli parola"
                screen.query_one("#f-password-again", Input).value = "gizli parola"
                await pilot.pause()
                preview = str(screen.query_one("#wizard-preview", Static).render())
                self.assertIn("--user drpars", preview)
                self.assertIn(PASSWORD_FILE_SHOWN, preview)
                self.assertNotIn("gizli", preview)

                for _ in wizard.all_steps():
                    screen.action_next()
                await pilot.pause()
                self.assertTrue(screen.on_summary)
                summary = str(screen.query_one("#summary-text", Static).render())
                self.assertIn("--user drpars", summary)
                self.assertNotIn("düzeltin", summary)
                screen.action_run()
                await pilot.pause()
                await app.workers.wait_for_complete()
                await pilot.pause()

                text = "\n".join(s.text for s in app.query_one("#output", RichLog).lines)
                self.assertIn("password-file: gizli parola", text)
                self.assertIn("guest --name win11-test build", text)
                (entry,) = app.history.entries()
                self.assertEqual(entry["rc"], 0)
                self.assertNotIn("gizli parola", " ".join(entry["argv"]))
                self.assertEqual(list((self.runtime / "vfioctl-tui").iterdir()), [],
                                 "password file left behind")
                log = Path(entry["log"]).read_text(encoding="utf-8")
                self.assertIn("password-file:", log)

    async def test_missing_fields_block_run(self):
        app = VfioctlTUI(history=History(Path(self.tmp.name) / "state"))
        with mock.patch("vfioctl_tui.wizard_screen.find_isos", return_value=[]):
            async with app.run_test(size=(120, 50)) as pilot:
                await pilot.press("enter")
                await pilot.pause()
                screen = app.screen
                for _ in wizard.all_steps():
                    screen.action_next()
                screen.action_run()
                await pilot.pause()
                self.assertIs(app.screen, screen)
                self.assertEqual(app.history.entries(), [])


if __name__ == "__main__":
    unittest.main()
