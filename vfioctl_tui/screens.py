"""Screens shared by the menu tasks and the Komutlar tab.

FormScreen   any vfioctl command, fields from form.py, live preview.
ActionsScreen  a menu task: pick a domain (optional), pick an action, fill
               its form. Misafiri yönet, Cihazı misafire ver / geri al and
               Host kurulumu are three of these.
ConfirmScreen  type EVET to go on.
NoticeScreen   a message, nothing to confirm (the plain-VT redirect).
FlowScreen     pick the domain a flow (flows.py) runs on, its commands shown.
ResumeScreen   a saved flow: run its next step, or drop it.

No screen runs anything. A form dismisses with (command, values) and the app
runs it, so every run lands in the same panel, history and confirmation path.
"""

from __future__ import annotations

import shlex

from rich.text import Text
from textual import work
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button, Checkbox, Footer, Header, Input, Label, ListItem, ListView, Select,
    Static,
)

from . import form, spec, surface

OTHER = "__other__"
PASSWORD_FILE_SHOWN = "<maskeli parola dosyası>"

# Input hints by metavar: the shape vfioctl parses (guest/build.py USB_IDS,
# address_parts). A hint only -- vfioctl's refusal is still the check.
PLACEHOLDERS = {
    "VENDOR:PRODUCT": "ör. 8087:0032 — takılı olanlar: USB durum işi",
    "PCI": "ör. 0000:03:00.0 — adaylar: inventory",
}


class FormScreen(Screen):
    CSS = """
    FormScreen #form-title { padding: 0 1; text-style: bold; background: $boost; width: 100%; }
    FormScreen #form-fields { height: 1fr; }
    FormScreen .field { height: auto; padding: 0 1 1 1; }
    FormScreen .field Label { text-style: bold; }
    FormScreen .help { color: $text-muted; }
    FormScreen .scope { padding: 0 1; color: $accent; text-style: bold; }
    FormScreen #form-preview { height: auto; padding: 0 1; background: $boost; }
    FormScreen #form-problems { height: auto; padding: 0 1; color: $warning; }
    FormScreen #form-buttons { height: auto; padding: 0 1; }
    FormScreen #form-buttons Button { margin-right: 2; }
    FormScreen .hidden { display: none; }
    """
    BINDINGS = [
        Binding("escape", "cancel", "Vazgeç"),
        Binding("ctrl+r", "run", "Koştur"),
    ]

    def __init__(self, command: spec.Command, vfioctl: list[str],
                 domains: list[str], prefill: dict[str, str | bool] | None = None,
                 load_help: bool = True, focus: str | None = None):
        """focus: the field key the opening action is about (USB/NVMe address).
        It gets the cursor, and the form does not run with it empty -- an
        empty --attach would quietly run the status read instead."""
        super().__init__()
        self.command = command
        self.vfioctl = vfioctl
        self.domains = domains
        self.fields = form.fields(command)
        self.values: dict[str, str | bool] = {f.key: "" for f in self.fields}
        self.values.update(prefill or {})
        self.load_help = load_help
        self.focus_key = focus

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(Text(f"{self.command.name} — {self.command.summary}"),
                     id="form-title")
        with VerticalScroll(id="form-fields"):
            if not self.fields:
                yield Static(Text("Bu komutun bayrağı yok.", style="dim"),
                             classes="field")
            scope = None
            for f in self.fields:
                if f.scope != scope:
                    scope = f.scope
                    yield Static(Text(" ".join(("vfioctl",) + scope)
                                      + " seçenekleri"), classes="scope")
                yield from self.field_widgets(f)
        yield Static(id="form-problems")
        yield Static(id="form-preview")
        with Horizontal(id="form-buttons"):
            yield Button("Koştur", id="form-run", variant="success")
            yield Button("Vazgeç", id="form-cancel", variant="error")
        yield Footer()

    def field_widgets(self, f: form.FormField) -> ComposeResult:
        value = self.values.get(f.key, "")
        with Vertical(classes="field"):
            if f.kind == "switch":
                yield Checkbox(f.label, value=value is True, id=f.widget_id)
            else:
                yield Label(f.label)
                if f.kind == "domain":
                    options = [("vfioctl varsayılanı (boş)", "")]
                    options += [(d, d) for d in self.domains]
                    options.append(("Başka ad…", OTHER))
                    known = value == "" or value in self.domains
                    yield Select(options, value=value if known else OTHER,
                                 allow_blank=False, id=f.widget_id)
                    yield Input(value="" if known else str(value),
                                placeholder="domain adı",
                                id=f.widget_id + "-other",
                                classes="" if not known else "hidden")
                elif f.kind == "pair":
                    yield Select([("vfioctl varsayılanı", ""),
                                  (f"açık ({f.option.flags[0]})", "on"),
                                  (f"kapalı ({f.option.flags[1]})", "off")],
                                 value=value or "", allow_blank=False,
                                 id=f.widget_id)
                else:
                    yield Input(value=str(value), password=f.kind == "secret",
                                placeholder=PLACEHOLDERS.get(f.option.metavar or "", ""),
                                id=f.widget_id)
            note = ("maskeli: ps çıktısına düşmez; 0600 geçici dosyaya yazılır, "
                    "--password-file ile verilir, koşu bitince silinir"
                    if f.kind == "secret" else "")
            yield Static(note, classes="help", id=f.widget_id + "-help")

    def on_mount(self) -> None:
        self.refresh_preview()
        target = self.field_by_key(self.focus_key)
        if target is not None:
            self.query_one(f"#{target.widget_id}").focus()
        else:
            for widget in self.query("Input, Select, Checkbox"):
                if widget.display:
                    widget.focus()
                    break
        if self.load_help:
            self.fetch_help()

    @work(thread=True, exclusive=True, group="form-help")
    def fetch_help(self) -> None:
        texts: dict[str, str] = {}
        for scope in form.scopes(self.command):
            try:
                h = surface.option_help(surface.help_text(self.vfioctl + list(scope)))
            except Exception:  # display only: no help is a fine answer
                continue
            for f in self.fields:
                if f.scope == scope and f.flag in h and f.kind != "secret":
                    texts[f.widget_id] = h[f.flag]
        self.app.call_from_thread(self.show_help, texts)

    def show_help(self, texts: dict[str, str]) -> None:
        for widget_id, text in texts.items():
            for w in self.query(f"#{widget_id}-help"):
                w.update(text)

    # -- state ------------------------------------------------------------

    def field_by_key(self, key: str | None) -> form.FormField | None:
        return next((f for f in self.fields if f.key == key), None)

    def field_by_id(self, widget_id: str) -> form.FormField | None:
        for f in self.fields:
            if widget_id in (f.widget_id, f.widget_id + "-other"):
                return f
        return None

    def on_input_changed(self, event: Input.Changed) -> None:
        f = self.field_by_id(event.input.id or "")
        if f is None:
            return
        if f.kind == "domain":
            if self.query_one(f"#{f.widget_id}", Select).value == OTHER:
                self.values[f.key] = event.value
        else:
            self.values[f.key] = event.value
        self.refresh_preview()

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        f = self.field_by_id(event.checkbox.id or "")
        if f is not None:
            self.values[f.key] = event.value
            self.refresh_preview()

    def on_select_changed(self, event: Select.Changed) -> None:
        f = self.field_by_id(event.select.id or "")
        if f is None:
            return
        value = "" if event.value is Select.BLANK else str(event.value)
        if f.kind == "domain":
            other = self.query_one(f"#{f.widget_id}-other", Input)
            other.set_class(value != OTHER, "hidden")
            self.values[f.key] = other.value if value == OTHER else value
            if value == OTHER:
                other.focus()
        else:
            self.values[f.key] = value
        self.refresh_preview()

    def argv(self) -> list[str]:
        return self.vfioctl + form.build_argv(self.command, self.values,
                                              PASSWORD_FILE_SHOWN)

    def refresh_preview(self) -> None:
        self.query_one("#form-preview", Static).update(
            Text(f"$ {shlex.join(self.argv())}", style="bold"))
        problems = form.problems(self.command, self.values)
        self.query_one("#form-problems", Static).update(
            Text("Düzeltin: " + ", ".join(problems)) if problems else "")

    # -- actions ----------------------------------------------------------

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_run(self) -> None:
        problems = form.problems(self.command, self.values)
        target = self.field_by_key(self.focus_key)
        if target is not None and not str(self.values.get(target.key, "")).strip():
            problems.append(f"{target.flag} boş")
        if problems:
            self.notify("Düzeltin: " + ", ".join(problems), severity="error")
            return
        self.dismiss((self.command, dict(self.values)))

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "form-run":
            self.action_run()
        elif event.button.id == "form-cancel":
            self.action_cancel()


class ConfirmScreen(ModalScreen[bool]):
    CSS = """
    ConfirmScreen { align: center middle; }
    ConfirmScreen #confirm-box { width: 90%; max-width: 120; height: auto;
        max-height: 90%; border: thick $warning; background: $surface; padding: 1 2; }
    ConfirmScreen #confirm-title { text-style: bold; color: $warning; }
    ConfirmScreen #confirm-body { height: auto; max-height: 24; margin: 1 0; }
    ConfirmScreen #confirm-buttons { height: auto; }
    ConfirmScreen #confirm-buttons Button { margin-right: 2; }
    """
    BINDINGS = [Binding("escape", "no", "Vazgeç")]

    def __init__(self, title: str, body: Text, ask: str):
        super().__init__()
        self.title_text = title
        self.body = body
        self.ask = ask

    def compose(self) -> ComposeResult:
        with Vertical(id="confirm-box"):
            yield Static(self.title_text, id="confirm-title")
            with VerticalScroll(id="confirm-body"):
                yield Static(self.body)
            yield Label(self.ask)
            yield Input(placeholder="EVET", id="confirm-input")
            with Horizontal(id="confirm-buttons"):
                yield Button("Onayla", id="confirm-yes", variant="warning")
                yield Button("Vazgeç", id="confirm-no")

    def on_mount(self) -> None:
        self.query_one("#confirm-input", Input).focus()

    def action_yes(self) -> None:
        if self.query_one("#confirm-input", Input).value.strip() != "EVET":
            self.notify("Onaylamak için EVET yazın", severity="warning")
            return
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.action_yes()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "confirm-yes":
            self.action_yes()
        else:
            self.action_no()


class _Entry(ListItem):
    def __init__(self, label: str, payload):
        self.payload = payload
        super().__init__(Label(label))


# (label, command path, prefill on top of the domain)
MANAGE_ACTIONS: tuple[tuple[str, tuple[str, ...], dict[str, str | bool]], ...] = (
    ("Durum (domain + ajan)", ("guest", "status"), {}),
    ("Misafir betiklerini sür (VDD, LG, ekran)", ("guest", "setup"), {}),
    ("Konsol oturumunu aç (autologon)", ("guest", "autologon"), {}),
    ("Ekran görüntüsü al", ("guest", "screenshot"), {}),
    ("Son debloat raporunu oku", ("guest", "debloat"), {}),
    ("Secure Boot anahtarlarını kur", ("guest", "secureboot"), {}),
    ("Host SMBIOS kimliğini yaz", ("guest", "smbios"), {}),
    ("Host SMBIOS kimliğini kaldır", ("guest", "smbios"), {"guest smbios:--off": True}),
    ("Kurulum ortamını çıkar", ("guest", "eject"), {}),
    ("Sil (domain + disk + çalışma dizini)", ("guest", "clean"), {}),
)

# Fourth item: the field the action is about (FormScreen focus).
# What each step needs is vfioctl's (guest/build.py, 88a4827): usb only lends
# to a RUNNING guest and persists nothing; nvme and passthrough only edit a
# SHUT-OFF domain, and the card itself moves at the next start, in libvirt's
# hook. That start is the step with the plain-VT gate (setup --start): it goes
# through the app's two-step confirmation with the TUI's own tty shown.
# Addresses are typed: the pick lists wait for `inventory --json` (D3) and
# `guest status --json` (D4); inventory's text is shown, never parsed.
DEVICE_ACTIONS: tuple[tuple, ...] = (
    ("Cihazlar ve host'a bedelleri (inventory)", ("inventory",), {}),
    ("USB — misafirin aldıkları, takılı aygıtlar", ("guest", "usb"), {}),
    ("USB — koşan misafire ödünç ver", ("guest", "usb"), {}, "guest usb:--attach"),
    ("USB — geri al", ("guest", "usb"), {}, "guest usb:--detach"),
    ("NVMe — misafirin aldığı denetleyiciler", ("guest", "nvme"), {}),
    ("NVMe — kapalı misafire ver", ("guest", "nvme"), {}, "guest nvme:--attach"),
    ("NVMe — geri al (kapalı misafir)", ("guest", "nvme"), {}, "guest nvme:--detach"),
    ("Kart — kapalı misafire ver (passthrough)", ("guest", "passthrough"), {}),
    ("Kart — geri al (passthrough --off)", ("guest", "passthrough"),
     {"guest passthrough:--off": True}),
    ("Kartla başlat — düz VT'den (setup --start)", ("guest", "setup"),
     {"guest setup:--start": True}),
)

HOST_ACTIONS: tuple[tuple[str, tuple[str, ...], dict[str, str | bool]], ...] = (
    ("Makineyi ölç (doctor)", ("doctor",), {}),
    ("Kurulumun farkını göster (install --check)", ("install",), {"install:--check": True}),
    ("Host tarafını kur (install)", ("install",), {}),
    ("Kurulanı geri al (uninstall)", ("uninstall",), {}),
)


class NoticeScreen(ModalScreen[None]):
    """A message with nothing to confirm: Tamam closes it."""
    CSS = """
    NoticeScreen { align: center middle; }
    NoticeScreen #notice-box { width: 90%; max-width: 120; height: auto;
        max-height: 90%; border: thick $accent; background: $surface; padding: 1 2; }
    NoticeScreen #notice-title { text-style: bold; color: $accent; }
    NoticeScreen #notice-body { height: auto; max-height: 24; margin: 1 0; }
    """
    BINDINGS = [Binding("escape", "close", "Kapat")]

    def __init__(self, title: str, body: Text):
        super().__init__()
        self.title_text = title
        self.body = body

    def compose(self) -> ComposeResult:
        with Vertical(id="notice-box"):
            yield Static(self.title_text, id="notice-title")
            with VerticalScroll(id="notice-body"):
                yield Static(self.body)
            yield Button("Tamam", id="notice-ok", variant="primary")

    def on_mount(self) -> None:
        self.query_one("#notice-ok", Button).focus()

    def action_close(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss(None)


class ResumeScreen(ModalScreen[str | None]):
    """A saved flow: run its next step, or drop it."""
    CSS = """
    ResumeScreen { align: center middle; }
    ResumeScreen #resume-box { width: 90%; max-width: 120; height: auto;
        border: thick $accent; background: $surface; padding: 1 2; }
    ResumeScreen #resume-body { height: auto; margin: 1 0; }
    ResumeScreen #resume-buttons { height: auto; }
    ResumeScreen #resume-buttons Button { margin-right: 2; }
    """
    BINDINGS = [Binding("escape", "back", "Geri")]

    def __init__(self, body: Text):
        super().__init__()
        self.body = body

    def compose(self) -> ComposeResult:
        with Vertical(id="resume-box"):
            yield Static("Yarım kalan akış", id="resume-title")
            yield Static(self.body, id="resume-body")
            with Horizontal(id="resume-buttons"):
                yield Button("Bu adımdan sür", id="resume-go", variant="success")
                yield Button("Akışı bırak", id="resume-drop", variant="error")
                yield Button("Geri", id="resume-back")

    def on_mount(self) -> None:
        self.query_one("#resume-go", Button).focus()

    def action_back(self) -> None:
        self.dismiss(None)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        self.dismiss({"resume-go": "resume", "resume-drop": "drop"}
                     .get(event.button.id or ""))


class FlowScreen(Screen):
    """Pick the domain a flow runs on; the steps' commands are shown for it."""
    CSS = """
    FlowScreen #flow-title { padding: 0 1; text-style: bold; background: $boost; width: 100%; }
    FlowScreen #flow-domains { width: 32; border-right: solid $panel; }
    FlowScreen #flow-hint, FlowScreen #flow-intro { padding: 0 1; color: $text-muted; }
    FlowScreen #flow-steps { padding: 1 1; }
    """
    BINDINGS = [Binding("escape", "cancel", "Geri")]

    def __init__(self, flow, vfioctl: list[str], domains: list[str]):
        super().__init__()
        self.flow = flow
        self.vfioctl = vfioctl
        self.domains = domains

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self.flow.label, id="flow-title")
        with Horizontal():
            with Vertical(id="flow-domains"):
                yield Static("Misafir", id="flow-hint")
                yield ListView(*(_Entry(d, d) for d in self.domains), id="domains")
            with Vertical():
                yield Static(self.flow.intro, id="flow-intro")
                yield Static(id="flow-steps")
        yield Footer()

    def on_mount(self) -> None:
        if not self.domains:
            self.query_one("#flow-hint", Static).update(
                "Tanımlı misafir yok — önce Windows kur")
        self.query_one("#domains", ListView).focus()
        self.show_steps(self.domains[0] if self.domains else "<misafir>")

    def show_steps(self, domain: str) -> None:
        text = Text()
        for i, step in enumerate(self.flow.steps, 1):
            text.append(f"{i}. {step.label}", style="bold")
            if step.card:
                text.append("  · düz VT", style="yellow")
            text.append("\n   $ " + shlex.join(self.vfioctl + step.tail(domain, {}))
                        + "\n")
        hint = "Enter: başlat · Esc: geri"
        if self.flow.form_path:
            hint = ("Enter: seçenek formu (tur sayısı, yoklayıcı…), sonra "
                    "başlat · Esc: geri")
        text.append("\n" + hint, style="dim")
        self.query_one("#flow-steps", Static).update(text)

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if isinstance(event.item, _Entry):
            self.show_steps(event.item.payload)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        event.stop()
        if isinstance(event.item, _Entry):
            self.dismiss(event.item.payload)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ActionsScreen(Screen):
    CSS = """
    ActionsScreen #actions-title { padding: 0 1; text-style: bold; background: $boost; width: 100%; }
    ActionsScreen #domain-list { width: 32; border-right: solid $panel; }
    ActionsScreen #domain-hint, ActionsScreen #actions-hint { padding: 0 1; color: $text-muted; }
    """
    BINDINGS = [Binding("escape", "cancel", "Geri")]

    def __init__(self, title: str, actions, vfioctl: list[str],
                 domains: list[str] | None, load_help: bool = True):
        """domains=None: no domain picker (host actions)."""
        super().__init__()
        self.title_text = title
        self.actions = actions
        self.vfioctl = vfioctl
        self.domains = domains
        self.load_help = load_help

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(self.title_text, id="actions-title")
        with Horizontal():
            if self.domains is not None:
                with Vertical(id="domain-list"):
                    yield Static("Misafir", id="domain-hint")
                    yield ListView(*(_Entry(d, d) for d in self.domains),
                                   id="domains")
            with Vertical():
                yield Static("Enter: formu aç · her koşudan önce tam komut "
                             "gösterilir · Esc: geri", id="actions-hint")
                yield ListView(*(_Entry(label, (path, prefill, rest[0] if rest else None))
                                 for label, path, prefill, *rest in self.actions),
                               id="actions")
        yield Footer()

    def on_mount(self) -> None:
        if self.domains is not None and not self.domains:
            self.query_one("#domain-hint", Static).update(
                "Tanımlı misafir yok — formda ad yazılabilir")
        target = "#domains" if self.domains else "#actions"
        self.query_one(target, ListView).focus()

    @property
    def domain(self) -> str:
        if not self.domains:
            return ""
        item = self.query_one("#domains", ListView).highlighted_child
        return item.payload if isinstance(item, _Entry) else ""

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        event.stop()
        if event.list_view.id == "domains":
            self.query_one("#actions", ListView).focus()
            return
        path, extra, focus = event.item.payload
        prefill: dict[str, str | bool] = {}
        if self.domain and path[0] == "guest":
            prefill["guest:--name"] = self.domain
        prefill.update(extra)
        self.app.push_screen(
            FormScreen(spec.command(*path), self.vfioctl, self.domains or [],
                       prefill, load_help=self.load_help, focus=focus),
            self.form_done)

    def form_done(self, result) -> None:
        if result is not None:
            self.dismiss(result)

    def action_cancel(self) -> None:
        self.dismiss(None)
