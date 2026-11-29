"""The "Windows kur" wizard as a Textual screen.

One page per wizard.Step, then a summary page with the exact command line.
The preview at the bottom follows every keystroke, so the user always sees
what will run. The screen does not run anything itself: it dismisses with
(values, password) and the app runs it, so the run lands in the same panel
and history as every other command.
"""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import (
    Button, Checkbox, ContentSwitcher, Footer, Header, Input, Label, Select,
    Static,
)

from . import wizard

OTHER = "__other__"
PASSWORD_FILE_SHOWN = "<maskeli parola dosyası>"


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
                 mode: wizard.Mode = wizard.QCOW2):
        super().__init__()
        self.vfioctl = vfioctl
        self.mode = mode
        self.isos = find_isos() if isos is None else isos
        self.steps = wizard.all_steps(mode)
        self.values = wizard.initial_values(mode)
        self.index = 0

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
                else:
                    yield Input(value=str(field.initial),
                                password=field.kind == "secret",
                                type="integer" if field.kind == "int" else "text",
                                id=field.widget_id)
            if field.help:
                yield Static(field.help, classes="help")

    def on_mount(self) -> None:
        self.show_step()

    # -- state ------------------------------------------------------------

    def field_by_id(self, widget_id: str) -> wizard.Field | None:
        for f in wizard.all_fields(self.mode):
            if widget_id in (f.widget_id, f.widget_id + "-path"):
                return f
        return None

    def on_input_changed(self, event: Input.Changed) -> None:
        field = self.field_by_id(event.input.id or "")
        if field is None:
            return
        if field.kind == "iso":
            if self.query_one(f"#{field.widget_id}", Select).value == OTHER:
                self.values[field.key] = event.value
        else:
            self.values[field.key] = event.value
        self.refresh_preview()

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
        if field.kind == "iso":
            path_input = self.query_one(f"#{field.widget_id}-path", Input)
            path_input.set_class(value != OTHER, "hidden")
            if value == OTHER:
                self.values[field.key] = path_input.value
                path_input.focus()
            else:
                self.values[field.key] = value
        else:
            self.values[field.key] = value
        self.refresh_preview()

    def argv(self, password_file: str | None = PASSWORD_FILE_SHOWN) -> list[str]:
        return self.vfioctl + wizard.build_argv(self.values, password_file, self.mode)

    def command_line(self) -> str:
        return shlex.join(self.argv())

    def refresh_preview(self) -> None:
        self.query_one("#wizard-preview", Static).update(
            Text(f"$ {self.command_line()}", style="bold"))
        problems = wizard.missing(self.values, self.mode)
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
        problems = wizard.missing(self.values, self.mode)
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
        problems = wizard.missing(self.values, self.mode)
        if problems:
            self.notify("Eksik: " + ", ".join(problems), severity="error")
            return
        self.dismiss((dict(self.values), str(self.values.get(wizard.PASSWORD, ""))))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        {"back": self.action_back, "next": self.action_next,
         "run": self.action_run, "cancel": self.action_cancel}[event.button.id or ""]()
