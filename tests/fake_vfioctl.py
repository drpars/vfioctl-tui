"""Stand-in for vfioctl in the app test: echoes its arguments, prints, exits."""

import sys
import time

args = " ".join(sys.argv[1:])
print(f"fake vfioctl: {args}")
time.sleep(0.05)
print("ikinci satır")
sys.exit(3 if "fail" in sys.argv else 0)
