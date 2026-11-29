"""Confirmations: vfioctl's own gates, and the ones the TUI has to add.

TWO-STEP CONFIRMATION, vfioctl's gates. Without a tty vfioctl never asks: it
prints its warning, then "Bilerek isteniyorsa: <the same command + flag>", and
exits non-zero. The TUI runs the command without the flag first, shows that
output in a dialog, and re-runs with the flag only after the user types EVET.
The user reads vfioctl's warning, not a TUI copy of it.

That is only safe if nothing happens before the refusal. Read from vfioctl's
source (88a4827, 2026-11-29), gate by gate:

  selftest --yes            core/selftest.py run(): its log is opened
                            (appended) first, then doctor gate + reads only.
                            Refusal measured through the TUI, 2026-11-29:
                            rc=2, dialog shows vfioctl's lines.
  guest setup --yes         guest/build.py confirm_plain_vt: before it the
                            round writes its setup log and mkdirs
                            <images>/<name>-unattend -- bookkeeping, no state
                            of the guest or the card changes.
  guest secureboot --yes    cmd_secureboot: domain state, tool and varstore
                            reads only.
  guest nvme --confirm-unattended
                            cmd_nvme: candidate / free checks, reads only.
  guest clean --confirm-undefine
                            cmd_clean: reads only -- but asked ONLY for a
                            domain on a system NVMe (see below).
  guest build --confirm-wipe
                            system_nvme_target, wiping round only (an
                            adopting round refuses the flag and asks nothing).
                            Before it cmd_build runs guard_resources
                            (/proc/meminfo), the SB tool lookup, --host-smbios's
                            `sudo cat` of serial + uuid (a read -- but an
                            askpass click, so a re-run asks for it again),
                            guard (virsh reads), tool lookups, ISO is_file,
                            guard_nvme_free (dumpxml reads), the doctor gate
                            and nvme_candidate / nvme_identity (sysfs reads;
                            core.doctor, core.inventory, core.probe and the
                            modules doctor imports have no write call -- only
                            pacman -Q, git -C, loginctl queries).
  guest build --confirm-undefine
                            --force over a domain whose system is on a drive,
                            via cmd_clean -> confirm_undefine. Between the wipe
                            gate and this one the round only reads the
                            password file. Skipped when the wipe gate already
                            showed the same drive (cmd_clean confirmed=...).
                            So one build can refuse twice: each EVET adds its
                            flag and the next refusal is read the same way.

GATES vfioctl DOES NOT HAVE. `guest clean` on a qcow2 domain and `uninstall`
delete at once, with no question at all, and `build --force` cleans the
existing domain first. The TUI asks before those itself (own_confirmation).
"""

from __future__ import annotations

import os
import sys

from . import spec

REFUSAL_MARK = "Bilerek isteniyorsa:"

# command path -> the flags that answer its vfioctl gates, in the order the
# round reaches them
GATES: dict[tuple[str, ...], tuple[str, ...]] = {
    ("selftest",): ("--yes",),
    ("guest", "setup"): ("--yes",),
    ("guest", "secureboot"): ("--yes",),
    ("guest", "nvme"): ("--confirm-unattended",),
    ("guest", "clean"): ("--confirm-undefine",),
    ("guest", "build"): ("--confirm-wipe", "--confirm-undefine"),
}

# Gates whose question is "is this a plain VT" rather than "do you mean it".
PLAIN_VT_GATES = {("selftest",), ("guest", "setup")}


def command_of(argv: list[str]) -> spec.Command | None:
    """The spec command an argv (without the vfioctl prefix) runs."""
    path: tuple[str, ...] = ()
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg.startswith("-"):
            # Skip the value of a flag that takes one, so a domain called
            # "setup" is never read as the subcommand.
            takes = any(arg in o.flags and o.takes_value
                        for o in spec.command(*path).options)
            i += 2 if takes and "=" not in arg else 1
            continue
        try:
            spec.command(*path, arg)
        except KeyError:
            return None
        path += (arg,)
        i += 1
    try:
        c = spec.command(*path)
    except KeyError:
        return None
    return c if c.runnable else None


def refusal(command: spec.Command | None, argv: list[str], rc: int | None,
            output: list[str]) -> str | None:
    """The flag to re-run with, if this run was a gate's refusal."""
    if command is None or rc in (None, 0):
        return None
    flags = [f for f in GATES.get(command.path, ()) if f not in argv]
    for line in output:
        if REFUSAL_MARK not in line:
            continue
        # vfioctl's hint is the same command plus the flag, appended last.
        hint = line.split(REFUSAL_MARK, 1)[1].split()
        for flag in flags:
            if hint and hint[-1] == flag:
                return flag
    return None


def in_session_terminal() -> bool | None:
    """True: the TUI runs in a terminal inside the graphics session. None: its
    terminal is unreadable. vfioctl's own rule (core/selftest.py run(),
    guest/build.py confirm_plain_vt): /dev/pts and no SSH_CONNECTION. This is
    not vfioctl's check -- its stdin is /dev/null and always refuses -- the
    TUI reads its own terminal only to keep card steps out of the session
    (flows.py, user decision 2026-11-29)."""
    try:
        name = os.ttyname(sys.stdin.fileno())
    except OSError:
        return None
    return name.startswith("/dev/pts/") and not os.environ.get("SSH_CONNECTION")


def own_tty() -> str:
    """Where the TUI itself runs, for the plain-VT dialog."""
    try:
        name = os.ttyname(sys.stdin.fileno())
    except OSError:
        return "TUI'nin terminali okunamadı — düz VT olup olmadığı bilinmiyor."
    if in_session_terminal():
        return (f"TUI {name} üzerinde: grafik oturumunun içindeki bir terminal.")
    if os.environ.get("SSH_CONNECTION"):
        return f"TUI {name} üzerinde, SSH ile: grafik oturumunun dışında."
    return f"TUI {name} üzerinde: grafik oturumunun dışında."


def own_confirmation(argv: list[str]) -> str | None:
    """A warning to confirm for commands that delete with no gate of their own."""
    command = command_of(argv)
    if command is None:
        return None
    name = None
    if "--name" in argv:
        i = argv.index("--name")
        name = argv[i + 1] if i + 1 < len(argv) else None
    who = f"'{name}'" if name else "vfioctl'in varsayılan misafiri"
    if command.path == ("guest", "clean"):
        return (f"{who}: domain tanımı, disk imajı ve çalışma dizini silinecek. "
                "vfioctl bunu qcow2 misafirlerde SORMADAN yapar; geri alınmaz.")
    if command.path == ("uninstall",):
        return ("`vfioctl install`'ın yazdığı dosyalar kaldırılacak (yüklü "
                "modüllere dokunulmaz; kartı bir sonraki boot geri verir). "
                "vfioctl onay sormaz.")
    if command.path == ("guest", "build") and "--force" in argv:
        return (f"--force: {who} zaten tanımlıysa önce `guest clean` ile "
                "silinir, sonra baştan kurulur.")
    return None
