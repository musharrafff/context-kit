#!/bin/sh
# Context Kit installer for Mac and Linux. Safe to run again to upgrade.
#   curl -fsSL https://raw.githubusercontent.com/musharrafff/context-kit/main/install.sh | sh
# It downloads the public code, keeps any existing private folder, and opens guided setup.
set -eu
repo="${CONTEXT_KIT_REPO:-musharrafff/context-kit}"
target="${CONTEXT_KIT_HOME:-$HOME/Context Kit}"
url="${CONTEXT_KIT_URL:-https://github.com/$repo/archive/refs/heads/main.zip}"

if ! command -v python3 >/dev/null 2>&1 || ! python3 -I -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
    echo "Context Kit needs Python 3.10 or newer."
    echo "Install it from https://www.python.org/downloads/ and run this again."
    exit 1
fi
case "$url" in *OWNER/*)
    echo "This copy has no GitHub address yet. Set CONTEXT_KIT_REPO=account/context-kit and run it again."
    exit 1 ;;
esac

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
echo "Downloading Context Kit"
curl -fsSL "$url" -o "$work/kit.zip"
python3 -I - "$work/kit.zip" "$target" <<'PY'
import pathlib, shutil, sys, zipfile
source, target = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
KEEP = {"private", "preview", "dist"}
if target.exists() and any(target.iterdir()) and not (target / "kit.py").is_file():
    sys.exit(f"{target} exists and is not Context Kit. Set CONTEXT_KIT_HOME to another folder.")
with zipfile.ZipFile(source) as archive:
    files = [i for i in archive.infolist() if not i.is_dir()]
    if len({i.filename.split("/")[0] for i in files}) != 1 or not any(i.filename.endswith("/kit.py") for i in files):
        sys.exit("The download is not a Context Kit package.")
    for item in files:
        parts = item.filename.split("/")[1:]
        # Company data and generated copies are never touched.
        if not parts or parts[0] in KEEP or any(p in ("", ".", "..") or "\\" in p or ":" in p for p in parts):
            continue
        path = target.joinpath(*parts)
        path.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(item) as src, path.open("wb") as out:
            shutil.copyfileobj(src, out)
        path.chmod(0o755 if path.suffix in (".command", ".sh") else 0o644)
PY
echo "Installed in $target"
cd "$target"
if [ "${CONTEXT_KIT_SETUP:-yes}" = "yes" ] && [ -r /dev/tty ]; then
    exec python3 kit.py start </dev/tty
fi
echo "Open Start.command in that folder to set up your company."
