"""vfioctl's machine-readable output: the only vfioctl output the TUI reads.

The contract is vfioctl's own (docs/JSON.md in its repo, schema 1): every
document is an object that starts with "schema" and "command"; stdout carries
JSON only, errors go to stderr; the exit code is the text mode's, so a closed
gate (`doctor` rc=1) still prints a full document. A new key does not bump the
schema, so unknown keys are ignored here; a changed meaning does, and a schema
this module was not written for is refused rather than half read.

Display fields (title, detail, remedy, reasons, note) are shown, never parsed.

Every call here starts vfioctl and waits for it (0.4-1.2 s measured,
2026-12-03; `guest images` ~7 s, it unpacks the ISO). Call them from a worker
thread, never from the event loop.
"""

from __future__ import annotations

import json
import subprocess

SCHEMA = 1


class ReadError(RuntimeError):
    """vfioctl gave no document this module can read. The message is for the
    user: vfioctl's stderr when it said something, otherwise what went wrong."""


def read(vfioctl: list[str], args: list[str], command: str,
         timeout: float = 60) -> dict:
    try:
        out = subprocess.run(vfioctl + args, capture_output=True, text=True,
                             timeout=timeout, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReadError(f"vfioctl {' '.join(args)}: {exc}") from exc
    try:
        doc = json.loads(out.stdout)
    except ValueError:
        said = out.stderr.strip() or out.stdout.strip()
        raise ReadError(f"vfioctl {' '.join(args)} (rc={out.returncode}): "
                        + (said.splitlines()[-1] if said else "çıktı yok")) from None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise ReadError(f"vfioctl {' '.join(args)}: sözleşme sürümü "
                        f"{doc.get('schema') if isinstance(doc, dict) else '?'}; "
                        f"bu TUI {SCHEMA}'i okur")
    if doc.get("command") != command:
        raise ReadError(f"vfioctl {' '.join(args)}: beklenen belge '{command}', "
                        f"gelen '{doc.get('command')}'")
    return doc


def schema(vfioctl: list[str]) -> dict:
    return read(vfioctl, ["schema"], "schema")


def doctor(vfioctl: list[str]) -> dict:
    return read(vfioctl, ["doctor", "--json"], "doctor")


def inventory(vfioctl: list[str]) -> dict:
    return read(vfioctl, ["inventory", "--json"], "inventory")


def status(vfioctl: list[str], name: str) -> dict:
    return read(vfioctl, ["guest", "--name", name, "status", "--json"], "guest status")


def usb(vfioctl: list[str], name: str) -> dict:
    return read(vfioctl, ["guest", "--name", name, "usb", "--json"], "guest usb")


def images(vfioctl: list[str], iso: str) -> dict:
    return read(vfioctl, ["guest", "images", "--win-iso", iso, "--json"],
                "guest images", timeout=120)
