"""Keep Context Kit up to date in the background, using the scheduler each system already has.

The job wakes every hour and runs `kit.py tick`, which only works when an update is due.
A computer that was asleep therefore catches up within the hour.
"""
from hashlib import sha256
import os
from pathlib import Path
import plistlib
import re
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
TOKEN = re.compile(r"[A-Za-z0-9_-]{20,200}")


def label(root=ROOT):
    """One job per folder, so two companies on one computer never collide."""
    return "context-kit-" + sha256(str(root).encode()).hexdigest()[:10]


def call(args, text=None, check=True):
    result = subprocess.run(args, input=text, capture_output=True, text=True, timeout=60)
    if check and result.returncode:
        raise RuntimeError(f"Your system refused the background job ({Path(args[0]).name}). "
                           + (result.stderr or result.stdout).strip()[:200])
    return result


def command(root=ROOT):
    return [sys.executable, str(root / "kit.py"), "tick"]


def _agent(root):
    return Path.home() / "Library" / "LaunchAgents" / (label(root) + ".plist")


def plist(root=ROOT):
    log = str(root / "private" / "update.log")
    return plistlib.dumps(dict(Label=label(root), ProgramArguments=command(root), WorkingDirectory=str(root),
                               StartInterval=3600, RunAtLoad=True, ProcessType="Background",
                               StandardOutPath=log, StandardErrorPath=log, Umask=0o077))


def _task(root):
    # pythonw keeps a console window from flashing up every hour.
    exe = Path(sys.executable)
    quiet = exe.with_name("pythonw.exe")
    return subprocess.list2cmdline([str(quiet if quiet.exists() else exe), str(root / "kit.py"), "tick"])


def _cron(root, add):
    current = call(["crontab", "-l"], check=False)
    lines = [x for x in (current.stdout if not current.returncode else "").splitlines() if not x.endswith("# " + label(root))]
    if add:
        log = shlex.quote(str(root / "private" / "update.log"))
        job = f"cd {shlex.quote(str(root))} && {shlex.join(command(root))} >> {log} 2>&1"
        lines.append("17 * * * * " + job.replace("%", r"\%") + "  # " + label(root))
    call(["crontab", "-"], "\n".join(lines) + "\n")


def install(root=ROOT):
    if sys.platform == "darwin":
        path = _agent(root)
        path.parent.mkdir(parents=True, exist_ok=True)
        call(["launchctl", "bootout", f"gui/{os.getuid()}/{label(root)}"], check=False)
        path.write_bytes(plist(root))
        call(["launchctl", "bootstrap", f"gui/{os.getuid()}", str(path)])
    elif os.name == "nt":
        call(["schtasks", "/Create", "/F", "/SC", "HOURLY", "/TN", label(root), "/TR", _task(root)])
    else:
        _cron(root, True)


def remove(root=ROOT):
    if sys.platform == "darwin":
        call(["launchctl", "bootout", f"gui/{os.getuid()}/{label(root)}"], check=False)
        _agent(root).unlink(missing_ok=True)
    elif os.name == "nt":
        if installed(root):
            call(["schtasks", "/Delete", "/F", "/TN", label(root)])
    elif installed(root):
        _cron(root, False)


def installed(root=ROOT):
    if sys.platform == "darwin":
        return _agent(root).exists()
    try:
        if os.name == "nt":
            return not call(["schtasks", "/Query", "/TN", label(root)], check=False).returncode
        return label(root) in call(["crontab", "-l"], check=False).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


# The Notion secret for unattended updates. It never appears on a command line.

def _secret(root):
    return root / "private" / "notion.secret"


def remember(token, root=ROOT):
    if not TOKEN.fullmatch(token):
        raise ValueError("The Notion secret looks incomplete. Copy it again.")
    if sys.platform == "darwin":
        call(["security", "-i"], f'add-generic-password -U -a context-kit -s {label(root)} -w "{token}"\n')
        if recall(root) != token:
            raise RuntimeError("Could not save the Notion secret in your Keychain.")
        return "your Mac Keychain"
    if os.name == "nt":
        out = call(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                    "[Console]::In.ReadLine() | ConvertTo-SecureString -AsPlainText -Force | ConvertFrom-SecureString"],
                   token + "\n").stdout.strip()
        _secret(root).write_text(out, encoding="ascii")
        return "private/notion.secret, encrypted for your Windows account"
    fd = os.open(_secret(root), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(token)
    return "private/notion.secret, readable only by your user"


def recall(root=ROOT):
    """The saved secret, or an empty string."""
    try:
        if sys.platform == "darwin":
            return call(["security", "find-generic-password", "-a", "context-kit", "-s", label(root), "-w"], check=False).stdout.strip()
        if not _secret(root).exists():
            return ""
        if os.name == "nt":
            return call(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                         "$s = [Console]::In.ReadLine() | ConvertTo-SecureString; "
                         "[Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))"],
                        _secret(root).read_text(encoding="ascii") + "\n", check=False).stdout.strip()
        return _secret(root).read_text().strip()
    except (OSError, subprocess.TimeoutExpired):
        return ""


def forget(root=ROOT):
    if sys.platform == "darwin":
        call(["security", "delete-generic-password", "-a", "context-kit", "-s", label(root)], check=False)
    _secret(root).unlink(missing_ok=True)
