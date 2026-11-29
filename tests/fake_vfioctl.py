"""Stand-in for vfioctl in the app test: echoes its arguments, prints, exits."""

import sys
import time

args = " ".join(sys.argv[1:])
print(f"fake vfioctl: {args}")
if "--password-file" in sys.argv:
    # Proves the file exists, and holds the password, while vfioctl runs.
    path = sys.argv[sys.argv.index("--password-file") + 1]
    with open(path, encoding="utf-8") as fh:
        print(f"password-file: {fh.read()}")
time.sleep(0.05)
print("ikinci satır")
sys.exit(3 if "fail" in sys.argv else 0)
