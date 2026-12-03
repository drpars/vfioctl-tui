"""The form for any vfioctl command, generated from spec.py.

No Textual here, so the mapping is testable on its own. A command's form has
one field per option of every parser on the way to it: the root (`--profile`),
the `guest` namespace (`--name`, `--disk`) for guest commands, and the command
itself. Nothing is hand-listed, so a flag vfioctl gains -- spec.py is read
from `vfioctl schema` at start -- appears in the form without anyone touching
this file.

The field *kind* is decided by rules over the schema, not per flag: a domain
name (schema type `domain_name`, or selftest's --domain) gets a picker,
`--password` a masked input that becomes `--password-file` at run time
(secret.py), a `--x/--no-x` pair a three-way select, a flag with `choices` a
select of them, an `int` an integer input, any other flag with a value a text
input, the rest a checkbox. Labels are the flags themselves; the explanation
next to each is vfioctl's own help line from the schema, so the TUI keeps no
copy of it.

Empty fields send nothing: what runs is exactly what the preview shows, and
vfioctl's own validation has the last word.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import spec

SECRET_FLAG = "--password"
PASSWORD_FILE_FLAG = "--password-file"
# A domain name the schema types as plain `str` (guest's --name is typed
# `domain_name` and needs no entry here).
DOMAIN_FLAGS = {(("selftest",), "--domain")}


@dataclass(frozen=True)
class FormField:
    scope: tuple[str, ...]
    option: spec.Option
    kind: str  # text | int | choice | switch | pair | secret | domain

    @property
    def flag(self) -> str:
        return self.option.flags[0]

    @property
    def key(self) -> str:
        return " ".join(self.scope) + ":" + self.flag

    @property
    def widget_id(self) -> str:
        return "f-" + re.sub(r"[^a-z0-9-]", "-", self.key.lower())

    @property
    def label(self) -> str:
        if self.option.is_pair:
            return " / ".join(self.option.flags)
        return self.flag + (f" {self.option.metavar}" if self.option.takes_value else "")


def scopes(command: spec.Command) -> list[tuple[str, ...]]:
    """Every parser from the root down to this command."""
    out: list[tuple[str, ...]] = [()]
    for i in range(1, len(command.path)):
        out.append(command.path[:i])
    out.append(command.path)
    return out


def _kind(scope: tuple[str, ...], o: spec.Option) -> str:
    if o.type == "domain_name" or (scope, o.flags[0]) in DOMAIN_FLAGS:
        return "domain"
    if o.flags[0] == SECRET_FLAG:
        return "secret"
    if o.is_pair:
        return "pair"
    if not o.takes_value:
        return "switch"
    if o.choices:
        return "choice"
    return "int" if o.type == "int" else "text"


def help_line(f: FormField) -> str:
    """What the form says under a field: vfioctl's own help and default."""
    if f.kind == "secret":
        return ("maskeli: ps çıktısına düşmez; 0600 geçici dosyaya yazılır, "
                "--password-file ile verilir, koşu bitince silinir")
    parts = [f.option.help or ""]
    if f.option.shown_default:
        parts.append(f"(boş: {f.option.shown_default})")
    if f.option.hidden:
        parts.append("(vfioctl --help'te gizli)")
    return " ".join(p for p in parts if p)


def fields(command: spec.Command) -> list[FormField]:
    return [FormField(scope, o, _kind(scope, o))
            for scope in scopes(command)
            for o in spec.command(*scope).options]


def problems(command: spec.Command, values: dict[str, str | bool]) -> list[str]:
    """What keeps the form from running. Only what the TUI itself causes:
    vfioctl's rules are vfioctl's, and its refusal is shown, not predicted."""
    out = []
    secret = next((f for f in fields(command) if f.kind == "secret"), None)
    if secret is not None:
        pw_file = secret.key.split(":")[0] + ":" + PASSWORD_FILE_FLAG
        if values.get(secret.key) and str(values.get(pw_file, "")).strip():
            out.append(f"{SECRET_FLAG} ile {PASSWORD_FILE_FLAG} birlikte verilmez")
    return out


def build_argv(command: spec.Command, values: dict[str, str | bool],
               password_file: str | None) -> list[str]:
    """vfioctl arguments (without the vfioctl prefix) for these values.

    A filled secret field becomes `--password-file <password_file>`; the
    caller passes the real temp file at run time, a placeholder for preview.
    """
    parts: dict[tuple[str, ...], list[str]] = {s: [] for s in scopes(command)}
    for f in fields(command):
        value = values.get(f.key, "")
        if f.kind == "switch":
            if value is True:
                parts[f.scope].append(f.flag)
        elif f.kind == "pair":
            if value == "on":
                parts[f.scope].append(f.option.flags[0])
            elif value == "off":
                parts[f.scope].append(f.option.flags[1])
        elif f.kind == "secret":
            if value and password_file:
                parts[f.scope] += [PASSWORD_FILE_FLAG, password_file]
        else:
            text = str(value).strip()
            if text:
                parts[f.scope] += [f.flag, text]
    argv: list[str] = list(parts[()])
    for scope in scopes(command)[1:]:
        argv += [scope[-1], *parts[scope]]
    return argv


def secret_value(command: spec.Command, values: dict[str, str | bool]) -> str:
    for f in fields(command):
        if f.kind == "secret":
            return str(values.get(f.key, ""))
    return ""
