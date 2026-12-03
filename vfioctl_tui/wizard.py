"""The "Windows kur" wizards: what each asks and the argv it builds.

No Textual here, so the mapping is testable on its own. There are three modes
of one vfioctl round (`guest build`), each a Mode:

  qcow2   install onto a new disk image (mode 1).
  nvme    install onto a physical NVMe controller (--system-nvme, mode 2).
          The drive is wiped; vfioctl's --confirm-wipe gate is answered by the
          app's two-step confirmation, never by a field here.
  adopt   define a domain around a drive that already carries a system
          (--system-nvme --adopt). Nothing is installed or written to it.

Each mode is an ordered subset of spec.py's flags for `guest` + `guest build`:

  * steps name the flags the user is walked through, with hand-written labels.
  * not_in_wizard names the flags deliberately left out, each with a reason.
  * Everything else lands in the "Gelişmiş" step automatically, built from
    spec.py. A flag vfioctl gains therefore shows up there without anyone
    touching this file -- tests/test_wizard.py checks, mode by mode, that the
    three sets cover the two commands exactly, so nothing goes missing silently.

Which flags an adopting round refuses or ignores is vfioctl's (guest/build.py
cmd_build, 88a4827, read 2026-11-29): --confirm-wipe, --setup, --debloat and
--disable-defender are refused; the installing flags (--user, --locale,
--win-iso …) are read only after the adopting round has already returned.

What the wizard sends is exactly what the summary shows. Main-step fields are
pre-filled with the values the 112th vfioctl session used, and those values
are *sent*, not assumed: the TUI never relies on a default it cannot see.
Advanced fields start empty, and an empty field sends nothing.

Pick lists come from vfioctl's JSON, read by the screen before it opens
(wizard_screen.Choices): the vCPU steps and the memory range from `doctor
--json` (guest_limits, D2), the NVMe controllers from `inventory --json` (D3),
the Windows editions from `guest images --json` once an ISO is picked (D5).
A field whose list could not be read falls back to typing.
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
    kind: str           # text | int | switch | pair | iso | secret | pick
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


@dataclass(frozen=True)
class Mode:
    key: str
    title: str
    steps: tuple[Step, ...]
    not_in_wizard: dict[str, str]
    # Must be filled before the summary: without a tty vfioctl refuses rather
    # than asks, so the wizard says it first and says it plainly.
    required: tuple[str, ...]
    fixed: tuple[str, ...] = ()   # `guest build` flags this mode always sends
    note: str = ""                # the summary page's word on what happens


# -- fields shared by the modes ----------------------------------------------

NAME = Field("--name", "Misafirin adı (libvirt domain)", "text", GUEST,
             "win11-test", "Disk imajı adı izler: ~/.images/<ad>.qcow2 (başka "
             "yol: Gelişmiş'te --disk). Aynı ad tanımlıysa vfioctl reddeder; "
             "üzerine yazmak için Gelişmiş'te --force.")
WIN_ISO = Field("--win-iso", "Windows kurulum ISO'su", "iso",
                help="Otomatik: vfioctl İndirilenler'de kendisi arar. ISO "
                     "seçilirse içindeki sürümler okunur.")
IMAGE_NAME = Field("--image-name", "Windows sürümü (ISO'daki imaj adı)", "pick",
                   initial="Windows 11 Pro",
                   help="Liste ISO seçilince ISO'nun kendisinden okunur "
                        "(vfioctl guest images); ISO'da olmayan adı vfioctl "
                        "reddeder.")
MEMORY = Field("--memory", "Bellek (MiB)", "int", initial="8192")
VCPU = Field("--vcpu", "vCPU", "pick", initial="8")
# vfioctl's own gate (K14) refuses a controller the host stands on, whatever
# is picked or typed here; the list only saves the look-up.
SYSTEM_NVME = Field("--system-nvme", "NVMe denetleyicisi", "pick",
                    help="Liste vfioctl inventory'den: ✓ bedelsiz, ! host bir "
                         "işlevini kaybeder. Host'un üstünde durduğu diski "
                         "vfioctl reddeder.")
SECURE_BOOT = _sw("--secure-boot", "Secure Boot anahtarlarını kur",
                  "virt-fw-vars gerekir.")
HOST_SMBIOS = _sw("--host-smbios", "Host'un SMBIOS kimliğini yaz",
                  "Windows bu makinenin lisansıyla etkinleşir; sudo ister.")

WINDOWS_STEP = Step("Windows", (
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
))
OPTIONS_STEP = Step("Seçenekler", (
    SECURE_BOOT,
    HOST_SMBIOS,
    _sw("--debloat", "Önyüklü uygulamaları kaldır, telemetriyi kıs"),
    _sw("--disable-defender", "Windows Defender'ı kapat"),
    _sw("--setup", "Kurulum bitince misafir betiklerini de sür"),
))

# Left out of every mode.
_ALWAYS_OUT: dict[str, str] = {
    "--password": "ps çıktısında görünür; maskeli giriş --password-file'a gider",
    "--password-file": "TUI maskeli girişten kendisi üretir",
    # A consent, not a setting: vfioctl asks it when --force would drop a
    # domain whose system is on a physical drive, and refuses without a tty.
    # The app's two-step confirmation shows that output and adds the flag on
    # EVET (gates.py) -- a checkbox here would answer a question unread.
    "--confirm-undefine": "onay: --force sistemi NVMe'de olan bir domain'i "
                          "kaldıracaksa vfioctl sorar; TUI çıktısını gösterip "
                          "EVET'le ekler",
}
_NVME_REFUSES = "--system-nvme ile birlikte verilmez (vfioctl reddeder)"
_ADOPT_REFUSES = "--adopt ile birlikte verilmez (vfioctl reddeder)"
_ADOPT_IGNORES = ("sahiplenen tur kurulum yapmaz: vfioctl bu bayrağı yalnız "
                  "kuran turda okur")

QCOW2 = Mode(
    key="qcow2",
    title="Windows kur (qcow2)",
    steps=(
        # --disk is not a step: since vfioctl d6c5cec (D6) the image follows
        # --name (~/.images/<name>.qcow2), so an empty field is the right
        # answer. Another path is still a Gelişmiş field.
        Step("Kaynak", (NAME, WIN_ISO, IMAGE_NAME)),
        Step("Donanım", (
            MEMORY, VCPU,
            Field("--size", "Disk boyu (qcow2)", "text", initial="64G"),
        )),
        WINDOWS_STEP,
        OPTIONS_STEP,
    ),
    not_in_wizard={
        "--system-nvme": "NVMe yolu — ayrı görev (Windows kur — NVMe diske)",
        "--adopt": "NVMe'deki kurulu sistemi tanımlamak — ayrı görev",
        "--confirm-wipe": "yalnız --system-nvme'nin disk kapısı",
        **_ALWAYS_OUT,
    },
    required=("--user", PASSWORD),
    note="Kurulum 10 dakika ve üstü sürebilir; çıktı Koşu sekmesinde canlı "
         "akar, s ile durdurulur.",
)

NVME = Mode(
    key="nvme",
    title="Windows kur (NVMe disk)",
    steps=(
        Step("Kaynak", (NAME, SYSTEM_NVME, WIN_ISO, IMAGE_NAME)),
        Step("Donanım", (MEMORY, VCPU)),
        WINDOWS_STEP,
        OPTIONS_STEP,
    ),
    not_in_wizard={
        "--disk": _NVME_REFUSES,
        "--size": _NVME_REFUSES + "; boyu diskin kendisi söyler",
        "--adopt": "NVMe'deki kurulu sistemi tanımlamak — ayrı görev",
        # THE GATE IS NEVER A FIELD. vfioctl prints the drive's model and
        # serial and refuses without a tty; the user types EVET over THAT text
        # (app.after_run), and only then is the flag added. Nothing before the
        # refusal changes state -- read gate by gate in gates.py.
        "--confirm-wipe": "onay: vfioctl silinecek diskin modelini ve serisini "
                          "basıp durur; TUI o metni gösterip EVET'le ekler",
        **_ALWAYS_OUT,
    },
    required=("--system-nvme", "--user", PASSWORD),
    note="BU TUR DİSKİ SİLER. vfioctl önce silinecek diskin modelini ve "
         "serisini basıp duracak; TUI o metni gösterir, EVET yazarsanız "
         "--confirm-wipe ile yeniden koşar. Disk doluysa ve üstünde Windows "
         "varsa aradığınız görev bu değil: NVMe'deki Windows'u tanımla "
         "(--adopt). Kurulum 10 dakika ve üstü sürebilir.",
)

ADOPT = Mode(
    key="adopt",
    title="NVMe'deki Windows'u tanımla (--adopt)",
    steps=(
        Step("Disk", (NAME, SYSTEM_NVME)),
        Step("Donanım", (MEMORY, VCPU)),
        Step("Seçenekler", (SECURE_BOOT, HOST_SMBIOS)),
    ),
    not_in_wizard={
        "--adopt": "bu görevin kendisi: her zaman gönderilir",
        "--disk": _NVME_REFUSES,
        "--size": _NVME_REFUSES,
        "--confirm-wipe": _ADOPT_REFUSES + "; diske yazılmaz",
        "--setup": _ADOPT_REFUSES + "; misafir başlatılmaz",
        "--debloat": _ADOPT_REFUSES,
        "--disable-defender": _ADOPT_REFUSES,
        **{flag: _ADOPT_IGNORES for flag in (
            "--win-iso", "--virtio-iso", "--image-name", "--locale",
            "--timezone", "--hostname", "--user", "--enter-seconds",
            "--timeout", "--gpu-name")},
        **_ALWAYS_OUT,
    },
    required=("--system-nvme",),
    fixed=("--adopt",),
    note="Diske YAZILMAZ: kurulum ortamı takılmaz, cevap dosyası üretilmez, "
         "misafir başlatılmaz. Domain diskin etrafında tanımlanır; açılıp "
         "açılmayacağını ilk başlatma söyler. Geri almak: guest clean "
         "(tanımı kaldırır, diske dokunmaz).",
)

MODES: dict[str, Mode] = {m.key: m for m in (QCOW2, NVME, ADOPT)}


def _options() -> list[tuple[tuple[str, ...], spec.Option]]:
    return [(scope, o) for scope in (GUEST, BUILD)
            for o in spec.command(*scope).options]


def stepped_keys(mode: Mode = QCOW2) -> set[str]:
    return {f.key for s in mode.steps for f in s.fields}


def advanced_fields(mode: Mode = QCOW2) -> tuple[Field, ...]:
    taken = stepped_keys(mode) | set(mode.not_in_wizard)
    out = []
    for scope, o in _options():
        if o.flags[0] in taken:
            continue
        if o.is_pair:
            kind = "pair"
        elif not o.takes_value:
            kind = "switch"
        else:
            kind = "int" if o.type == "int" else "text"
        label = o.flags[0] + (f" {o.metavar}" if o.takes_value else "")
        help = o.help or ""
        if o.shown_default:
            help += f" (boş: {o.shown_default})"
        out.append(Field(o.flags[0], label, kind, scope, help=help.strip(),
                         flags=o.flags))
    return tuple(out)


def all_steps(mode: Mode = QCOW2) -> tuple[Step, ...]:
    return mode.steps + (Step("Gelişmiş", advanced_fields(mode)),)


def all_fields(mode: Mode = QCOW2) -> tuple[Field, ...]:
    return tuple(f for s in all_steps(mode) for f in s.fields)


def initial_values(mode: Mode = QCOW2) -> dict[str, str | bool]:
    return {f.key: f.initial for f in all_fields(mode)}


def has_password(mode: Mode) -> bool:
    return PASSWORD in stepped_keys(mode)


def name_problem(name: str) -> str | None:
    """vfioctl's `domain_name` type (schema; guest/build.py, d6c5cec): the name
    is a path component of the image, so '/' and the empty, '.' and '..' names
    are refused (argparse, rc=2). Said here first, so the user does not walk
    the whole wizard to meet it."""
    if name in ("", ".", "..") or "/" in name:
        return "Misafirin adı: boş, '.', '..' olamaz ve '/' içeremez"
    return None


def memory_problem(value: str | bool, limits: dict | None) -> str | None:
    """vfioctl's own range (doctor --json guest_limits; guard_resources
    refuses below min and above max). Unknown limits: no opinion."""
    rng = (limits or {}).get("memory_mib") or {}
    try:
        mib = int(str(value))
    except ValueError:
        return None
    lo, hi = rng.get("min"), rng.get("max")
    if (lo is not None and mib < lo) or (hi is not None and mib > hi):
        return f"Bellek {lo}–{hi} MiB aralığında olmalı (vfioctl doctor)"
    return None


def missing(values: dict[str, str | bool], mode: Mode = QCOW2,
            limits: dict | None = None) -> list[str]:
    """Human-readable problems that keep the wizard from the summary."""
    labels = {f.key: f.label for f in all_fields(mode)}
    out = [labels[k] for k in mode.required if not str(values.get(k, "")).strip()]
    for problem in (name_problem(str(values.get("--name", NAME.initial)).strip()),
                    memory_problem(values.get("--memory", ""), limits)):
        if problem:
            out.append(problem)
    if has_password(mode) and values.get(PASSWORD, "") != values.get(PASSWORD_AGAIN, ""):
        out.append("Parolalar aynı değil")
    return out


def build_argv(values: dict[str, str | bool], password_file: str | None,
               mode: Mode = QCOW2) -> list[str]:
    """vfioctl arguments (without the vfioctl prefix) for these values."""
    parts: dict[tuple[str, ...], list[str]] = {GUEST: [], BUILD: list(mode.fixed)}
    for f in all_fields(mode):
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
    if password_file and has_password(mode):
        parts[BUILD] += ["--password-file", password_file]
    return ["guest", *parts[GUEST], "build", *parts[BUILD]]
