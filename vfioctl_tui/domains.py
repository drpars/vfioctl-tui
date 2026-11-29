"""libvirt domain names, for pickers.

Read from `virsh list --all --name` on the URI vfioctl itself uses
(guest/build.py and core/domains.py: qemu:///system) -- libvirt's public
surface, so no vfioctl change is needed. An empty list on failure: the picker
then falls back to typing a name, and vfioctl answers for it.
"""

from __future__ import annotations

import subprocess

URI = "qemu:///system"


def list_domains() -> list[str]:
    try:
        out = subprocess.run(["virsh", "-c", URI, "list", "--all", "--name"],
                             capture_output=True, text=True, timeout=10,
                             stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return []
    if out.returncode != 0:
        return []
    return sorted(n.strip() for n in out.stdout.splitlines() if n.strip())
