"""What the TUI knows about vfioctl's command line.

Hand-written until vfioctl can dump its own argparse tree (handed over as D1).
Nothing here is trusted on its own: tests/test_completeness.py walks the
installed vfioctl's --help and compares it with this table, so a command or
flag added to vfioctl fails a test here instead of quietly missing from the UI.

A `--x/--no-x` pair (argparse.BooleanOptionalAction) is one Option with two
flags, because it is one setting with three states (on, off, default).

`read_only` marks the commands F0 is allowed to run: they take no flags and
write nothing. Everything else waits for F1's forms and two-step confirmation.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Option:
    flags: tuple[str, ...]
    metavar: str | None = None  # None: a switch, takes no value

    @property
    def takes_value(self) -> bool:
        return self.metavar is not None

    @property
    def is_pair(self) -> bool:
        return len(self.flags) == 2 and self.flags[1] == "--no-" + self.flags[0][2:]


@dataclass(frozen=True)
class Command:
    path: tuple[str, ...]
    summary: str
    options: tuple[Option, ...] = ()
    runnable: bool = True  # False for the root and the `guest` namespace
    read_only: bool = False

    @property
    def name(self) -> str:
        return " ".join(self.path) or "vfioctl"


def opt(*flags: str, metavar: str | None = None) -> Option:
    return Option(tuple(flags), metavar)


def pair(flag: str) -> Option:
    return Option((flag, "--no-" + flag[2:]))


COMMANDS: tuple[Command, ...] = (
    Command((), "kök seçenekler", (opt("--profile", metavar="PROFILE"),), runnable=False),
    Command(("doctor",), "makineyi ölç, hiçbir şey yazma", read_only=True),
    Command(("inventory",), "devredilebilecek cihazlar ve host'a bedelleri", read_only=True),
    Command(("profiles",), "tanınan makineler", read_only=True),
    Command(("install",), "host tarafını kur", (
        opt("--check"),
        opt("--kvmfr-mb", metavar="KVMFR_MB"),
    )),
    Command(("uninstall",), "kurulanı geri al"),
    Command(("selftest",), "devri art arda N tur koş ve yargıla", (
        opt("--rounds", metavar="ROUNDS"),
        opt("--domain", metavar="DOMAIN"),
        opt("--compositor", metavar="COMPOSITOR"),
        opt("--poller", metavar="POLLER"),
        opt("--no-poller"),
        opt("--boot-timeout", metavar="BOOT_TIMEOUT"),
        opt("--shutdown-timeout", metavar="SHUTDOWN_TIMEOUT"),
        opt("--preflight"),
        opt("--yes"),
    )),
    Command(("guest",), "misafir tarafı — ortak seçenekler", (
        opt("--name", metavar="NAME"),
        opt("--disk", metavar="DISK"),
    ), runnable=False),
    Command(("guest", "build"), "Windows misafirini baştan sona kur", (
        opt("--win-iso", metavar="WIN_ISO"),
        opt("--virtio-iso", metavar="VIRTIO_ISO"),
        opt("--size", metavar="SIZE"),
        opt("--system-nvme", metavar="PCI"),
        opt("--adopt"),
        opt("--memory", metavar="MEMORY"),
        opt("--vcpu", metavar="VCPU"),
        opt("--locale", metavar="LOCALE"),
        opt("--timezone", metavar="TIMEZONE"),
        opt("--image-name", metavar="IMAGE_NAME"),
        opt("--hostname", metavar="HOSTNAME"),
        opt("--user", metavar="USER"),
        opt("--password", metavar="PASSWORD"),
        opt("--password-file", metavar="PASSWORD_FILE"),
        opt("--enter-seconds", metavar="ENTER_SECONDS"),
        opt("--timeout", metavar="TIMEOUT"),
        opt("--force"),
        opt("--setup"),
        opt("--confirm-wipe"),
        opt("--confirm-undefine"),
        opt("--gpu-name", metavar="GPU_NAME"),
        pair("--secure-boot"),
        pair("--host-smbios"),
        pair("--debloat"),
        pair("--disable-defender"),
    )),
    Command(("guest", "status"), "domain ve ajan durumu", read_only=True),
    Command(("guest", "secureboot"), "varstore'a Secure Boot anahtarlarını kur", (
        opt("--yes"),
    )),
    Command(("guest", "smbios"), "host'un SMBIOS kimliğini yaz / kaldır", (
        opt("--off"),
    )),
    Command(("guest", "screenshot"), "ekran görüntüsü al", (
        opt("--out", metavar="OUT"),
    )),
    Command(("guest", "debloat"), "son --debloat raporunu misafirden oku"),
    Command(("guest", "autologon"), "konsol oturumunu aç", (
        opt("--user", metavar="USER"),
        opt("--password", metavar="PASSWORD"),
        opt("--password-file", metavar="PASSWORD_FILE"),
    )),
    Command(("guest", "setup"), "misafir betiklerini sür (VDD, LG, ekran)", (
        opt("--gpu-name", metavar="GPU_NAME"),
        opt("--start"),
        opt("--timeout", metavar="TIMEOUT"),
        opt("--yes"),
    )),
    Command(("guest", "usb"), "koşan misafire USB aygıtı ödünç ver / geri al", (
        opt("--attach", metavar="VENDOR:PRODUCT"),
        opt("--detach", metavar="VENDOR:PRODUCT"),
    )),
    Command(("guest", "nvme"), "NVMe denetleyicisini ver / geri al", (
        opt("--attach", metavar="PCI"),
        opt("--detach", metavar="PCI"),
        opt("--confirm-unattended"),
    )),
    Command(("guest", "eject"), "kurulum ortamını çıkar", (
        opt("--all"),
        opt("--drives"),
    )),
    Command(("guest", "passthrough"), "kartı domain'e ver / geri al", (
        opt("--off"),
        opt("--profile", metavar="PROFILE"),
    )),
    Command(("guest", "clean"), "domain + disk + çalışma dizini sil", (
        opt("--confirm-undefine"),
    )),
)


def command(*path: str) -> Command:
    for c in COMMANDS:
        if c.path == path:
            return c
    raise KeyError(" ".join(path))


def runnable() -> list[Command]:
    return [c for c in COMMANDS if c.runnable]


def surface() -> dict[tuple[str, ...], frozenset[tuple[tuple[str, ...], bool]]]:
    """The table in the shape surface.live_surface() returns, for comparison."""
    return {
        c.path: frozenset((o.flags, o.takes_value) for o in c.options)
        for c in COMMANDS
    }
