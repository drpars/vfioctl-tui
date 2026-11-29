"""The Textual application.

Tabs: Menü (tasks, the default face), Komutlar (every command; the expert
view), Koşu (the live output of whatever runs), Geçmiş.

F1 scope: the menu's "Windows kur (qcow2)" wizard runs; in Komutlar only the
flagless read-only commands run, the rest wait for F2's forms and two-step
confirmation. Before anything runs, the exact command line is on screen.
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

from . import secret, spec, wizard
from .history import History, redact
from .runner import Run
from .wizard_screen import WizardScreen

ENV_VFIOCTL = "VFIOCTL_TUI_VFIOCTL"


def vfioctl_argv() -> list[str]:
    """How to call vfioctl. Overridable for tests and for a checkout."""
    return shlex.split(os.environ.get(ENV_VFIOCTL, "vfioctl"))


class CommandItem(ListItem):
    def __init__(self, command: spec.Command):
        self.command = command
        label = command.name if command.read_only else f"{command.name}  ·F2"
        super().__init__(Label(label))
        if not command.read_only:
            self.add_class("pending")


# (id, label, phase it arrives in; None = available now)
TASKS: tuple[tuple[str, str, str | None], ...] = (
    ("windows-qcow2", "Windows kur — qcow2 disk imajına", None),
    ("windows-nvme", "Windows kur — NVMe diske", "F4"),
    ("manage", "Misafiri yönet", "F2"),
    ("devices", "Cihazı misafire ver / geri al (USB, NVMe, kart)", "F3"),
    ("host", "Host kurulumu", "F2"),
    ("acceptance", "Kabul testi", "F4"),
)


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
    CommandItem.pending Label, TaskItem.pending Label { color: $text-muted; }
    #preview { height: auto; padding: 0 1; background: $boost; }
    #summary { height: auto; padding: 0 1; color: $text-muted; }
    #run-line { height: auto; padding: 0 1; background: $boost; }
    #status { height: 1; padding: 0 1; }
    #output { height: 1fr; }
    """
    BINDINGS = [
        Binding("r", "run", "Koştur"),
        Binding("s", "stop", "Durdur"),
        Binding("c", "copy", "Komutu kopyala"),
        Binding("q", "quit", "Çık"),
    ]

    def __init__(self, history: History | None = None):
        super().__init__()
        self.history = history or History()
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
        note = command.summary
        if not command.read_only:
            note += " — formu F2'de gelecek; şimdilik koşmaz"
        self.query_one("#summary", Static).update(Text(note))

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if isinstance(event.item, CommandItem):
            self.show_command(event.item.command)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        if isinstance(event.item, TaskItem):
            self.open_task(event.item)
        else:
            self.action_run()

    # -- menu tasks -------------------------------------------------------

    def open_task(self, item: TaskItem) -> None:
        if item.phase is not None:
            self.notify(f"Bu görev {item.phase}'de gelecek.", severity="warning")
            return
        if self._busy:
            self.notify("Bir komut zaten koşuyor", severity="warning")
            return
        if item.task_id == "windows-qcow2":
            self.push_screen(WizardScreen(vfioctl_argv()), self.wizard_done)

    def wizard_done(self, result: tuple[dict, str] | None) -> None:
        if result is None:
            return
        values, password = result
        pw_file = secret.write_password(password)
        argv = vfioctl_argv() + wizard.build_argv(values, str(pw_file))
        self._busy = True
        self.execute(argv, cleanup=lambda: secret.remove(pw_file))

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
            self.notify("Bu komutun formu F2'de gelecek; şimdilik yalnız okuma "
                        "komutları koşar.", severity="warning")
            return
        self._busy = True
        self.execute(self.argv_for(command))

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
                      cleanup: Callable[[], None] | None = None) -> None:
        self.query_one(TabbedContent).active = "tab-run"
        log = self.query_one("#output", RichLog)
        log.clear()
        line = f"$ {shlex.join(redact(argv))}"
        self.query_one("#run-line", Static).update(Text(line, style="bold"))
        log.write(Text(line, style="bold"))
        record = self.history.begin(argv)
        run = Run(argv)
        rc: int | None = None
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
