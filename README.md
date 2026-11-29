# vfioctl-tui

A terminal UI for [vfioctl](https://github.com/drpars/vfioctl). It does not
import vfioctl: it runs the installed `vfioctl` command as a child process,
shows the exact command line before anything runs, and streams the output
live.

**Status: F0 (skeleton).** Every vfioctl command is listed; only the flagless
read-only ones (`doctor`, `inventory`, `profiles`, `guest status`) run. Forms
for the rest, with two-step confirmation, come in F1.

## Run

```sh
python -m vfioctl_tui          # from a checkout
pip install . && vfioctl-tui   # or installed
```

Keys: `r` run · `s` stop (SIGTERM, again for SIGKILL) · `c` copy the command ·
`q` quit. The *Geçmiş* tab lists past runs; selecting one shows its output.

`VFIOCTL_TUI_VFIOCTL` overrides how vfioctl is called (default `vfioctl`),
e.g. `VFIOCTL_TUI_VFIOCTL="python3 ~/src/vfioctl/vfioctl"` for a checkout.

## Design rules

- **vfioctl stays the only authority.** Output is shown, not parsed; the TUI
  does not re-implement vfioctl's checks, it shows vfioctl's refusals.
- **No terminal for the child.** stdin is `/dev/null`. Every vfioctl
  confirmation has a flag, and without a tty vfioctl refuses and names it.
- **Completeness is tested, not promised.** `tests/test_completeness.py` walks
  the installed vfioctl's `--help` and compares every command and flag with
  `vfioctl_tui/spec.py`.
- **Passwords never go on the command line**; run history
  (`$XDG_STATE_HOME/vfioctl-tui`, mode 0700) masks `--password` anyway.

## Tests

```sh
python -m unittest -v
```

The completeness test is skipped (not passed) when vfioctl is not installed.

## License

MIT
