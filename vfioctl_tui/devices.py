"""Pick lists for lending devices: one row per device, Enter runs its action.

No Textual here, so the rules are testable on their own. Every field read is
in vfioctl's contract (docs/JSON.md); display fields (title, reasons, note)
are shown, never decided on.

USB -- `guest usb --json` (D7). The rule is the contract's own sentence:
  in_guest                                   -> --detach <ids>
  else verdict != refuse and not ambiguous   -> --attach <ids>
  else not selectable, with the reason.
`usb` lends only to a RUNNING guest and persists nothing (vfioctl cmd_usb), so
for any other state every row is read-only. libvirt records the vendor:product
pair, not the port: two rows with the same ids are both "in the guest" once
one is, and `--attach` refuses a pair the host has twice (`ambiguous`).
A pair the guest holds but the host no longer has (`missing_from_host`, pulled
out while lent) gets a row of its own that only detaches.

NVMe -- `inventory --json` (D3) for the candidates, `guest status --json` (D4)
for what the domain holds. `nvme` edits only a SHUT-OFF domain (cmd_nvme), so
for any other state every row is read-only.
  status.nvme[] row               -> --detach <address>; its system disk not
                                     (the domain boots from it).
  inventory PCI row, driver nvme  -> --attach <address> unless refuse.
"An NVMe controller" is read from `driver == "nvme"`: the contract has no
device class, and title is display text. A controller with no driver bound
(or vfio-pci, held by another guest) is therefore not offered here; the
Komutlar form takes any address, and vfioctl's own gate answers for it.
"""

from __future__ import annotations

from dataclasses import dataclass

MARK = {"candidate": "✓", "warn": "!", "refuse": "✗"}


@dataclass(frozen=True)
class Row:
    label: str
    flag: str | None      # --attach / --detach; None: not selectable
    value: str = ""       # what the flag takes (vendor:product, PCI address)
    why: str = ""         # shown under the row: cost, or why it cannot be picked

    @property
    def selectable(self) -> bool:
        return self.flag is not None


def _reasons(d: dict) -> str:
    out = list(d.get("reasons") or [])
    if d.get("note"):
        out.append(d["note"])
    return " · ".join(out)


def usb_rows(doc: dict) -> tuple[list[Row], str]:
    """(rows, the line above the list)."""
    state = doc.get("state")
    running = state == "running"
    rows: list[Row] = []
    for d in doc.get("devices") or []:
        mark = MARK.get(d.get("verdict"), "?")
        label = f"{mark} {d['ids']}  {d.get('title') or ''}  [{d.get('ident')}]"
        why = _reasons(d)
        if d.get("in_guest"):
            rows.append(Row("◆ misafirde — " + label, "--detach" if running else None,
                            d["ids"], why))
        elif d.get("verdict") == "refuse":
            rows.append(Row(label, None, d["ids"], "devredilemez: " + why))
        elif d.get("ambiguous"):
            rows.append(Row(label, None, d["ids"],
                            "aynı vendor:product host'ta birden çok — vfioctl "
                            "reddeder. " + why))
        else:
            rows.append(Row(label, "--attach" if running else None, d["ids"], why))
    for ids in doc.get("missing_from_host") or []:
        rows.append(Row(f"◆ misafirde — {ids}  (host'ta artık yok)",
                        "--detach" if running else None, ids,
                        "ödünçteyken çıkarılmış"))
    if running:
        head = (f"{doc.get('name')}: koşuyor. Enter: host'taki aygıtı misafire "
                "ver, misafirdekini (◆) geri al. Windows aygıtı tanıyana kadar "
                "(≤60 sn) koşu sürer.")
    else:
        head = (f"{doc.get('name')}: {state or 'tanımsız'} — USB yalnız koşan "
                "misafire ödünç verilir; liste salt okunur.")
    return rows, head


def nvme_rows(inventory: dict, status: dict) -> tuple[list[Row], str]:
    state = status.get("state")
    off = state == "shut off"
    rows: list[Row] = []
    held = {n["address"] for n in status.get("nvme") or []}
    for n in status.get("nvme") or []:
        label = f"◆ misafirde — {n['address']}  ({n.get('driver') or '?'})"
        if n.get("system"):
            rows.append(Row(label + "  sistem diski", None, n["address"],
                            "domain bu diskten açılıyor — geri alınmaz"))
        else:
            rows.append(Row(label, "--detach" if off else None, n["address"]))
    for d in inventory.get("pci") or []:
        if d.get("driver") != "nvme" or d["ident"] in held:
            continue
        mark = MARK.get(d.get("verdict"), "?")
        label = f"{mark} {d['ident']}  {d.get('title') or ''}"
        why = _reasons(d)
        others = sorted(set(d.get("claimed_by") or []) | set(d.get("lent_to") or []))
        if others:
            why = (why + " · " if why else "") + "tanımında: " + ", ".join(others)
        if d.get("verdict") == "refuse":
            rows.append(Row(label, None, d["ident"], "devredilemez: " + why))
        else:
            rows.append(Row(label, "--attach" if off else None, d["ident"], why))
    if off:
        head = (f"{status.get('name')}: kapalı. Enter: denetleyiciyi tanıma "
                "ekle (✓/!), misafirdekini (◆) çıkar.")
    else:
        head = (f"{status.get('name')}: {state or 'tanımsız'} — NVMe yalnız "
                "kapalı misafirin tanımına eklenir/çıkarılır; liste salt okunur.")
    return rows, head


def nvme_choices(inventory: dict) -> tuple[list[tuple[str, str]], list[str]]:
    """For the wizard's --system-nvme: (selectable (label, address), refused
    lines). Same reading as nvme_rows, without a domain."""
    picks: list[tuple[str, str]] = []
    refused: list[str] = []
    for d in inventory.get("pci") or []:
        if d.get("driver") != "nvme":
            continue
        line = f"{MARK.get(d.get('verdict'), '?')} {d['ident']}  {_reasons(d)}"
        if d.get("verdict") == "refuse":
            refused.append(line)
        else:
            picks.append((line, d["ident"]))
    return picks, refused
