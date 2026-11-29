"""Read vfioctl's command-line surface from its own --help.

Only the `usage:` block is parsed, and only for flag names and whether they
take a value -- the help prose is for people. The parser checks itself: every
`--flag` that appears in the usage block must land in exactly one Option, or
parse_usage() raises instead of returning a quietly short answer.
"""

from __future__ import annotations

import re
import subprocess

_BRACKET = re.compile(r"\[([^\[\]]+)\]")
_FLAG = re.compile(r"--[A-Za-z0-9][A-Za-z0-9-]*")
_SUBCOMMANDS = re.compile(r"\{([A-Za-z0-9_,-]+)\}")

Opt = tuple[tuple[str, ...], bool]  # (flags, takes_value)


class SurfaceError(RuntimeError):
    pass


def usage_block(help_text: str) -> str:
    start = help_text.find("usage:")
    if start < 0:
        raise SurfaceError("no 'usage:' in help output")
    return help_text[start:].split("\n\n", 1)[0]


def parse_usage(help_text: str) -> frozenset[Opt]:
    block = usage_block(help_text)
    options: list[Opt] = []
    for m in _BRACKET.finditer(block):
        parts = [p.strip() for p in m.group(1).split("|")]
        if not all(p.startswith("--") for p in parts):
            continue  # [-h], or something that is not an option
        parsed = [(p.split()[0], len(p.split()) > 1) for p in parts]
        if (len(parsed) == 2 and not parsed[0][1] and not parsed[1][1]
                and parsed[1][0] == "--no-" + parsed[0][0][2:]):
            options.append(((parsed[0][0], parsed[1][0]), False))
        else:
            options.extend(((flag,), value) for flag, value in parsed)

    seen = [f for flags, _ in options for f in flags]
    expected = _FLAG.findall(block)
    if sorted(seen) != sorted(expected):
        raise SurfaceError(
            f"usage parse is incomplete: found {sorted(expected)}, parsed {sorted(seen)}"
        )
    return frozenset(options)


def subcommands(help_text: str) -> list[str]:
    m = _SUBCOMMANDS.search(usage_block(help_text))
    return m.group(1).split(",") if m else []


_OPT_HEAD = re.compile(r"^  (-\S.*?)(?:\s{2,}(.*))?$")


def option_help(help_text: str) -> dict[str, str]:
    """flag -> its line from the `options:` section, for display only.

    Best effort by design: a flag this misses simply shows no explanation.
    Nothing is decided from this text, unlike parse_usage().
    """
    out: dict[str, str] = {}
    start = help_text.find("\noptions:\n")
    if start < 0:
        return out
    current: list[str] = []
    text: list[str] = []

    def flush() -> None:
        if current and text:
            for flag in current:
                out[flag] = " ".join(text)

    for line in help_text[start + len("\noptions:\n"):].splitlines():
        if not line.strip():
            break
        m = _OPT_HEAD.match(line)
        if m:
            flush()
            current = _FLAG.findall(m.group(1))
            text = [m.group(2).strip()] if m.group(2) else []
        elif line.startswith("   "):
            text.append(line.strip())
    flush()
    return out


def help_text(argv: list[str]) -> str:
    return _help(argv)


def _help(argv: list[str]) -> str:
    out = subprocess.run(
        argv + ["--help"], capture_output=True, text=True, timeout=30,
        stdin=subprocess.DEVNULL, check=True,
    )
    return out.stdout


def live_surface(vfioctl: list[str]) -> dict[tuple[str, ...], frozenset[Opt]]:
    """Walk the installed vfioctl: every command path -> its options."""
    result: dict[tuple[str, ...], frozenset[Opt]] = {}

    def walk(path: tuple[str, ...]) -> None:
        text = _help(vfioctl + list(path))
        result[path] = parse_usage(text)
        for sub in subcommands(text):
            walk(path + (sub,))

    walk(())
    return result
