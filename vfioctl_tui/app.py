"""The Textual application.

Tabs: Menü (tasks, the default face), Komutlar (every command; the expert
view), Koşu (the live output of whatever runs), Geçmiş.

Every command has a form (Enter in Komutlar); `r` runs a flagless read-only
command as is. Menu tasks open the wizard or an actions screen whose items
open the same forms. Before anything runs, the exact command line is on
screen.

Every run goes through request_run(): first the TUI's own confirmation for
the commands that delete with no gate of their own, then the run; if vfioctl
refused at one of its gates, its output goes into a dialog and an EVET re-runs
with the gate's flag (gates.py has what was read about each gate).
"""

from __future__ import annotations

import os
import shlex
from collections.abc import Callable
from pathlib import Path

from rich.text import Text
from textual import work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import (
    DataTable, Footer, Header, Label, ListItem, ListView, RichLog, Static,
    TabbedContent, TabPane,
)

from . import domains, form, gates, secret, spec, wizard
from .history import History, redact
from .runner import Run
from .screens import (
    DEVICE_ACTIONS, HOST_ACTIONS, MANAGE_ACTIONS, ActionsScreen, ConfirmScreen, FormScreen,
)
from .wizard_screen import WizardScreen

# Builds the vfioctl arguments (no prefix) for a given password file path, or
# for None when only the shape matters (confirmations, gate detection).
TailBuilder = Callable[[str | None], list[str]]

ENV_VFIOCTL = "VFIOCTL_TUI_VFIOCTL"


def vfioctl_argv() -> list[str]:
    """How to call vfioctl. Overridable for tests and for a checkout."""
    return shlex.split(os.environ.get(ENV_VFIOCTL, "vfioctl"))


class CommandItem(ListItem):
    def __init__(self, command: spec.Command):
        self.command = command
        super().__init__(Label(command.name))


# (id, label, phase it arrives in; None = available now)
TASKS: tuple[tuple[str, str, str | None], ...] = (
    ("windows-qcow2", "Windows kur — qcow2 disk imajına", None),
    ("windows-nvme", "Windows kur — NVMe diske (diski siler)", None),
    ("windows-adopt", "NVMe'de kurulu Windows'u tanımla (diske yazmaz)", None),
    ("manage", "Misafiri yönet", None),
    ("devices", "Cihazı misafire ver / geri al (USB, NVMe, kart)", None),
    ("host", "Host kurulumu", None),
    ("acceptance", "Kabul testi", "F4"),
)


WIZARD_TASKS: dict[str, wizard.Mode] = {
    "windows-qcow2": wizard.QCOW2,
    "windows-nvme": wizard.NVME,
    "windows-adopt": wizard.ADOPT,
}


class TaskItem(ListItem):
    def __init__(self, task_id: str, label: str, phase: str | None):
        self.task_id = task_id
        self.phase = phase
        super().__init__(Label(label if phase is None else f"{label}  ·{phase}"))
        if phase is not None:
            self.add_class("pending")


class VfioctlTUI(App):
    TITLE = "vfioctl-tui"
    CSS = """
    #task-list { height: auto; max-height: 100%; }
    #menu-hint { padding: 1; color: $text-muted; }
    #command-list { width: 30; border-right: solid $panel; }
    TaskItem.pending Label { color: $text-muted; }
    /* Under the cursor the muted colour would override the cursor's own text
       colour: in ansi-dark that is bold default (bright white) on colour 7,
       unreadable on the Linux console (tty3, 2026-11-29). The ·F<n> suffix
       still marks the task as pending. */
    TaskItem.pending.-highlight Label { color: $block-cursor-blurred-foreground; }
    ListView:focus > TaskItem.pending.-highlight Label { color: $block-cursor-foreground; }
    #preview { height: auto; padding: 0 1; background: $boost; }
    #summary { height: auto; padding: 0 1; color: $text-muted; }
    #run-line { height: auto; padding: 0 1; background: $boost; }
    #status { height: 1; padding: 0 1; }
    #output { height: 1fr; }
    /* ansi-dark marks only the focused list's row; the other list (the domain
       picked in Misafiri yönet) would lose its mark. */
    ListView:ansi:blur > ListItem.-highlight { text-style: bold underline; }
    """
    BINDINGS = [
        Binding("r", "run", "Koştur"),
        Binding("s", "stop", "Durdur"),
        Binding("c", "copy", "Komutu kopyala"),
        Binding("q", "quit", "Çık"),
    ]

    def __init__(self, history: History | None = None, load_help: bool = True):
        super().__init__()
        self.history = history or History()
        self.load_help = load_help  # off in tests: forms read vfioctl --help
        self._run: Run | None = None
        self._busy = False
        self._stop_sent = False

    # -- layout -----------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header()
        with TabbedContent(initial="tab-menu"):
            with TabPane("Menü", id="tab-menu"):
                yield ListView(*(TaskItem(*t) for t in TASKS), id="task-list")
                yield Static(Text(
                    "Enter: seç · Her görev koşmadan önce tam komutu gösterir. "
                    "Her komut ve bayrak için: Komutlar sekmesi."), id="menu-hint")
            with TabPane("Komutlar", id="tab-commands"):
                with Horizontal():
                    yield ListView(*(CommandItem(c) for c in spec.runnable()),
                                   id="command-list")
                    with Vertical():
                        yield Static(id="preview")
                        yield Static(id="summary")
            with TabPane("Koşu", id="tab-run"):
                yield Static(Text("henüz bir şey koşmadı", style="dim"), id="run-line")
                yield Static(id="status")
                yield RichLog(id="output", wrap=False, markup=False,
                              highlight=False, max_lines=20000)
            with TabPane("Geçmiş", id="tab-history"):
                yield DataTable(id="history-table", cursor_type="row")
        yield Footer()

    def on_mount(self) -> None:
        # In 16 colours (the Linux console: TERM=linux) the truecolor theme is
        # folded onto a palette the TUI cannot see. On a light-cyan palette the
        # menu cursor came out light text on light background (measured on
        # tty3, 2026-11-29). The ANSI theme uses the palette's own pairs.
        if self.console.color_system == "standard":
            self.theme = "ansi-dark"
        table = self.query_one("#history-table", DataTable)
        table.add_columns("başladı", "rc", "komut")
        self.refresh_history()
        self.show_command(self.selected)
        self.query_one("#task-list", ListView).focus()

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        self.refresh_bindings()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        # r and c act on the Komutlar list; anywhere else they would run or
        # copy a command the user cannot see.
        # q and s belong to the main screen: in the wizard a stray q on a
        # checkbox would quit with the form half filled.
        on_main = self.screen is self.screen_stack[0]
        if action in ("run", "copy"):
            return on_main and self.query_one(TabbedContent).active == "tab-commands"
        if action in ("quit", "stop"):
            return on_main
        return True

    # -- selection and preview -------------------------------------------

    @property
    def selected(self) -> spec.Command | None:
        item = self.query_one("#command-list", ListView).highlighted_child
        return item.command if isinstance(item, CommandItem) else None

    def argv_for(self, command: spec.Command) -> list[str]:
        return vfioctl_argv() + list(command.path)

    def show_command(self, command: spec.Command | None) -> None:
        if command is None:
            return
        line = shlex.join(redact(self.argv_for(command)))
        self.query_one("#preview", Static).update(Text(f"$ {line}", style="bold"))
        note = command.summary + "\n\nEnter: formu aç (her bayrak)"
        if command.read_only:
            note += " · r: bayraksız koştur"
        self.query_one("#summary", Static).update(Text(note))

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if isinstance(event.item, CommandItem):
            self.show_command(event.item.command)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if isinstance(event.item, TaskItem):
            self.open_task(event.item)
        elif isinstance(event.item, CommandItem):
            self.open_form(event.item.command)

    def open_form(self, command: spec.Command,
                  prefill: dict[str, str | bool] | None = None) -> None:
        if self._busy:
            self.notify("Bir komut zaten koşuyor", severity="warning")
            return
        self.push_screen(FormScreen(command, vfioctl_argv(), domains.list_domains(),
                                    prefill, load_help=self.load_help),
                         self.form_done)

    def form_done(self, result: tuple[spec.Command, dict] | None) -> None:
        if result is None:
            return
        command, values = result
        self.request_run(lambda pw: form.build_argv(command, values, pw),
                         form.secret_value(command, values))

    # -- menu tasks -------------------------------------------------------

    def open_task(self, item: TaskItem) -> None:
        if item.phase is not None:
            self.notify(f"Bu görev {item.phase}'de gelecek.", severity="warning")
            return
        if self._busy:
            self.notify("Bir komut zaten koşuyor", severity="warning")
            return
        if item.task_id in WIZARD_TASKS:
            mode = WIZARD_TASKS[item.task_id]
            self.push_screen(WizardScreen(vfioctl_argv(), mode=mode),
                             lambda result: self.wizard_done(result, mode))
        elif item.task_id == "manage":
            self.push_screen(ActionsScreen(
                "Misafiri yönet — önce misafiri, sonra işi seçin",
                MANAGE_ACTIONS, vfioctl_argv(), domains.list_domains(),
                load_help=self.load_help), self.form_done)
        elif item.task_id == "devices":
            self.push_screen(ActionsScreen(
                "Cihazı misafire ver / geri al — önce misafiri, sonra işi seçin "
                "(USB: koşan misafir · NVMe ve kart: kapalı misafir)",
                DEVICE_ACTIONS, vfioctl_argv(), domains.list_domains(),
                load_help=self.load_help), self.form_done)
        elif item.task_id == "host":
            self.push_screen(ActionsScreen(
                "Host kurulumu", HOST_ACTIONS, vfioctl_argv(), None,
                load_help=self.load_help), self.form_done)

    def wizard_done(self, result: tuple[dict, str] | None,
                    mode: wizard.Mode = wizard.QCOW2) -> None:
        if result is None:
            return
        values, password = result
        self.request_run(lambda pw: wizard.build_argv(values, pw, mode), password)

    # -- the one way anything runs ---------------------------------------

    def request_run(self, make_tail: TailBuilder, password: str = "",
                    confirmed: bool = False) -> None:
        """Own confirmation (if the command needs one), then run."""
        if self._busy:
            self.notify("Bir komut zaten koşuyor", severity="warning")
            return
        tail = make_tail(None)
        warning = None if confirmed else gates.own_confirmation(tail)
        if warning is None:
            self.start_run(make_tail, password)
            return
        body = Text()
        body.append(warning + "\n\n")
        body.append("$ " + shlex.join(redact(vfioctl_argv() + tail)), style="bold")

        def answered(yes: bool | None) -> None:
            if yes:
                self.start_run(make_tail, password)
        self.push_screen(ConfirmScreen("Bu komut geri alınamaz", body,
                                       "Devam etmek için EVET yazın:"), answered)

    def start_run(self, make_tail: TailBuilder, password: str) -> None:
        pw_file = secret.write_password(password) if password else None
        argv = vfioctl_argv() + make_tail(str(pw_file) if pw_file else None)
        self._busy = True
        self.execute(argv, cleanup=(lambda: secret.remove(pw_file)) if pw_file else None,
                     on_done=lambda rc, lines: self.after_run(make_tail, password, rc, lines))

    def after_run(self, make_tail: TailBuilder, password: str, rc: int | None,
                  lines: list[str]) -> None:
        """If vfioctl refused at a gate: show its words, re-run on EVET."""
        tail = make_tail(None)
        command = gates.command_of(tail)
        flag = gates.refusal(command, tail, rc, lines)
        if flag is None or command is None:
            return
        body = Text()
        body.append("vfioctl'in kendi çıktısı:\n\n", style="bold")
        for line in lines[-30:]:
            body.append_text(Text.from_ansi(line))
            body.append("\n")
        if command.path in gates.PLAIN_VT_GATES:
            body.append("\n" + gates.own_tty() + "\n", style="yellow")
        body.append(f"\nOnaylarsanız aynı komut {flag} ile yeniden koşar.",
                    style="bold")

        def answered(yes: bool | None) -> None:
            if yes:
                self.request_run(lambda pw: make_tail(pw) + [flag], password,
                                 confirmed=True)
        self.push_screen(ConfirmScreen(f"vfioctl onay istiyor ({flag})", body,
                                       "Onaylamak için EVET yazın:"), answered)

    def set_status(self, text: str, style: str = "") -> None:
        self.query_one("#status", Static).update(Text(text, style=style))

    # -- actions ----------------------------------------------------------

    def action_copy(self) -> None:
        command = self.selected
        if command is not None:
            self.copy_to_clipboard(shlex.join(redact(self.argv_for(command))))
            self.notify("Komut panoya kopyalandı")

    def action_run(self) -> None:
        command = self.selected
        if command is None:
            return
        if self._busy:
            self.notify("Bir komut zaten koşuyor", severity="warning")
            return
        if not command.read_only:
            self.notify("Bu komut bayraksız doğrudan koşmaz; Enter ile formunu "
                        "açın.", severity="warning")
            return
        self.request_run(lambda pw: list(command.path))

    def action_stop(self) -> None:
        if self._run is None:
            return
        force = self._stop_sent
        if self._run.stop(force=force):
            self._stop_sent = True
            self.set_status("SIGKILL gönderildi" if force
                            else "SIGTERM gönderildi — yine durmazsa s'ye bir daha bas",
                            "yellow")

    @work(exclusive=True, group="run")
    async def execute(self, argv: list[str],
                      cleanup: Callable[[], None] | None = None,
                      on_done: Callable[[int | None, list[str]], None] | None = None,
                      ) -> None:
        self.query_one(TabbedContent).active = "tab-run"
        log = self.query_one("#output", RichLog)
        log.clear()
        line = f"$ {shlex.join(redact(argv))}"
        self.query_one("#run-line", Static).update(Text(line, style="bold"))
        log.write(Text(line, style="bold"))
        record = self.history.begin(argv)
        run = Run(argv)
        rc: int | None = None
        output: list[str] = []
        try:
            try:
                await run.start()
            except OSError as exc:
                log.write(Text(f"başlatılamadı: {exc}", style="red"))
                self.set_status("başlatılamadı", "red")
                return
            self._run = run
            self.set_status(f"koşuyor — pid {run.pid}", "cyan")
            async for line in run.lines():
                log.write(Text.from_ansi(line))
                record.write(line)
                output.append(line)
            rc = await run.wait()
            self.set_status(f"bitti — rc={rc}", "green" if rc == 0 else "red")
        finally:
            if run.proc is not None and run.proc.returncode is None:
                run.stop(force=True)
            if cleanup is not None:
                cleanup()
            self.history.finish(record, rc)
            self._run = None
            self._busy = False
            self._stop_sent = False
            self.refresh_history()
        if on_done is not None:
            on_done(rc, output)

    # -- history ----------------------------------------------------------

    def refresh_history(self) -> None:
        table = self.query_one("#history-table", DataTable)
        table.clear()
        for entry in self.history.entries():
            rc = entry.get("rc")
            table.add_row(entry.get("started", "?"),
                          "—" if rc is None else str(rc),
                          shlex.join(entry.get("argv", [])),
                          key=entry.get("log"))

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        path = Path(str(event.row_key.value))
        log = self.query_one("#output", RichLog)
        log.clear()
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            log.write(Text(f"kayıt okunamadı: {exc}", style="red"))
        else:
            log.write(Text(f"# {path}", style="dim"))
            for line in text.splitlines():
                log.write(Text.from_ansi(line))
        self.query_one("#run-line", Static).update(Text(f"# {path.name}", style="dim"))
        self.query_one(TabbedContent).active = "tab-run"

    def on_unmount(self) -> None:
        if self._run is not None:
            self._run.stop(force=True)


def main() -> None:
    VfioctlTUI().run()


if __name__ == "__main__":
    main()
