"""The Textual application.

F0 scope: every command is listed, but only the flagless read-only ones run;
the rest wait for F1's forms and two-step confirmation. Before anything runs,
the exact command line is on screen (and `c` copies it).
"""

from __future__ import annotations

import os
import shlex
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

from . import spec
from .history import History, redact
from .runner import Run

ENV_VFIOCTL = "VFIOCTL_TUI_VFIOCTL"


def vfioctl_argv() -> list[str]:
    """How to call vfioctl. Overridable for tests and for a checkout."""
    return shlex.split(os.environ.get(ENV_VFIOCTL, "vfioctl"))


class CommandItem(ListItem):
    def __init__(self, command: spec.Command):
        self.command = command
        label = command.name if command.read_only else f"{command.name}  ·F1"
        super().__init__(Label(label))
        if not command.read_only:
            self.add_class("pending")


class VfioctlTUI(App):
    TITLE = "vfioctl-tui"
    CSS = """
    #command-list { width: 30; border-right: solid $panel; }
    CommandItem.pending Label { color: $text-muted; }
    #preview { height: auto; padding: 0 1; background: $boost; }
    #summary { height: auto; padding: 0 1; color: $text-muted; }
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
        with TabbedContent(initial="tab-commands"):
            with TabPane("Komutlar", id="tab-commands"):
                with Horizontal():
                    yield ListView(*(CommandItem(c) for c in spec.runnable()),
                                   id="command-list")
                    with Vertical():
                        yield Static(id="preview")
                        yield Static(id="summary")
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
        self.query_one("#command-list", ListView).focus()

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
            note += " — formu F1'de gelecek; şimdilik koşmaz"
        self.query_one("#summary", Static).update(Text(note))

    def on_list_view_highlighted(self, event: ListView.Highlighted) -> None:
        if isinstance(event.item, CommandItem):
            self.show_command(event.item.command)

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        self.action_run()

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
            self.notify("Bu komutun formu F1'de gelecek; F0 yalnız okuma komutlarını koşar.",
                        severity="warning")
            return
        self._busy = True
        self.query_one(TabbedContent).active = "tab-commands"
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
    async def execute(self, argv: list[str]) -> None:
        log = self.query_one("#output", RichLog)
        log.clear()
        log.write(Text(f"$ {shlex.join(redact(argv))}", style="bold"))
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
        self.query_one(TabbedContent).active = "tab-commands"

    def on_unmount(self) -> None:
        if self._run is not None:
            self._run.stop(force=True)


def main() -> None:
    VfioctlTUI().run()


if __name__ == "__main__":
    main()
