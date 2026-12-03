"""What the TUI knows about vfioctl's command line: `vfioctl schema`, read live.

`vfioctl schema` (D1, vfioctl 6b71480) walks the same argparse objects that
parse vfioctl's command line, so this table cannot fall behind vfioctl: a flag
vfioctl gains is in the next TUI start's forms without anyone touching this
file. The app loads it at start (use()); tests load the snapshot in
tests/data/schema.json, and tests/test_completeness.py keeps that snapshot
equal to the installed vfioctl's.

What stays hand-written is only what the schema cannot say: READ_ONLY (which
commands `r` may run as is) and the root's label.

A `--x/--no-x` pair (argparse.BooleanOptionalAction) is one Option with two
flags, because it is one setting with three states (on, off, default).
"""

from __future__ import annotations

from dataclasses import dataclass


class SchemaError(RuntimeError):
    pass


@dataclass(frozen=True)
class Option:
    flags: tuple[str, ...]
    metavar: str | None = None  # None: a switch, takes no value
    type: str = "str"           # str | int | bool | domain_name (schema's)
    default: object = None
    choices: tuple[str, ...] | None = None
    help: str | None = None
    hidden: bool = False        # not in vfioctl's --help; still in the form

    @property
    def takes_value(self) -> bool:
        return self.metavar is not None

    @property
    def is_pair(self) -> bool:
        return len(self.flags) == 2 and self.flags[1] == "--no-" + self.flags[0][2:]

    @property
    def shown_default(self) -> str:
        """The default worth telling the user, or ''. A switch's False and an
        empty string are argparse's 'not given', not a value."""
        if self.default in (None, "", False) or not self.takes_value:
            return ""
        return str(self.default)


@dataclass(frozen=True)
class Command:
    path: tuple[str, ...]
    summary: str
    options: tuple[Option, ...] = ()
    runnable: bool = True  # False for the root and the `guest` namespace
    read_only: bool = False

    @property
    def name(self) -> str:
        return " ".join(self.path) or "vfioctl"


# Commands `r` may run as is, with no flag: they write nothing. A hand list on
# purpose -- "writes nothing" is not something argparse knows.
READ_ONLY: frozenset[tuple[str, ...]] = frozenset({
    ("doctor",), ("inventory",), ("profiles",), ("guest", "status"), ("schema",),
})

# Option kinds that take a value (schema `kind`); every other kind is a switch.
# `append` is sent once per form, like `value` -- vfioctl has none today.
_VALUE_KINDS = {"value", "append"}

COMMANDS: tuple[Command, ...] = ()


def _option(o: dict) -> Option:
    flags = tuple(o["flags"])
    takes = o.get("kind") in _VALUE_KINDS
    metavar = (o.get("metavar") or o["dest"].upper()) if takes else None
    choices = o.get("choices")
    return Option(flags, metavar, o.get("type") or "str", o.get("default"),
                  tuple(str(c) for c in choices) if choices else None,
                  o.get("help"), bool(o.get("hidden")))


def parse(doc: dict) -> tuple[Command, ...]:
    """The command table from a `vfioctl schema` document."""
    out: list[Command] = []

    def walk(node: dict, path: tuple[str, ...]) -> None:
        if node.get("positionals"):
            # No form can carry one today (vfioctl has none): say so loudly
            # rather than offer a form that cannot run the command.
            raise SchemaError(f"{' '.join(('vfioctl',) + path)}: konumsal "
                              "argüman var; bu TUI onları göstermiyor")
        subs = node.get("commands") or {}
        summary = "kök seçenekler" if not path else (node.get("help") or "")
        out.append(Command(path, summary, tuple(_option(o) for o in node["options"]),
                           runnable=not subs, read_only=path in READ_ONLY))
        for name, child in subs.items():
            if child is not None:
                walk(child, path + (name,))

    try:
        walk(doc["parser"], ())
    except (KeyError, TypeError) as exc:
        raise SchemaError(f"vfioctl schema okunamadı: {exc!r}") from exc
    return tuple(out)


def use(doc: dict) -> None:
    global COMMANDS
    COMMANDS = parse(doc)


def command(*path: str) -> Command:
    for c in COMMANDS:
        if c.path == path:
            return c
    raise KeyError(" ".join(path))


def runnable() -> list[Command]:
    return [c for c in COMMANDS if c.runnable]


def flags_of(*path: str) -> set[str]:
    return {f for o in command(*path).options for f in o.flags}
