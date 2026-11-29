"""Stand-in for vfioctl in the app test: echoes its arguments, prints, exits."""

import sys
import time

args = " ".join(sys.argv[1:])
print(f"fake vfioctl: {args}")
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
if "--password-file" in sys.argv:
    # Proves the file exists, and holds the password, while vfioctl runs.
    path = sys.argv[sys.argv.index("--password-file") + 1]
    with open(path, encoding="utf-8") as fh:
        print(f"password-file: {fh.read()}")
time.sleep(0.05)
print("ikinci satır")
sys.exit(3 if "fail" in sys.argv else 0)
