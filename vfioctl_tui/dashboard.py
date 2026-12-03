"""The summary above the menu: `doctor --json` (D2) and `guest status --json`
(D4) per domain. No Textual here.

Only contract fields decide anything; the check titles are shown as they are.
A check counts against the machine only when vfioctl says `blocking` -- the
contract's own field, not re-derived from severity and ok -- and an `ok: null`
is "not measured", never a failure.
"""

from __future__ import annotations

from rich.text import Text

HOLDER = {
    "host": "kart host'ta",
    "guest": "kart misafirde",
    "vfio-pci": "kart vfio-pci'de (bu misafir kapalı)",
}


def machine_lines(doctor: dict | None, error: str = "") -> Text:
    text = Text()
    if doctor is None:
        text.append(f"doctor okunamadı: {error}", style="red")
        return text
    gate = (doctor.get("gate") or {}).get("open")
    text.append("Kapı: ")
    text.append("açık" if gate else "KAPALI", style="green" if gate else "bold red")
    profile = doctor.get("profile")
    text.append(" · profil: " + (profile["name"] if profile else "yok"))
    config = doctor.get("config_ok")
    text.append(" · yapılandırma: ")
    text.append("sağlam" if config else "BOZUK", style="" if config else "bold red")
    blocking = [c for c in doctor.get("checks") or [] if c.get("blocking")]
    for c in blocking:
        text.append(f"\n  ✗ {c.get('title') or c.get('key')}", style="red")
    if blocking:
        text.append("\n  ayrıntı: Host kurulumu → Makineyi ölç (doctor)", style="dim")
    return text


def guest_line(status: dict | None, name: str, error: str = "") -> Text:
    text = Text(f"{name}: ", style="bold")
    if status is None:
        text.append(f"okunamadı — {error}", style="red")
        return text
    if not status.get("exists"):
        text.append("tanımsız", style="dim")
        return text
    state = status.get("state") or "?"
    text.append(state, style="green" if state == "running" else "")
    if state == "running":
        text.append(" · ajan " + ("cevap veriyor" if status.get("agent") else "cevapsız"))
    card = status.get("card")
    if card:
        text.append(" · " + HOLDER.get(card.get("holder"), f"kart: {card.get('holder')}"))
    nvme = status.get("nvme") or []
    if nvme:
        system = [n["address"] for n in nvme if n.get("system")]
        text.append(f" · NVMe {len(nvme)}" + (f" (sistem {system[0]})" if system else ""))
    usb = status.get("usb") or []
    if usb:
        text.append(" · USB " + ", ".join(usb))
    return text
