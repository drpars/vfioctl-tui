"""The "Windows kur" wizard as a Textual screen.

One page per wizard.Step, then a summary page with the exact command line.
The preview at the bottom follows every keystroke, so the user always sees
what will run. The screen does not run anything itself: it dismisses with
(values, password) and the app runs it, so the run lands in the same panel
and history as every other command.

Pick lists (wizard.py says which) are read before the screen opens
(read_choices, in the app's worker) except the Windows editions, which depend
on the ISO and are read when one is picked. Every pick list ends in "Başka…",
which opens a text field: a list that is wrong or incomplete never blocks.
"""

from __future__ import annotations

import shlex
import subprocess
from dataclasses import dataclass, field as dc_field
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import (
    Button, Checkbox, ContentSwitcher, Footer, Header, Input, Label, Select,
    Static,
)

from . import devices, vfjson, wizard

OTHER = "__other__"
PASSWORD_FILE_SHOWN = "<maskeli parola dosyası>"


@dataclass
class Choices:
    """What vfioctl's JSON said, for the pick lists. None: not read."""
    limits: dict | None = None                      # doctor guest_limits
    nvme: list[tuple[str, str]] | None = None       # (label, address)
    nvme_refused: list[str] = dc_field(default_factory=list)
    errors: list[str] = dc_field(default_factory=list)

    def vcpu_options(self) -> list[tuple[str, str]] | None:
        v = (self.limits or {}).get("vcpu")
        if not v or not v.get("max"):
            return None
        return [(str(n), str(n))
                for n in range(v.get("min") or 2, v["max"] + 1, v.get("step") or 2)]


def read_choices(vfioctl: list[str], mode: wizard.Mode) -> Choices:
    """Blocking: run it in a worker thread."""
    out = Choices()
    try:
        out.limits = vfjson.doctor(vfioctl).get("guest_limits")
    except vfjson.ReadError as exc:
        out.errors.append(str(exc))
    if "--system-nvme" in wizard.stepped_keys(mode):
        try:
            out.nvme, out.nvme_refused = devices.nvme_choices(vfjson.inventory(vfioctl))
        except vfjson.ReadError as exc:
            out.errors.append(str(exc))
    return out


def download_dir() -> Path:
    try:
        out = subprocess.run(["xdg-user-dir", "DOWNLOAD"], capture_output=True,
                             text=True, timeout=5, stdin=subprocess.DEVNULL)
        if out.returncode == 0 and out.stdout.strip():
            return Path(out.stdout.strip())
    except (OSError, subprocess.TimeoutExpired):
        pass
    return Path.home() / "Downloads"


def find_isos(directory: Path | None = None) -> list[Path]:
    """*.iso files the user can pick from. A convenience list, not a rule:
    'Otomatik' leaves the choice to vfioctl, 'Başka yol' takes any path."""
    directory = directory or download_dir()
    try:
        return sorted(p for p in directory.iterdir()
                      if p.is_file() and p.suffix.lower() == ".iso")
    except OSError:
        return []


class WizardScreen(Screen):
    CSS = """
    WizardScreen { overflow-y: hidden; }
    WizardScreen #pages { height: 1fr; }
    WizardScreen #step-title { padding: 0 1; text-style: bold; background: $boost; width: 100%; }
    WizardScreen .field { height: auto; padding: 0 1 1 1; }
    WizardScreen .field Label { text-style: bold; }
    WizardScreen .help { color: $text-muted; }
    WizardScreen #wizard-preview { height: auto; padding: 0 1; background: $boost; }
    WizardScreen #wizard-problems { height: auto; padding: 0 1; color: $warning; }
    WizardScreen #buttons { height: auto; padding: 0 1; }
    WizardScreen #buttons Button { margin-right: 2; }
    WizardScreen .hidden { display: none; }
    WizardScreen #summary-text { padding: 1; }
    """
    BINDINGS = [
        Binding("escape", "cancel", "Vazgeç"),
        Binding("ctrl+n", "next", "İleri"),
        Binding("ctrl+p", "back", "Geri"),
    ]

    def __init__(self, vfioctl: list[str], isos: list[Path] | None = None,
                 mode: wizard.Mode = wizard.QCOW2, choices: Choices | None = None):
        super().__init__()
        self.vfioctl = vfioctl
        self.mode = mode
        self.isos = find_isos() if isos is None else isos
        self.choices = choices or Choices()
        self.steps = wizard.all_steps(mode)
        self.values = wizard.initial_values(mode)
        self.index = 0
        self.pick_options: dict[str, list[tuple[str, str]] | None] = {
            "--vcpu": self.choices.vcpu_options(),
            "--system-nvme": self.choices.nvme,
            # Until an ISO is picked, the one edition the wizard would send.
            "--image-name": [(str(wizard.IMAGE_NAME.initial),
                              str(wizard.IMAGE_NAME.initial))],
        }

    # -- layout -----------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(id="step-title")
        with ContentSwitcher(initial="step-0", id="pages"):
            for i, step in enumerate(self.steps):
                with VerticalScroll(id=f"step-{i}"):
                    if step.title == "Gelişmiş":
                        yield Static(Text(
                            "Sihirbazın sormadığı her bayrak burada. Boş alan "
                            "hiçbir şey göndermez; vfioctl kendi varsayılanını "
                            "kullanır.", style="dim"), classes="field")
                    for field in step.fields:
                        yield from self.field_widgets(field)
            with VerticalScroll(id="step-summary"):
                yield Static(id="summary-text")
        yield Static(id="wizard-problems")
        yield Static(id="wizard-preview")
        with Horizontal(id="buttons"):
            yield Button("◀ Geri", id="back")
            yield Button("İleri ▶", id="next", variant="primary")
            yield Button("Koştur", id="run", variant="success", classes="hidden")
            yield Button("Vazgeç", id="cancel", variant="error")
        yield Footer()

    def field_widgets(self, field: wizard.Field) -> ComposeResult:
        with Vertical(classes="field"):
            if field.kind == "switch":
                yield Checkbox(field.label, value=bool(field.initial),
                               id=field.widget_id)
            else:
                yield Label(field.label)
                if field.kind == "iso":
                    options = [("Otomatik — vfioctl arar", "")]
                    options += [(p.name, str(p)) for p in self.isos]
                    options.append(("Başka yol…", OTHER))
                    yield Select(options, value="", allow_blank=False,
                                 id=field.widget_id)
                    yield Input(placeholder="/yol/windows.iso",
                                id=field.widget_id + "-path", classes="hidden")
                elif field.kind == "pair":
                    yield Select([("vfioctl varsayılanı", ""),
                                  (f"açık ({field.flags[0]})", "on"),
                                  (f"kapalı ({field.flags[1]})", "off")],
                                 value="", allow_blank=False, id=field.widget_id)
                elif field.kind == "pick" and self.pick_options.get(field.key) is not None:
                    yield from self.pick_widgets(field)
                else:
                    yield Input(value=str(field.initial),
                                password=field.kind == "secret",
                                type="integer" if field.kind == "int"
                                or field.key == "--vcpu" else "text",
                                id=field.widget_id)
            yield Static(self.help_for(field), classes="help",
                         id=field.widget_id + "-help")

    def pick_widgets(self, field: wizard.Field) -> ComposeResult:
        options = list(self.pick_options[field.key] or [])
        values = [v for _, v in options]
        initial = str(field.initial)
        if not initial:
            # Nothing is picked for the user: for --system-nvme the pick is
            # the drive a wiping round erases (seen in the real list,
            # 2026-12-03: one candidate, it came up selected). Empty stays
            # empty, so the field is still "missing" until chosen.
            options.insert(0, ("— seçin —", ""))
            value, typed = "", ""
        elif initial in values:
            value, typed = initial, ""
        elif field.key == "--vcpu" and values:
            # The machine has fewer CPUs than the pre-filled 8: its largest.
            value, typed = values[-1], ""
            self.values[field.key] = value
        else:
            value, typed = OTHER, initial
        yield Select(options + [("Başka…", OTHER)], value=value,
                     allow_blank=False, id=field.widget_id)
        yield Input(value=typed, id=field.widget_id + "-other",
                    classes="" if value == OTHER else "hidden")

    def help_for(self, field: wizard.Field) -> str:
        if field.key == "--memory":
            rng = (self.choices.limits or {}).get("memory_mib")
            if rng:
                return (f"Aralık {rng['min']}–{rng['max']} MiB (vfioctl doctor: "
                        f"host'a {rng.get('host_reserve', '?')} MiB kalır).")
            return "Aralık okunamadı: vfioctl kendi sınırıyla reddeder."
        if field.key == "--vcpu":
            v = (self.choices.limits or {}).get("vcpu")
            if v:
                return (f"Çift sayı, {v['min']}–{v['max']} (makinedeki işlemci "
                        "sayısı; üstü vfioctl'de uyarır, reddetmez).")
            return "Çift sayı, en az 2."
        if field.key == "--system-nvme" and self.choices.nvme_refused:
            return (field.help + "\nListede yok, vfioctl reddeder:\n  "
                    + "\n  ".join(self.choices.nvme_refused))
        return field.help

    def on_mount(self) -> None:
        self.show_step()
        if self.choices.errors:
            self.notify("Liste okunamadı, alan elle yazılır: "
                        + "; ".join(self.choices.errors), severity="warning")

    # -- state ------------------------------------------------------------

    def field_by_id(self, widget_id: str) -> wizard.Field | None:
        for f in wizard.all_fields(self.mode):
            if widget_id in (f.widget_id, f.widget_id + "-path",
                             f.widget_id + "-other"):
                return f
        return None

    def has_select(self, field: wizard.Field) -> bool:
        return bool(self.query(f"Select#{field.widget_id}"))

    def on_input_changed(self, event: Input.Changed) -> None:
        field = self.field_by_id(event.input.id or "")
        if field is None:
            return
        if field.kind in ("iso", "pick") and self.has_select(field):
            if self.query_one(f"#{field.widget_id}", Select).value == OTHER:
                self.values[field.key] = event.value
        else:
            self.values[field.key] = event.value
        self.refresh_preview()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        field = self.field_by_id(event.input.id or "")
        if field is not None and field.kind == "iso" and event.value.strip():
            self.read_images(event.value.strip())

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        field = self.field_by_id(event.checkbox.id or "")
        if field is not None:
            self.values[field.key] = event.value
            self.refresh_preview()

    def on_select_changed(self, event: Select.Changed) -> None:
        field = self.field_by_id(event.select.id or "")
        if field is None:
            return
        value = "" if event.value is Select.BLANK else str(event.value)
        if field.kind in ("iso", "pick"):
            suffix = "-path" if field.kind == "iso" else "-other"
            typed = self.query_one(f"#{field.widget_id}{suffix}", Input)
            typed.set_class(value != OTHER, "hidden")
            if value == OTHER:
                self.values[field.key] = typed.value
                typed.focus()
            else:
                self.values[field.key] = value
                if field.kind == "iso" and value:
                    self.read_images(value)
        else:
            self.values[field.key] = value
        self.refresh_preview()

    # -- Windows editions from the ISO (D5) -------------------------------

    @work(thread=True, exclusive=True, group="images")
    def read_images(self, iso: str) -> None:
        if wizard.IMAGE_NAME.key not in wizard.stepped_keys(self.mode):
            return
        self.app.call_from_thread(self.set_help, wizard.IMAGE_NAME,
                                  "ISO'daki sürümler okunuyor (vfioctl guest images)…")
        try:
            names = [i["name"] for i in vfjson.images(self.vfioctl, iso).get("images", [])]
        except vfjson.ReadError as exc:
            self.app.call_from_thread(self.set_help, wizard.IMAGE_NAME,
                                      f"Sürümler okunamadı: {exc}")
            return
        self.app.call_from_thread(self.show_images, Path(iso).name, names)

    def set_help(self, field: wizard.Field, text: str) -> None:
        for w in self.query(f"#{field.widget_id}-help").results(Static):
            w.update(text)

    def show_images(self, iso_name: str, names: list[str]) -> None:
        field = wizard.IMAGE_NAME
        select = self.query_one(f"#{field.widget_id}", Select)
        typed = self.query_one(f"#{field.widget_id}-other", Input)
        current = str(self.values.get(field.key, ""))
        select.set_options([(n, n) for n in names] + [("Başka…", OTHER)])
        if current in names:
            select.value = current
            note = f"{len(names)} sürüm, {iso_name} içinden."
        else:
            typed.value = current
            select.value = OTHER
            note = (f"{len(names)} sürüm, {iso_name} içinden — '{current}' bu "
                    "ISO'da yok, vfioctl reddeder; listeden seçin.")
        self.values[field.key] = current
        self.set_help(field, note)
        self.refresh_preview()

    def argv(self, password_file: str | None = PASSWORD_FILE_SHOWN) -> list[str]:
        return self.vfioctl + wizard.build_argv(self.values, password_file, self.mode)

    def command_line(self) -> str:
        return shlex.join(self.argv())

    def refresh_preview(self) -> None:
        self.query_one("#wizard-preview", Static).update(
            Text(f"$ {self.command_line()}", style="bold"))
        problems = wizard.missing(self.values, self.mode, self.choices.limits)
        self.query_one("#wizard-problems", Static).update(
            Text("Eksik: " + ", ".join(problems)) if problems else "")
        if self.on_summary:
            self.query_one("#summary-text", Static).update(self.summary_text())

    # -- navigation -------------------------------------------------------

    @property
    def on_summary(self) -> bool:
        return self.index == len(self.steps)

    def show_step(self) -> None:
        total = len(self.steps) + 1
        if self.on_summary:
            title, page = "Özet", "step-summary"
        else:
            title, page = self.steps[self.index].title, f"step-{self.index}"
        self.query_one("#step-title", Static).update(
            f"{self.mode.title} — adım {self.index + 1}/{total}: {title}")
        self.query_one("#pages", ContentSwitcher).current = page
        self.query_one("#back", Button).disabled = self.index == 0
        self.query_one("#next", Button).set_class(self.on_summary, "hidden")
        self.query_one("#run", Button).set_class(not self.on_summary, "hidden")
        self.refresh_preview()
        if self.on_summary:
            self.query_one("#run", Button).focus()
        else:
            focusable = self.query_one(f"#{page}").query("Input, Select, Checkbox")
            for widget in focusable:
                if widget.display:
                    widget.focus()
                    break

    def summary_text(self) -> Text:
        text = Text()
        text.append("Koşacak komut:\n\n", style="bold")
        text.append(self.command_line() + "\n\n")
        if wizard.has_password(self.mode):
            text.append(f"{PASSWORD_FILE_SHOWN}: koşu başlarken "
                        "$XDG_RUNTIME_DIR/vfioctl-tui altında 0600 açılır, "
                        "koşu bitince silinir.\n", style="dim")
        if self.mode.note:
            text.append(self.mode.note + "\n",
                        style="bold yellow" if self.mode is wizard.NVME else "dim")
        problems = wizard.missing(self.values, self.mode, self.choices.limits)
        if problems:
            text.append("\nKoşmadan önce düzeltin: " + ", ".join(problems),
                        style="bold red")
        return text

    def action_next(self) -> None:
        if not self.on_summary:
            self.index += 1
            self.show_step()

    def action_back(self) -> None:
        if self.index > 0:
            self.index -= 1
            self.show_step()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_run(self) -> None:
        problems = wizard.missing(self.values, self.mode, self.choices.limits)
        if problems:
            self.notify("Eksik: " + ", ".join(problems), severity="error")
            return
        self.dismiss((dict(self.values), str(self.values.get(wizard.PASSWORD, ""))))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        {"back": self.action_back, "next": self.action_next,
         "run": self.action_run, "cancel": self.action_cancel}[event.button.id or ""]()
