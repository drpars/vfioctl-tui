# vfioctl-tui

A terminal UI for [vfioctl](https://github.com/drpars/vfioctl). It does not
import vfioctl: it runs the installed `vfioctl` command as a child process,
shows the exact command line before anything runs, and streams the output
live.

**Status: F4.** The *Menü* tab has the tasks: *Windows kur* (qcow2 image,
NVMe drive, or adopting Windows already on a drive), *Misafiri yönet*,
*Cihazı misafire ver / geri al* (USB, NVMe, card), *Host kurulumu*, and two
flows: *Kartlı oturum* (card into the domain → preflight → start with the
card) and *Kabul testi* (preflight → handover rounds). The *Komutlar* tab has
every vfioctl command with a form for every flag, generated from
`vfioctl_tui/spec.py`; the help line beside each flag is vfioctl's own
`--help`.

## Run

```sh
python -m vfioctl_tui          # from a checkout
pip install . && vfioctl-tui   # or installed
```

Keys in *Komutlar*: `Enter` open the form · `r` run a flagless read-only
command as is · `c` copy the command. In a form: `ctrl+r` run · `Esc` back.
Anywhere on the main screen: `s` stop (SIGTERM, again for SIGKILL) · `q` quit.
The *Geçmiş* tab lists past runs; selecting one shows its output.

`VFIOCTL_TUI_VFIOCTL` overrides how vfioctl is called (default `vfioctl`),
e.g. `VFIOCTL_TUI_VFIOCTL="python3 ~/src/vfioctl/vfioctl"` for a checkout.

## Design rules

- **vfioctl stays the only authority.** Output is shown, not parsed; the TUI
  does not re-implement vfioctl's checks, it shows vfioctl's refusals.
- **No terminal for the child.** stdin is `/dev/null`. Every vfioctl
  confirmation has a flag, and without a tty vfioctl refuses and names it.
- **Two-step confirmation.** A command is run without its confirmation flag
  first; when vfioctl refuses at a gate, its own output is shown and typing
  `EVET` re-runs it with the flag. `vfioctl_tui/gates.py` lists, per gate,
  what was read in vfioctl's source about what happens before the refusal.
- **The TUI asks where vfioctl does not.** `guest clean` on a qcow2 guest,
  `uninstall` and `guest build --force` delete without a question in vfioctl;
  the TUI asks for `EVET` before running them.
- **Card steps run from a plain VT only.** The steps that move the card
  (`selftest` rounds, `guest setup --start`) hunt a failure that kills the
  graphics session, and a terminal window inside it dies with it. Opened in
  such a terminal (`/dev/pts`, no `SSH_CONNECTION` — vfioctl's own rule), the
  TUI does not offer them: a flow is saved and the TUI opened on a VT
  (Ctrl+Alt+F3) resumes it from *Kaldığı yerden sür*
  (`$XDG_STATE_HOME/vfioctl-tui/flow.json`). An explicit `--yes` typed into a
  *Komutlar* form is still honoured: that is the expert's own call.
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
