"""Completeness, now that the forms come from `vfioctl schema` (D1).

The forms cannot miss a flag: the app builds them from the installed
vfioctl's own argparse tree at every start. What can still go stale is what is
written by hand, so this checks two things:

  * every flag the TUI names by hand (wizard steps and exclusions, menu
    actions, flows, gates) exists in the schema -- against the snapshot, and
    against the installed vfioctl;
  * the snapshot the other tests run on (tests/data/schema.json) is the
    installed vfioctl's. When vfioctl changes, this fails: refresh it with
    `vfioctl schema > tests/data/schema.json` and re-run.

The installed-vfioctl half is skipped when vfioctl is not installed -- a skip,
never a pass.
"""

import json
import shutil
import sys
import unittest

from tests import SCHEMA
from vfioctl_tui import flows, gates, spec, vfjson, wizard
from vfioctl_tui.app import vfioctl_argv
from vfioctl_tui.screens import DEVICE_ACTIONS, HOST_ACTIONS, MANAGE_ACTIONS


def hand_named_flags() -> list[tuple[tuple[str, ...], str, str]]:
    """(command path, flag, where it is named)."""
    out = []
    for mode in wizard.MODES.values():
        for s in mode.steps:
            for f in s.fields:
                if f.key.startswith("--"):
                    out.append((f.scope, f.key, f"wizard {mode.key}"))
        for flag in list(mode.not_in_wizard) + list(mode.fixed):
            scope = wizard.GUEST if flag in ("--name", "--disk") else wizard.BUILD
            out.append((scope, flag, f"wizard {mode.key} exclusion"))
    for table in (MANAGE_ACTIONS, DEVICE_ACTIONS, HOST_ACTIONS):
        for label, path, prefill, *_ in table:
            for key in prefill:
                scope, flag = key.split(":")
                out.append((tuple(scope.split()) if scope else (), flag, label))
    for path, flags in gates.GATES.items():
        out += [(path, f, "gates") for f in flags]
    for flow in flows.FLOWS.values():
        for step in flow.steps:
            argv = step.tail("w", {})
            command = gates.command_of(argv)
            assert command is not None, (flow.id, argv)
            for a in argv:
                if a.startswith("--"):
                    out.append((command.path, a, f"flow {flow.id}"))
    return out


def present(path: tuple[str, ...], flag: str) -> bool:
    """A flag of the command or of a parser on its way (guest's --name)."""
    return any(flag in spec.flags_of(*path[:i]) for i in range(len(path) + 1))


class HandNamed(unittest.TestCase):
    def test_every_hand_named_flag_is_in_the_snapshot(self):
        for path, flag, where in hand_named_flags():
            with self.subTest(where=where, flag=flag):
                self.assertTrue(present(path, flag), f"{' '.join(path)} {flag}")


@unittest.skipUnless(shutil.which(vfioctl_argv()[0]), "vfioctl is not installed")
class Installed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.live = vfjson.schema(vfioctl_argv())

    def test_snapshot_is_the_installed_schema(self):
        snapshot = json.loads(SCHEMA.read_text(encoding="utf-8"))
        self.assertEqual(snapshot, self.live,
                         "tests/data/schema.json is stale: "
                         "vfioctl schema > tests/data/schema.json")

    def test_report_denominator(self):
        commands = spec.parse(self.live)
        runnable = sum(c.runnable for c in commands)
        options = sum(len(c.options) for c in commands)
        print(f"\n  vfioctl schema: {runnable} commands, {options} options",
              file=sys.stderr)
        self.assertGreater(options, 0)


if __name__ == "__main__":
    unittest.main()
