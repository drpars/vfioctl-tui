"""The TUI's table must match the installed vfioctl, command for command and
flag for flag. This is the completeness requirement made mechanical: a flag
vfioctl gains fails here before it can be missing from the UI.

Skipped when vfioctl is not installed -- a skip, never a pass.
"""

import shutil
import sys
import unittest

from vfioctl_tui import spec
from vfioctl_tui.app import vfioctl_argv
from vfioctl_tui.surface import live_surface


@unittest.skipUnless(shutil.which(vfioctl_argv()[0]), "vfioctl is not installed")
class Completeness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.live = live_surface(vfioctl_argv())
        cls.ours = spec.surface()

    def test_same_commands(self):
        self.assertEqual(sorted(self.live), sorted(self.ours))

    def test_same_options_per_command(self):
        for path, options in self.live.items():
            with self.subTest(command=" ".join(path) or "<root>"):
                ours = self.ours.get(path, frozenset())
                self.assertEqual(
                    sorted(options), sorted(ours),
                    f"missing in TUI: {sorted(options - ours)}; "
                    f"stale in TUI: {sorted(ours - options)}",
                )

    def test_report_denominator(self):
        commands = sum(1 for p in self.live if p not in ((), ("guest",)))
        options = sum(len(o) for o in self.live.values())
        print(f"\n  vfioctl surface: {commands} commands, {options} options",
              file=sys.stderr)
        self.assertGreater(options, 0)


if __name__ == "__main__":
    unittest.main()
