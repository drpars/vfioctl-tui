"""Stand-in for vfioctl in the app test: echoes its arguments, prints, exits."""

import sys
import time

args = " ".join(sys.argv[1:])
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
