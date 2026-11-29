import unittest

from vfioctl_tui import spec
from vfioctl_tui.surface import SurfaceError, parse_usage, subcommands

BUILD_LIKE = """\
usage: vfioctl guest build [-h] [--win-iso WIN_ISO] [--adopt]
                           [--system-nvme PCI]
                           [--secure-boot | --no-secure-boot]

options:
  --adopt   this --line-in-prose must not count
"""

ROOT_LIKE = """\
usage: vfioctl [-h] [--profile PROFILE]
               {doctor,inventory,guest} ...
"""


class ParseUsage(unittest.TestCase):
    def test_values_switches_and_pairs(self):
        self.assertEqual(parse_usage(BUILD_LIKE), frozenset({
            (("--win-iso",), True),
            (("--adopt",), False),
            (("--system-nvme",), True),
            (("--secure-boot", "--no-secure-boot"), False),
        }))

    def test_exclusive_group_of_unrelated_flags_is_two_options(self):
        text = "usage: x [-h] [--a | --b B]\n"
        self.assertEqual(parse_usage(text), frozenset({(("--a",), False), (("--b",), True)}))

    def test_unparsed_flag_raises_instead_of_shrinking(self):
        # nargs='?' renders nested brackets; the bracket regex cannot read it.
        text = "usage: x [-h] [--foo [FOO]] --required R\n"
        with self.assertRaises(SurfaceError):
            parse_usage(text)

    def test_subcommands(self):
        self.assertEqual(subcommands(ROOT_LIKE), ["doctor", "inventory", "guest"])
        self.assertEqual(subcommands(BUILD_LIKE), [])


class SpecShape(unittest.TestCase):
    def test_pairs_are_recognised(self):
        build = next(c for c in spec.COMMANDS if c.path == ("guest", "build"))
        self.assertEqual(sum(o.is_pair for o in build.options), 4)

    def test_paths_unique(self):
        paths = [c.path for c in spec.COMMANDS]
        self.assertEqual(len(paths), len(set(paths)))

    def test_read_only_commands_take_no_flags(self):
        for c in spec.COMMANDS:
            if c.read_only:
                self.assertEqual(c.options, (), c.name)


if __name__ == "__main__":
    unittest.main()
