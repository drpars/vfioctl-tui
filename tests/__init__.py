"""Every test sees the same command table: the snapshot of `vfioctl schema` in
tests/data/schema.json. The app loads the table again at start from whatever
vfioctl it runs -- in the app tests, fake_vfioctl.py, which prints the same
snapshot. test_completeness keeps the snapshot equal to the installed vfioctl.
"""

import json
from pathlib import Path

from vfioctl_tui import spec

SCHEMA = Path(__file__).with_name("data") / "schema.json"

spec.use(json.loads(SCHEMA.read_text(encoding="utf-8")))
