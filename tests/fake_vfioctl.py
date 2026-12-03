"""Stand-in for vfioctl in the app test: echoes its arguments, prints, exits.

The --json reads and `schema` answer with documents in vfioctl's contract
(docs/JSON.md, schema 1). Domain 'win-b' plays a running guest, every other
name a shut-off one.
"""

import json
import sys
import time
from pathlib import Path

args = " ".join(sys.argv[1:])
argv = sys.argv[1:]


def emit(command: str, **body) -> None:
    print(json.dumps({"schema": 1, "command": command, **body}, ensure_ascii=False))
    sys.exit(0)


def device(bus, ident, ids, title, verdict, driver, reasons=(), **extra):
    return {"bus": bus, "ident": ident, "ids": ids, "title": title,
            "driver": driver, "verdict": verdict, "reasons": list(reasons),
            "iommu_group": "14" if bus == "pci" else None, "note": None,
            "claimed_by": [], "lent_to": [], **extra}


NAME = argv[argv.index("--name") + 1] if "--name" in argv else "win11-test"
STATE = "running" if NAME == "win-b" else "shut off"
USB = [
    device("usb", "1-3", "0b05:19b6", "Sahte klavye", "warn", "usbhid",
           ["host'un girdi aygıtı"]),
    device("usb", "1-4", "8087:0032", "kablosuz (Bluetooth)", "warn", "btusb",
           ["tek Bluetooth"]),
    device("usb", "3-1", "046d:c547", "Sahte alıcı", "refuse", "usbhid",
           ["host'un tek işaretçisi"]),
    device("usb", "3-2", "1234:0001", "İkiz A", "candidate", "usb-storage"),
    device("usb", "3-3", "1234:0001", "İkiz B", "candidate", "usb-storage"),
]
IN_GUEST = {"8087:0032"} if STATE == "running" else set()
PCI = [
    device("pci", "0000:01:00.0", "10de:2520", "ekran kartı (VGA)", "candidate", "nvidia"),
    device("pci", "0000:02:00.0", "c0a9:540a", "NVMe depolama", "candidate", "nvme",
           ["disk: SAHTE P3 SN-1"]),
    device("pci", "0000:05:00.0", "1e0f:0033", "NVMe depolama", "refuse", "nvme",
           ["host'un sistem diski"]),
]

if argv == ["schema"]:
    print(Path(__file__).with_name("data").joinpath("schema.json")
          .read_text(encoding="utf-8"), end="")
    sys.exit(0)
if argv == ["doctor", "--json"]:
    emit("doctor", machine={"ram_mib": 27806, "cpus": 16}, profile=None,
         cards={"dgpu": None, "igpu": None}, gate={"open": False}, config_ok=True,
         guest_limits={"memory_mib": {"min": 4096, "max": 23710, "host_reserve": 4096},
                       "vcpu": {"min": 2, "max": 16, "step": 2, "max_refused": False}},
         checks=[{"key": "mux", "section": "gate", "severity": "hard", "ok": False,
                  "blocking": True, "title": "MUX doğru kipte", "detail": "sahte",
                  "remedy": None}])
if argv == ["inventory", "--json"]:
    emit("inventory", profile=None, bridges_omitted=0,
         guests={"known": True, "read": [], "unread": [], "detail": None},
         pci=PCI, usb=USB)
if argv[-2:] == ["status", "--json"]:
    nvme = ([{"address": "0000:03:00.0", "driver": "vfio-pci", "system": False,
              "record": None}] if NAME == "win-a" else [])
    emit("guest status", name=NAME, exists=True, state=STATE,
         agent=STATE == "running", card=None, nvme=nvme, usb=sorted(IN_GUEST))
if argv[-2:] == ["usb", "--json"]:
    count = {}
    for d in USB:
        count[d["ids"]] = count.get(d["ids"], 0) + 1
    emit("guest usb", name=NAME, state=STATE, missing_from_host=[],
         devices=[{**d, "in_guest": d["ids"] in IN_GUEST,
                   "ambiguous": count[d["ids"]] > 1} for d in USB])
if argv[:2] == ["guest", "images"] and "--json" in argv:
    time.sleep(0.2)
    emit("guest images", iso=argv[argv.index("--win-iso") + 1],
         member="sources/install.wim",
         images=[{"index": i, "name": n, "display_name": n, "edition_id": e}
                 for i, (n, e) in enumerate((("Windows 11 Home", "Core"),
                                             ("Windows 11 Pro", "Professional")), 1)])

print(f"fake vfioctl: {args}")
if sys.argv[1:2] == ["selftest"] and "--preflight" not in sys.argv \
        and "--yes" not in sys.argv:
    # core/selftest.py run(): the no-tty refusal, rc=2.
    print("Bu çağrının tty'si yok, yani düz VT sorusu sorulamıyor — ve cevabı "
          "varsayılmıyor.")
    print(f"5 devir turu kartı taşır. Bilerek isteniyorsa: vfioctl {args} --yes")
    sys.exit(2)
if "secureboot" in sys.argv and "--yes" not in sys.argv:
    # The shape of vfioctl's refusal without a tty (guest/build.py).
    print("UYARI: sahte BitLocker uyarısı")
    print(f"onay sorulacak bir terminal yok. Bilerek isteniyorsa: vfioctl {args} --yes")
    sys.exit(1)
if "setup" in sys.argv and "--start" in sys.argv and "--yes" not in sys.argv:
    # confirm_plain_vt's no-tty refusal (guest/build.py).
    print("'w' kartı istiyor (0000:01:00.0) ama bu çağrının tty'si yok, yani "
          "düz VT sorusu sorulamıyor.")
    print(f"Bilerek isteniyorsa: vfioctl {args} --yes")
    sys.exit(1)
if "build" in sys.argv and "--system-nvme" in sys.argv and "--adopt" not in sys.argv \
        and "--confirm-wipe" not in sys.argv:
    # system_nvme_target's no-tty refusal, wiping round (guest/build.py). On
    # stderr like vfioctl's die().
    print("sistem diski olacak: SAHTE DISK SN-123 (144d:a80a) @ 0000:03:00.0")
    print("  BU TUR O DİSKE KURAR: cevap dosyası DiskID 0'ı baştan bölümlüyor")
    print(f"HATA: onay sorulacak bir terminal yok. Bilerek isteniyorsa: "
          f"vfioctl {args} --confirm-wipe", file=sys.stderr)
    sys.exit(1)
if "build" in sys.argv and "--force" in sys.argv and "w-sys" in sys.argv \
        and "--confirm-undefine" not in sys.argv:
    # cmd_clean -> confirm_undefine, reached after the wipe gate: 'w-sys' plays
    # a defined domain whose system is on ANOTHER drive.
    print("'w-sys'in sistemi FİZİKSEL BİR DİSKTE: ESKI DISK SN-9 @ 0000:04:00.0")
    print(f"HATA: onay sorulacak bir terminal yok. Bilerek isteniyorsa: "
          f"vfioctl {args} --confirm-undefine", file=sys.stderr)
    sys.exit(1)
if "--password-file" in sys.argv:
    # Proves the file exists, and holds the password, while vfioctl runs.
    path = sys.argv[sys.argv.index("--password-file") + 1]
    with open(path, encoding="utf-8") as fh:
        print(f"password-file: {fh.read()}")
time.sleep(0.05)
print("ikinci satır")
sys.exit(3 if "fail" in sys.argv else 0)
