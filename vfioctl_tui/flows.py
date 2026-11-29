"""Flows: vfioctl commands in a row, and picking one up where it stopped.

A flow is a list of steps, each one vfioctl command. A step that fails, or a
gate the user does not confirm, stops the flow; the next step runs only after
the previous one returned 0. Every step goes through the app's one run path
(request_run), so each still shows its command, lands in history and meets
vfioctl's gates the usual way.

WHAT THE FLOWS ARE, read from vfioctl (88a4827, 2026-11-29):

  Kabul testi     selftest --preflight, then selftest. The preflight is a read
                  (core/selftest.py run(): preflight_only returns before the
                  plain-VT question); the rounds move the card.
  Kartlı oturum   guest passthrough (edits a SHUT-OFF domain's XML only --
                  cmd_passthrough refuses any other state), selftest
                  --preflight (its gate_decision reads that domain), guest
                  setup --start (the start; libvirt's hook moves the card).

The plan had a first step "shut the guest down" with `virsh shutdown`. It is
not here: vfioctl has no such command, passthrough already refuses a running
domain with its own words, and shutting Windows down is the user's act.

CARD STEPS DO NOT RUN FROM A TERMINAL INSIDE THE GRAPHICS SESSION (user
decision, 2026-11-29). The failure these steps hunt kills the session, and a
terminal window dies with it -- taking the output that would explain why. So
before a card step the TUI reads its own terminal; inside the session it saves
the flow and points to a plain VT, where the TUI opened there resumes from the
same step. "Inside the session" is vfioctl's own rule, read in
gates.in_session_terminal. The TUI reads it only to redirect; consent on the
VT is still vfioctl's gate plus EVET.

State lives next to the history ($XDG_STATE_HOME/vfioctl-tui/flow.json, 0600):
the flow, the domain, the form values and the step to run next. It is written
before each step runs, so any stop -- failure, refusal, Vazgeç, a dead session
-- leaves it pointing at the step that did not finish.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from . import form, spec

Values = dict[str, str | bool]
Tail = Callable[[str, Values], list[str]]

SELFTEST_DOMAIN = "selftest:--domain"


@dataclass(frozen=True)
class Step:
    label: str
    tail: Tail          # (domain, values) -> vfioctl arguments, no prefix
    card: bool = False  # moves the card: plain VT only


@dataclass(frozen=True)
class Flow:
    id: str
    label: str
    intro: str
    steps: tuple[Step, ...]
    # The command whose form supplies the values (options of the main step);
    # None: the domain is all the flow needs.
    form_path: tuple[str, ...] | None = None


def _selftest(domain: str, values: Values) -> list[str]:
    v = dict(values)
    v[SELFTEST_DOMAIN] = domain
    return form.build_argv(spec.command("selftest"), v, None)


def _preflight(domain: str, values: Values) -> list[str]:
    argv = _selftest(domain, values)
    return argv if "--preflight" in argv else argv + ["--preflight"]


def _rounds(domain: str, values: Values) -> list[str]:
    # A --preflight ticked in the form would make the rounds a second read.
    return [a for a in _selftest(domain, values) if a != "--preflight"]


ACCEPTANCE = Flow(
    "acceptance", "Kabul testi",
    "Önce yalnız okuma (preflight: devir şu an geçer miydi), sonra kartı "
    "art arda taşıyan turlar. Turlar düz VT'den koşar.",
    (Step("Ön denetim (selftest --preflight)", _preflight),
     Step("Devir turları (selftest)", _rounds, card=True)),
    form_path=("selftest",),
)

CARD_SESSION = Flow(
    "card-session", "Kartlı oturum",
    "Kartı kapalı misafirin tanımına ekler, devrin geçip geçmeyeceğini okur, "
    "misafiri kartla başlatıp misafir betiklerini sürer. Misafir kapalı "
    "olmalı; başlatma düz VT'den koşar.",
    (Step("Kartı tanıma ekle (guest passthrough)",
          lambda d, v: ["guest", "--name", d, "passthrough"]),
     Step("Ön denetim (selftest --preflight)",
          lambda d, v: ["selftest", "--domain", d, "--preflight"]),
     Step("Kartla başlat (guest setup --start)",
          lambda d, v: ["guest", "--name", d, "setup", "--start"], card=True)),
)

FLOWS: dict[str, Flow] = {f.id: f for f in (ACCEPTANCE, CARD_SESSION)}


REDIRECT = ("Bu adım kartı taşır ve TUI grafik oturumunun içindeki bir "
            "terminalde koşuyor: devir sırasında oturum ölürse bu pencere ve "
            "adımın çıktısı da onunla gider.\n\n"
            "Ctrl+Alt+F3 ile düz bir VT'ye geçin, giriş yapın, `vfioctl-tui` "
            "açın: Menü'nün başındaki \"Kaldığı yerden sür\" bu adımdan devam "
            "eder.")

# The same, for a card step run outside a flow (Komutlar, Kartla başlat):
# vfioctl refused at its plain-VT gate and nothing was saved to resume.
REDIRECT_PLAIN = ("Bu terminalden onaylanmaz. Ctrl+Alt+F3 ile düz bir VT'ye "
                  "geçin, orada `vfioctl-tui` açıp aynı işi seçin.")


@dataclass
class FlowState:
    flow: str
    domain: str
    values: Values = field(default_factory=dict)
    step: int = 0
    saved: str = ""

    @property
    def definition(self) -> Flow:
        return FLOWS[self.flow]

    def describe(self) -> str:
        flow = self.definition
        step = flow.steps[self.step]
        return (f"{flow.label} — {self.domain}, adım {self.step + 1}/"
                f"{len(flow.steps)}: {step.label}")


class FlowStore:
    def __init__(self, root: Path):
        self.path = root / "flow.json"

    def load(self) -> FlowState | None:
        """None when there is no flow, or the file is not one this TUI wrote
        (unknown flow, step out of range): a stale file is not resumed."""
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            state = FlowState(**data)
            if not 0 <= state.step < len(state.definition.steps):
                return None
        except (OSError, ValueError, TypeError, KeyError):
            return None
        return state

    def save(self, state: FlowState) -> None:
        state.saved = datetime.now().isoformat(timespec="seconds")
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(asdict(state), fh, ensure_ascii=False)
        os.replace(tmp, self.path)

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
