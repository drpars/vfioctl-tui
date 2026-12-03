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

from textual.widgets import Checkbox, Input, RichLog, Select, Static

from vfioctl_tui import spec, wizard
from vfioctl_tui.app import ENV_VFIOCTL, VfioctlTUI
from vfioctl_tui.history import History
from vfioctl_tui.screens import ConfirmScreen
from vfioctl_tui.wizard_screen import OTHER, PASSWORD_FILE_SHOWN, WizardScreen

FAKE = [sys.executable, str(Path(__file__).with_name("fake_vfioctl.py"))]


class Coverage(unittest.TestCase):
    """In every mode, every option of `guest` and `guest build` is in a step,
    in Gelişmiş, or named in not_in_wizard with a reason -- exactly one."""

    def test_every_flag_has_exactly_one_place(self):
        flags = [o.flags[0] for scope in (wizard.GUEST, wizard.BUILD)
                 for o in spec.command(*scope).options]
        for mode in wizard.MODES.values():
            with self.subTest(mode=mode.key):
                stepped = [f.key for s in mode.steps for f in s.fields
                           if f.key.startswith("--")]
                advanced = [f.key for f in wizard.advanced_fields(mode)]
                excluded = list(mode.not_in_wizard)
                placed = stepped + advanced + excluded
                self.assertEqual(sorted(placed), sorted(flags))
                self.assertEqual(len(placed), len(set(placed)), "a flag is in two places")

    def test_stepped_flags_exist(self):
        flags = {f for scope in (wizard.GUEST, wizard.BUILD)
                 for o in spec.command(*scope).options for f in o.flags}
        for mode in wizard.MODES.values():
            for s in mode.steps:
                for f in s.fields:
                    if f.key.startswith("--"):
                        self.assertIn(f.key, flags, mode.key)
            for flag in mode.fixed:
                self.assertIn(flag, mode.not_in_wizard, mode.key)

    def test_exclusions_have_reasons(self):
        for mode in wizard.MODES.values():
            for flag, reason in mode.not_in_wizard.items():
                self.assertTrue(reason.strip(), (mode.key, flag))

    def test_gate_flags_are_never_fields(self):
        """A consent is answered over vfioctl's own words, not a checkbox."""
        for mode in wizard.MODES.values():
            keys = {f.key for f in wizard.all_fields(mode)}
            for flag in ("--confirm-wipe", "--confirm-undefine", "--password"):
                self.assertNotIn(flag, keys, mode.key)

    def test_adopt_keeps_only_what_the_round_reads(self):
        # guest/build.py cmd_build (88a4827): the rest is refused or read only
        # after the adopting round has returned.
        self.assertEqual([f.key for f in wizard.advanced_fields(wizard.ADOPT)],
                         ["--force"])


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

    def test_name_is_vfioctls_domain_name(self):
        for bad in ("", ".", "..", "a/b"):
            self.assertTrue(wizard.missing(self.values(**{"--name": bad})), bad)
        self.assertEqual(wizard.missing(self.values(**{"--name": "win-2"})), [])

    def test_memory_range_from_doctor(self):
        limits = {"memory_mib": {"min": 4096, "max": 23710}}
        self.assertEqual(wizard.missing(self.values(), limits=limits), [])
        for bad in ("4000", "23711"):
            self.assertTrue(wizard.missing(self.values(**{"--memory": bad}),
                                           limits=limits), bad)
        # Unknown limits: no opinion, vfioctl answers.
        self.assertEqual(wizard.missing(self.values(**{"--memory": "1"})), [])

    def test_disk_is_advanced_since_d6(self):
        # vfioctl d6c5cec: the image follows --name, so an empty --disk is
        # right and the field left the first step.
        self.assertNotIn("--disk", wizard.stepped_keys(wizard.QCOW2))
        self.assertIn("--disk", [f.key for f in wizard.advanced_fields(wizard.QCOW2)])
        self.assertNotIn("--disk", wizard.build_argv(self.values(), None))

    def test_nvme_sends_the_controller_and_no_image(self):
        v = wizard.initial_values(wizard.NVME)
        v.update({"--user": "drpars", wizard.PASSWORD: "x", wizard.PASSWORD_AGAIN: "x"})
        self.assertTrue(wizard.missing(v, wizard.NVME))      # address empty
        v["--system-nvme"] = "0000:03:00.0"
        self.assertEqual(wizard.missing(v, wizard.NVME), [])
        argv = wizard.build_argv(v, "/run/pw", wizard.NVME)
        b = argv.index("build")
        self.assertEqual(argv[argv.index("--system-nvme") + 1], "0000:03:00.0")
        self.assertGreater(argv.index("--system-nvme"), b)
        for absent in ("--disk", "--size", "--adopt", "--confirm-wipe"):
            self.assertNotIn(absent, argv)
        self.assertEqual(argv[argv.index("--password-file") + 1], "/run/pw")

    def test_adopt_sends_adopt_and_nothing_of_an_install(self):
        v = wizard.initial_values(wizard.ADOPT)
        self.assertEqual(wizard.missing(v, wizard.ADOPT), ["NVMe denetleyicisi"])
        v["--system-nvme"] = "0000:03:00.0"
        self.assertEqual(wizard.missing(v, wizard.ADOPT), [])  # no user, no password
        argv = wizard.build_argv(v, "/run/pw", wizard.ADOPT)
        tail = argv[argv.index("build") + 1:]
        self.assertEqual(tail[0], "--adopt")
        self.assertIn("--system-nvme", tail)
        for absent in ("--password-file", "--user", "--locale", "--image-name",
                       "--setup", "--debloat", "--confirm-wipe"):
            self.assertNotIn(absent, argv)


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
                await self.settle(app, pilot)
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

    async def settle(self, app, pilot):
        await pilot.pause()
        await app.workers.wait_for_complete()
        await pilot.pause()

    async def confirm(self, app, pilot, expect: str) -> None:
        self.assertIsInstance(app.screen, ConfirmScreen)
        body = "".join(str(w.render()) for w in app.screen.query(Static))
        self.assertIn(expect, body)
        app.screen.query_one("#confirm-input", Input).value = "EVET"
        app.screen.action_yes()
        await self.settle(app, pilot)

    async def open_task(self, app, pilot, task_id):
        menu = app.query_one("#task-list")
        menu.index = [i.task_id for i in menu.children].index(task_id)
        await pilot.press("enter")
        await self.settle(app, pilot)
        self.assertIsInstance(app.screen, WizardScreen)
        return app.screen

    async def test_pick_lists_come_from_vfioctl(self):
        """vCPU steps and memory range: doctor --json; NVMe: inventory --json;
        editions: guest images --json once an ISO is picked."""
        iso = Path(self.tmp.name) / "win.iso"
        iso.write_bytes(b"")
        app = VfioctlTUI(history=History(Path(self.tmp.name) / "state"))
        with mock.patch("vfioctl_tui.wizard_screen.find_isos", return_value=[iso]):
            async with app.run_test(size=(120, 50)) as pilot:
                screen = await self.open_task(app, pilot, "windows-nvme")
                vcpu = screen.query_one("#f-vcpu", Select)
                self.assertEqual([v for _, v in vcpu._options][:-1],
                                 [str(n) for n in range(2, 17, 2)])
                self.assertEqual(vcpu.value, "8")
                nvme = screen.query_one("#f-system-nvme", Select)
                self.assertEqual([v for _, v in nvme._options],
                                 ["", "0000:02:00.0", OTHER])
                # The drive to wipe is never pre-picked.
                self.assertEqual(screen.values["--system-nvme"], "")
                self.assertIn("NVMe denetleyicisi", wizard.missing(screen.values,
                                                                   wizard.NVME))
                nvme.value = "0000:02:00.0"
                await pilot.pause()
                self.assertEqual(screen.values["--system-nvme"], "0000:02:00.0")
                help_text = str(screen.query_one("#f-system-nvme-help", Static).render())
                self.assertIn("0000:05:00.0", help_text)       # refused, said why

                screen.query_one("#f-memory", Input).value = "99999"
                await pilot.pause()
                self.assertIn("23710", str(screen.query_one("#wizard-problems",
                                                            Static).render()))

                image = screen.query_one("#f-image-name", Select)
                screen.query_one("#f-win-iso", Select).value = str(iso)
                await self.settle(app, pilot)
                self.assertEqual([v for _, v in image._options],
                                 ["Windows 11 Home", "Windows 11 Pro", OTHER])
                self.assertEqual(image.value, "Windows 11 Pro")
                self.assertIn("--image-name 'Windows 11 Pro'", screen.command_line())
                image.value = "Windows 11 Home"
                await pilot.pause()
                self.assertIn("--image-name 'Windows 11 Home'", screen.command_line())

    async def test_nvme_wizard_through_both_build_gates(self):
        """Wipe gate, then (--force over a domain on another drive) the
        undefine gate: each refusal is shown, each EVET adds its own flag, and
        the password file is there for every run and gone after the last."""
        app = VfioctlTUI(history=History(Path(self.tmp.name) / "state"))
        with mock.patch("vfioctl_tui.wizard_screen.find_isos", return_value=[]):
            async with app.run_test(size=(120, 50)) as pilot:
                screen = await self.open_task(app, pilot, "windows-nvme")
                self.assertIs(screen.mode, wizard.NVME)
                self.assertEqual(len(screen.query("#f-disk")), 0)
                self.assertEqual(len(screen.query("#f-size")), 0)
                for wid, value in (("#f-name", "w-sys"),
                                   ("#f-user", "drpars"),
                                   ("#f-password", "gizli parola"),
                                   ("#f-password-again", "gizli parola")):
                    screen.query_one(wid, Input).value = value
                screen.query_one("#f-system-nvme", Select).value = "0000:02:00.0"
                screen.query_one("#f-force", Checkbox).value = True
                await pilot.pause()
                for _ in wizard.all_steps(wizard.NVME):
                    screen.action_next()
                await pilot.pause()
                summary = str(screen.query_one("#summary-text", Static).render())
                self.assertIn("DİSKİ SİLER", summary)
                self.assertNotIn("--confirm-wipe", screen.command_line())
                screen.action_run()
                await pilot.pause()

                await self.confirm(app, pilot, "--force")             # TUI's own
                await self.confirm(app, pilot, "SAHTE DISK SN-123")   # wipe gate
                await self.confirm(app, pilot, "ESKI DISK SN-9")      # undefine gate
                self.assertNotIsInstance(app.screen, ConfirmScreen)

                third, second, first = app.history.entries()
                self.assertEqual((first["rc"], second["rc"], third["rc"]), (1, 1, 0))
                self.assertNotIn("--confirm-wipe", first["argv"])
                self.assertEqual(second["argv"][-1], "--confirm-wipe")
                self.assertNotIn("--confirm-undefine", second["argv"])
                self.assertEqual(third["argv"][-2:], ["--confirm-wipe", "--confirm-undefine"])
                text = "\n".join(s.text for s in app.query_one("#output", RichLog).lines)
                self.assertIn("password-file: gizli parola", text)
                for e in (first, second, third):
                    self.assertNotIn("gizli parola", " ".join(e["argv"]))
                self.assertEqual(list((self.runtime / "vfioctl-tui").iterdir()), [],
                                 "password file left behind")

    async def test_adopt_wizard_asks_no_password_and_no_gate(self):
        app = VfioctlTUI(history=History(Path(self.tmp.name) / "state"))
        with mock.patch("vfioctl_tui.wizard_screen.find_isos", return_value=[]):
            async with app.run_test(size=(120, 50)) as pilot:
                screen = await self.open_task(app, pilot, "windows-adopt")
                self.assertEqual(len(screen.query("#f-password")), 0)
                # Typed past the list: "Başka…" opens a text field.
                screen.query_one("#f-system-nvme", Select).value = OTHER
                await pilot.pause()
                screen.query_one("#f-system-nvme-other", Input).value = "0000:03:00.0"
                await pilot.pause()
                self.assertIn("--system-nvme 0000:03:00.0", screen.command_line())
                for _ in wizard.all_steps(wizard.ADOPT):
                    screen.action_next()
                await pilot.pause()
                summary = str(screen.query_one("#summary-text", Static).render())
                self.assertIn("YAZILMAZ", summary)
                self.assertNotIn(PASSWORD_FILE_SHOWN, summary)
                screen.action_run()
                await self.settle(app, pilot)
                self.assertNotIsInstance(app.screen, ConfirmScreen)
                (entry,) = app.history.entries()
                self.assertEqual(entry["rc"], 0)
                tail = entry["argv"][entry["argv"].index("build") + 1:]
                self.assertEqual(tail[0], "--adopt")
                self.assertNotIn("--password-file", tail)

    async def test_missing_fields_block_run(self):
        app = VfioctlTUI(history=History(Path(self.tmp.name) / "state"))
        with mock.patch("vfioctl_tui.wizard_screen.find_isos", return_value=[]):
            async with app.run_test(size=(120, 50)) as pilot:
                await pilot.press("enter")
                await self.settle(app, pilot)
                screen = app.screen
                for _ in wizard.all_steps():
                    screen.action_next()
                screen.action_run()
                await pilot.pause()
                self.assertIs(app.screen, screen)
                self.assertEqual(app.history.entries(), [])


if __name__ == "__main__":
    unittest.main()
