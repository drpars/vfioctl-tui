"""The "Windows kur" wizard, qcow2 path: what it asks and the argv it builds.

No Textual here, so the mapping is testable on its own. The wizard is an
ordered subset of spec.py's flags for `guest` + `guest build`:

  * STEPS name the flags the user is walked through, with hand-written labels.
  * NOT_IN_WIZARD names the flags deliberately left out, each with a reason.
  * Everything else lands in the "Gelişmiş" step automatically, built from
    spec.py. A flag vfioctl gains therefore shows up there without anyone
    touching this file -- tests/test_wizard.py checks the three sets cover the
    two commands exactly, so nothing can go missing silently.

What the wizard sends is exactly what the summary shows. Main-step fields are
pre-filled with the values the 112th vfioctl session used, and those values
are *sent*, not assumed: the TUI never relies on a default it cannot see.
Advanced fields start empty, and an empty field sends nothing.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import spec

GUEST = ("guest",)
BUILD = ("guest", "build")

# Pseudo-field: the masked password. Not a vfioctl flag -- it becomes
# --password-file at run time (see secret.py).
PASSWORD = "password"
PASSWORD_AGAIN = "password-again"


@dataclass(frozen=True)
class Field:
    key: str            # the long flag (or a pseudo key)
    label: str
    kind: str           # text | int | switch | pair | iso | secret
    scope: tuple[str, ...] = BUILD
    initial: str | bool = ""
    help: str = ""
    flags: tuple[str, ...] = ()

    @property
    def widget_id(self) -> str:
        return "f-" + self.key.lstrip("-")


@dataclass(frozen=True)
class Step:
    title: str
    fields: tuple[Field, ...]


def _sw(flag: str, label: str, help: str = "") -> Field:
    return Field(flag, label, "switch", help=help)


STEPS: tuple[Step, ...] = (
    Step("Kaynak", (
        Field("--name", "Misafirin adı (libvirt domain)", "text", GUEST,
              "win11-test", "Aynı ad tanımlıysa vfioctl reddeder; "
              "üzerine yazmak için Gelişmiş'te --force."),
        # Next to the name on purpose: vfioctl's default image path does not
        # follow --name (guest/build.py DEFAULT_DISK, read 2026-11-29; handed
        # over as D6). A new name with no disk path aims at the default
        # guest's image -- refused if a domain holds it, recreated if not.
        Field("--disk", "Disk imajı (qcow2 yolu)", "text", GUEST,
              help="Boş: vfioctl'in varsayılan imajı — bu yol misafirin "
                   "adına göre DEĞİŞMEZ. Yeni adla kuruyorsanız yeni bir yol "
                   "verin (ör. ~/.images/<ad>.qcow2); yol mevcut bir dosyaysa "
                   "silinip yeniden yaratılır."),
        Field("--win-iso", "Windows kurulum ISO'su", "iso",
              help="Otomatik: vfioctl İndirilenler'de kendisi arar."),
        Field("--image-name", "Windows sürümü (ISO'daki imaj adı)", "text",
              initial="Windows 11 Pro",
              help="ISO'daki imajların listesi henüz okunmuyor (D5); "
                   "ad ISO'dakiyle birebir aynı olmalı."),
    )),
    Step("Donanım", (
        Field("--memory", "Bellek (MiB)", "int", initial="8192",
              help="En az 4096; üst sınırı `vfioctl doctor` yazar."),
        Field("--vcpu", "vCPU", "int", initial="8",
              help="Çift sayı, en az 2."),
        Field("--size", "Disk boyu (qcow2)", "text", initial="64G"),
    )),
    Step("Windows", (
        Field("--locale", "Dil", "text", initial="tr-TR"),
        Field("--timezone", "Saat dilimi (Windows adı)", "text",
              initial="Turkey Standard Time"),
        Field("--hostname", "Bilgisayar adı", "text",
              help="Boş: vfioctl'in seçtiği ad."),
        Field("--user", "Kullanıcı adı", "text"),
        Field(PASSWORD, "Parola", "secret",
              help="ps çıktısına düşmez: 0600 geçici dosyaya yazılır, "
                   "--password-file ile verilir, koşu bitince silinir."),
        Field(PASSWORD_AGAIN, "Parola (tekrar)", "secret"),
    )),
    Step("Seçenekler", (
        _sw("--secure-boot", "Secure Boot anahtarlarını kur",
            "virt-fw-vars gerekir."),
        _sw("--host-smbios", "Host'un SMBIOS kimliğini yaz",
            "Windows bu makinenin lisansıyla etkinleşir; sudo ister."),
        _sw("--debloat", "Önyüklü uygulamaları kaldır, telemetriyi kıs"),
        _sw("--disable-defender", "Windows Defender'ı kapat"),
        _sw("--setup", "Kurulum bitince misafir betiklerini de sür"),
    )),
)

NOT_IN_WIZARD: dict[str, str] = {
    "--system-nvme": "NVMe yolu — ayrı sihirbaz (F4)",
    "--adopt": "yalnız --system-nvme ile anlamlı (F4)",
    "--confirm-wipe": "yalnız --system-nvme'nin disk kapısı (F4)",
    "--password": "ps çıktısında görünür; maskeli giriş --password-file'a gider",
    "--password-file": "TUI maskeli girişten kendisi üretir",
}

# The fields that must be filled before the summary: without a tty vfioctl
# refuses rather than asks, so the wizard says it first and says it plainly.
REQUIRED = ("--user", PASSWORD)


def _options() -> list[tuple[tuple[str, ...], spec.Option]]:
    return [(scope, o) for scope in (GUEST, BUILD)
            for o in spec.command(*scope).options]


def stepped_keys() -> set[str]:
    return {f.key for s in STEPS for f in s.fields}


def advanced_fields() -> tuple[Field, ...]:
    taken = stepped_keys() | set(NOT_IN_WIZARD)
    out = []
    for scope, o in _options():
        if o.flags[0] in taken:
            continue
        kind = "pair" if o.is_pair else ("text" if o.takes_value else "switch")
        label = o.flags[0] + (f" {o.metavar}" if o.takes_value else "")
        out.append(Field(o.flags[0], label, kind, scope, flags=o.flags))
    return tuple(out)


def all_steps() -> tuple[Step, ...]:
    return STEPS + (Step("Gelişmiş", advanced_fields()),)


def all_fields() -> tuple[Field, ...]:
    return tuple(f for s in all_steps() for f in s.fields)


def initial_values() -> dict[str, str | bool]:
    return {f.key: f.initial for f in all_fields()}


def missing(values: dict[str, str | bool]) -> list[str]:
    """Human-readable problems that keep the wizard from the summary."""
    labels = {f.key: f.label for f in all_fields()}
    out = [labels[k] for k in REQUIRED if not str(values.get(k, "")).strip()]
    if values.get(PASSWORD, "") != values.get(PASSWORD_AGAIN, ""):
        out.append("Parolalar aynı değil")
    return out


def build_argv(values: dict[str, str | bool], password_file: str | None) -> list[str]:
    """vfioctl arguments (without the vfioctl prefix) for these values."""
    parts: dict[tuple[str, ...], list[str]] = {GUEST: [], BUILD: []}
    for f in all_fields():
        if f.key in (PASSWORD, PASSWORD_AGAIN):
            continue
        value = values.get(f.key, f.initial)
        if f.kind == "switch":
            if value is True:
                parts[f.scope].append(f.key)
        elif f.kind == "pair":
            if value == "on":
                parts[f.scope].append(f.flags[0])
            elif value == "off":
                parts[f.scope].append(f.flags[1])
        else:
            text = str(value).strip()
            if text:
                parts[f.scope] += [f.key, text]
    if password_file:
        parts[BUILD] += ["--password-file", password_file]
    return ["guest", *parts[GUEST], "build", *parts[BUILD]]
