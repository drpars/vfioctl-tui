# vfioctl-tui

A terminal UI for [vfioctl](https://github.com/drpars/vfioctl). It does not
import vfioctl: it runs the installed `vfioctl` command as a child process,
shows the exact command line before anything runs, and streams the output
live.

**Status: F4 + vfioctl's JSON.** The *Menü* tab opens with a summary
(`doctor --json`: gate, profile, `qemu.conf`; `guest status --json` per
domain: state, agent, who holds the card) and has the tasks: *Windows kur*
(qcow2 image, NVMe drive, or adopting Windows already on a drive), *Misafiri
yönet*, *Cihazı misafire ver / geri al* (USB and NVMe as one pick list each,
the card), *Host kurulumu*, and two flows: *Kartlı oturum* (card into the
domain → preflight → start with the card) and *Kabul testi* (preflight →
handover rounds). The *Komutlar* tab has every vfioctl command with a form
for every flag, built at start from `vfioctl schema`; the help line beside
each flag is vfioctl's own.

**Requires vfioctl r118 or later** (`vfioctl schema` and the `--json`
reads; contract: `docs/JSON.md` in vfioctl's repo).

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
  does not re-implement vfioctl's checks, it shows vfioctl's refusals. What
  it reads is vfioctl's JSON (`vfioctl_tui/vfjson.py`) — the command table,
  the summary, the pick lists (vCPU steps and memory range, NVMe
  controllers, USB devices, Windows editions in the ISO). Every pick list
  ends in *Başka…*: a list never blocks a value vfioctl would take. The one
  text still read is a gate's refusal hint, below.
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
- **Completeness is built in, and what is hand-written is tested.** Forms come
  from `vfioctl schema`, the same argparse objects that parse vfioctl's
  command line, so a new flag is in the form at the next start.
  `tests/test_completeness.py` checks that every flag the TUI names by hand
  (wizard, menu actions, flows, gates) exists, and that the snapshot the
  tests run on (`tests/data/schema.json`) is the installed vfioctl's.
- **Passwords never go on the command line**; run history
  (`$XDG_STATE_HOME/vfioctl-tui`, mode 0700) masks `--password` anyway.

## Tests

```sh
python -m unittest -v
```

The tests run against `tests/fake_vfioctl.py`, which answers the JSON reads
in vfioctl's contract. The installed-vfioctl half of the completeness test is
skipped (not passed) when vfioctl is not installed; when vfioctl changes, it
fails until `vfioctl schema > tests/data/schema.json` is re-run.

## License

MIT
