"""Screens shared by the menu tasks and the Komutlar tab.

FormScreen   any vfioctl command, fields from form.py, live preview.
ActionsScreen  a menu task: pick a domain (optional), pick an action, fill
               its form. Misafiri yönet, Cihazı misafire ver / geri al and
               Host kurulumu are three of these.
DeviceListScreen  USB or NVMe of one domain as one pick list (devices.py);
               Enter on a row is its --attach / --detach.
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

from . import devices, form, spec, vfjson

OTHER = "__other__"
PASSWORD_FILE_SHOWN = "<maskeli parola dosyası>"

# Input hints by metavar: the shape vfioctl parses (guest/build.py USB_IDS,
# address_parts). A hint only -- vfioctl's refusal is still the check.
PLACEHOLDERS = {
    "VENDOR:PRODUCT": "ör. 8087:0032 — liste: Menü → Cihazı misafire ver → USB",
    "PCI": "ör. 0000:03:00.0 — liste: Menü → Cihazı misafire ver → NVMe",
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
                 domains: list[str], prefill: dict[str, str | bool] | None = None):
        super().__init__()
        self.command = command
        self.vfioctl = vfioctl
        self.domains = domains
        self.fields = form.fields(command)
        self.values: dict[str, str | bool] = {f.key: "" for f in self.fields}
        self.values.update(prefill or {})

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
                elif f.kind == "choice":
                    choices = f.option.choices or ()
                    yield Select([("vfioctl varsayılanı", "")]
                                 + [(c, c) for c in choices],
                                 value=value if value in choices else "",
                                 allow_blank=False, id=f.widget_id)
                else:
                    yield Input(value=str(value), password=f.kind == "secret",
                                type="integer" if f.kind == "int" else "text",
                                placeholder=PLACEHOLDERS.get(f.option.metavar or "", ""),
                                id=f.widget_id)
            yield Static(form.help_line(f), classes="help", id=f.widget_id + "-help")

    def on_mount(self) -> None:
        self.refresh_preview()
        for widget in self.query("Input, Select, Checkbox"):
            if widget.display:
                widget.focus()
                break

    # -- state ------------------------------------------------------------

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

# Fourth item, if any: a pick list (DeviceListScreen) instead of a form.
# What each step needs is vfioctl's (guest/build.py, 88a4827): usb only lends
# to a RUNNING guest and persists nothing; nvme and passthrough only edit a
# SHUT-OFF domain, and the card itself moves at the next start, in libvirt's
# hook. That start is the step with the plain-VT gate (setup --start): it goes
# through the app's two-step confirmation with the TUI's own tty shown.
# USB and NVMe are one list each (D7 idea, 2026-12-02), fed by vfioctl's JSON
# (devices.py); the Komutlar forms still take any address by hand.
PICK_USB = "usb"
PICK_NVME = "nvme"
DEVICE_ACTIONS: tuple[tuple, ...] = (
    ("Cihazlar ve host'a bedelleri (inventory)", ("inventory",), {}),
    ("USB — ödünç ver / geri al (koşan misafir)", ("guest", "usb"), {}, PICK_USB),
    ("NVMe — ver / geri al (kapalı misafir)", ("guest", "nvme"), {}, PICK_NVME),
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
                 domains: list[str] | None):
        """domains=None: no domain picker (host actions)."""
        super().__init__()
        self.title_text = title
        self.actions = actions
        self.vfioctl = vfioctl
        self.domains = domains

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
        path, extra, picker = event.item.payload
        if picker is not None:
            if not self.domain:
                self.notify("Önce bir misafir seçin", severity="warning")
                return
            self.app.push_screen(DeviceListScreen(picker, self.vfioctl, self.domain),
                                 self.form_done)
            return
        prefill: dict[str, str | bool] = {}
        if self.domain and path[0] == "guest":
            prefill["guest:--name"] = self.domain
        prefill.update(extra)
        self.app.push_screen(
            FormScreen(spec.command(*path), self.vfioctl, self.domains or [], prefill),
            self.form_done)

    def form_done(self, result) -> None:
        if result is not None:
            self.dismiss(result)

    def action_cancel(self) -> None:
        self.dismiss(None)


class _RowItem(ListItem):
    def __init__(self, row: devices.Row):
        self.row = row
        text = Text(row.label, style="" if row.selectable else "dim")
        if row.why:
            text.append("\n    " + row.why, style="dim")
        super().__init__(Static(text))


class DeviceListScreen(Screen):
    """One domain's USB or NVMe devices as one list (devices.py has the rules).

    The list is read from vfioctl's JSON in a worker every time the screen
    opens -- after a run, reopening shows the new state. Enter on a row
    dismisses with the same (command, values) a form would, so the run takes
    the app's one path: full command shown, history, vfioctl's gates. A row
    that cannot be picked says why instead."""
    CSS = """
    DeviceListScreen #dev-title { padding: 0 1; text-style: bold; background: $boost; width: 100%; }
    DeviceListScreen #dev-head { padding: 0 1; height: auto; }
    DeviceListScreen #dev-preview { height: auto; padding: 0 1; background: $boost; }
    DeviceListScreen #dev-list { height: 1fr; }
    """
    BINDINGS = [Binding("escape", "cancel", "Geri"),
                Binding("ctrl+r", "reload", "Yeniden oku")]

    TITLES = {PICK_USB: "USB — ödünç ver / geri al",
              PICK_NVME: "NVMe — ver / geri al"}

    def __init__(self, kind: str, vfioctl: list[str], domain: str):
        super().__init__()
        self.kind = kind
        self.vfioctl = vfioctl
        self.domain = domain
        self.path = ("guest", kind)

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(f"{self.TITLES[self.kind]} — {self.domain}", id="dev-title")
        yield Static(Text("okunuyor…", style="dim"), id="dev-head")
        yield ListView(id="dev-list")
        yield Static(id="dev-preview")
        yield Footer()

    def on_mount(self) -> None:
        self.query_one("#dev-list", ListView).focus()
        self.action_reload()

    def action_reload(self) -> None:
        self.query_one("#dev-head", Static).update(Text("okunuyor…", style="dim"))
        self.load()

    @work(thread=True, exclusive=True, group="device-list")
    def load(self) -> None:
        try:
            if self.kind == PICK_USB:
                rows, head = devices.usb_rows(vfjson.usb(self.vfioctl, self.domain))
            else:
                rows, head = devices.nvme_rows(vfjson.inventory(self.vfioctl),
                                               vfjson.status(self.vfioctl, self.domain))
        except vfjson.ReadError as exc:
            rows, head = [], f"okunamadı: {exc}"
        self.app.call_from_thread(self.show, rows, head)

    async def show(self, rows: list[devices.Row], head: str) -> None:
        self.query_one("#dev-head", Static).update(Text(head))
        lst = self.query_one("#dev-list", ListView)
        await lst.clear()
        await lst.extend(_RowItem(r) for r in rows)
        if rows:
            lst.index = next((i for i, r in enumerate(rows) if r.selectable), 0)
        self.show_preview(rows[lst.index or 0] if rows else None)

    def values_for(self, row: devices.Row) -> dict[str, str | bool]:
        return {"guest:--name": self.domain,
                f"{' '.join(self.path)}:{row.flag}": row.value}

    def show_preview(self, row: devices.Row | None) -> None:
        text = Text()
        if row is not None and row.selectable:
            argv = self.vfioctl + form.build_argv(spec.command(*self.path),
                                                  self.values_for(row), None)
            text.append(f"$ {shlex.join(argv)}", style="bold")
        elif row is not None:
            text.append("seçilemez — " + (row.why or "bu durumda işlem yok"),
                        style="dim")
        self.query_one("#dev-preview", Static).update(text)

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if isinstance(event.item, _RowItem):
            self.show_preview(event.item.row)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        event.stop()
        if not isinstance(event.item, _RowItem):
            return
        row = event.item.row
        if not row.selectable:
            self.notify("Seçilemez: " + (row.why or "bu durumda işlem yok"),
                        severity="warning")
            return
        self.dismiss((spec.command(*self.path), self.values_for(row)))

    def action_cancel(self) -> None:
        self.dismiss(None)
