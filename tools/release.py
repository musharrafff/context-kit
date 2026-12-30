"""Build a local preview or package an explicitly reviewed, clean HEAD.

    python3 tools/release.py --preview -o ../context-kit-preview.zip
    python3 tools/release.py --reviewed FULL_COMMIT_ID -o ../context-kit.zip

Review the public contents manually before distribution. The checks below
catch common leaks, but cannot determine whether arbitrary prose is public.
"""
import argparse
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = (
    ".gitignore", "ADAPT.md", "AGENTS.md", "CLAUDE.md", "EXAMPLES.md", "LICENSE", "README.md",
    "Start.command", "Start.bat", "Live.command", "Live.bat",
    "Update.command", "Update.bat", "install.sh", "install.ps1",
    "MakeHuman demo.html", "MakeHuman workspace.html",
    "briefs.py", "bring.py", "engine.py", "home.py", "recall.py", "intelligence.py", "kit.py",
    "access.py", "factory.py", "intake.py", "stack.py", "mcp_server.py", "schedule.py", "verify.py",
    "notion.py", "updates.py", "workspace.py", "settings.json", "intelligence.md",
    "agents/jobs/collect.md", "agents/jobs/connect.md", "agents/jobs/improve.md",
    "examples/stack/stack.json", "examples/stack/settings.json", "examples/stack/items.jsonl",
    "factories/run.md", "factories/template.md", "factories/call-prep.md", "factories/call-prep-tests.md",
    "examples/factories/call-prep-tests.md",
    "agents/audit.md", "agents/marketing.md", "agents/sales.md",
    "docs/map.jpg", "docs/agents.md", "docs/PRD.md", "docs/operations.md", "docs/reference.md",
    "skills/context-kit/SKILL.md", "examples/demo-checks.json", ".github/workflows/ci.yml",
    "demo/contacts.csv", "demo/editorial-review.md",
    "demo/inkharbor-decision.md", "demo/inkharbor-discovery.md",
    "demo/kilnpost-decision.md", "demo/kilnpost-discovery.md",
    "demo/papertern-discovery.md", "demo/papertern-review.md",
    "demo/sales-playbook.md", "demo/sprigline-checkpoint.md",
    "demo/sprigline-discovery.md", "demo/compass-integration.md",
    "demo/compass-pricing.md", "demo/compass-privacy.md",
    "examples/contacts.csv", "examples/discovery.md",
    "obsidian/main.js", "obsidian/manifest.json",
    "ui/map.html", "ui/workspace.html", "ui/hub.html", "tools/release.py",
    "hub.py", "store.py", "corpus.py", "docs/hub.md", "docs/notion.md", "Hub.command", "Hub.bat",
    "examples/tessolane/drive-leadership/documents.jsonl", "examples/tessolane/gong/calls.jsonl", "examples/tessolane/hubspot/companies.jsonl",
    "examples/tessolane/hubspot/contacts.jsonl", "examples/tessolane/hubspot/deals.jsonl", "examples/tessolane/hubspot/notes.jsonl",
    "examples/tessolane/linear/issues.jsonl", "examples/tessolane/linear/projects.jsonl", "examples/tessolane/notion/campaigns.jsonl",
    "examples/tessolane/notion/goals.jsonl", "examples/tessolane/notion/meetings.jsonl", "examples/tessolane/notion/tasks.jsonl",
    "examples/tessolane/notion/wiki.jsonl", "examples/tessolane/shared-inbox/emails.jsonl", "examples/tessolane/slack/threads.jsonl",
    "examples/tessolane/webflow/items.jsonl", "examples/tessolane/zendesk/tickets.jsonl",
)
TEST = re.compile(r"tests/test_[A-Za-z0-9_]+\.py")
PREFIX = "context-kit/"
PREVIEW = "context-kit-preview/"
LEAK = re.compile(
    r"\b(?:ntn_|secret_|gh[pousr]_|github_pat_|sk-)[\w-]{12,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\bBearer\s+[\w.-]{16,}"
    r"|\bNOTION_(?:TOKEN|PARENT_ID)[\"']?\s*[:=]\s*[\"']?[\w.-]{8,}"
    r"|https?://(?:[\w.-]+\.)?notion\.(?:so|site|com)/[^\s\"']*[a-f0-9-]{32,}"
    r"|https?://(?:localhost|127\.0\.0\.1):\d+/[\w-]+"
    r"|(?<![\w.])(?:/Users/|/home/|[A-Z]:[\\/]+Users[\\/]+)[\w.-]+", re.I)
EMAIL = re.compile(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)")
PAYLOAD = re.compile(r"""<script\b[^>]*\btype=["']application/json["'][^>]*>(.*?)</script>""", re.S | re.I)


def check_demo(name, text):
    payloads = PAYLOAD.findall(text)
    if len(payloads) != 1:
        raise ValueError(f"Expected one embedded dataset in {name}")
    graph = json.loads(payloads[0])
    if (not isinstance(graph, dict) or graph.get("demo") is not True
            or graph.get("company") != "MakeHuman" or graph.get("source", "Demo") != "Demo"
            or graph.get("connected") or graph.get("homeUrl") or graph.get("issues")
            or not isinstance(graph.get("nodes"), list)
            or any(not isinstance(n, dict) or n.get("native") or n.get("notes")
                   or str(n.get("id", "")).startswith("notion-") for n in graph["nodes"])):
        raise ValueError(f"Expected offline fictional MakeHuman data in {name}")


def check(name, data):
    if name.endswith(".jpg"):
        # Pictures are reviewed by eye. Reject embedded camera or author details.
        if not data.startswith(b"\xff\xd8") or any(tag in data for tag in (b"Exif\0\0", b"http://ns.adobe.com/xap")):
            raise ValueError(f"Unexpected picture data in {name}")
        return
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise ValueError(f"Invalid UTF-8 in {name}") from None
    unsafe = LEAK.search(text)
    if not text.strip() or "\0" in text or unsafe:
        raise ValueError(f"Unsafe or empty public file: {name}")
    for domain in EMAIL.findall(text.lower()):
        if not domain.endswith((".example", ".invalid", ".test")) and domain not in (
                "example.com", "example.org", "example.net"):
            raise ValueError(f"Unexpected email address in {name}")
    if name == "settings.json":
        cfg = json.loads(text)
        if (not isinstance(cfg, dict) or cfg.get("company") != "" or cfg.get("review_model")
                or any(re.search(r"token|secret|password|notion|api_key", key, re.I) for key in cfg)):
            raise ValueError("Expected blank company and model in settings.json")
    if name.startswith("MakeHuman "):
        check_demo(name, text)
    if name in ("ui/map.html", "ui/workspace.html") and text.count("__DATA__") != 1:
        raise ValueError(f"Expected an unpopulated template in {name}")


def manifest(names):
    files = set(PUBLIC) | {name for name in names if TEST.fullmatch(name)}
    missing = (files | {"tests/test_release.py"}) - set(names)
    if missing:
        raise ValueError("Missing public files: " + ", ".join(sorted(missing)))
    if len({name.lower() for name in files}) != len(files):
        raise ValueError("Case collision in public files")
    return sorted(files)


def regular(path, directory=False):
    info = path.lstat()
    # Also reject Windows junctions on Python versions without Path.is_junction.
    if (getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)):
        raise ValueError(f"Unsafe path: {path.name}")


def preview(root):
    for folder in {Path(name).parent for name in (*PUBLIC, "tests/test_release.py")}:
        regular(root / folder, directory=True)
    names = [name for name in PUBLIC if os.path.lexists(root / name)]
    names.extend("tests/" + p.name for p in (root / "tests").iterdir())
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        archive.comment = b"LOCAL PREVIEW ONLY - DO NOT DISTRIBUTE"
        for name in manifest(names):
            path = root / name
            regular(path)
            data = path.read_bytes()
            check(name, data)
            entry = zipfile.ZipInfo(PREVIEW + name)
            entry.create_system = 3
            entry.external_attr = (0o100755 if name.endswith((".command", ".sh")) else 0o100644) << 16
            archive.writestr(entry, data, zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def git(root, *args):
    result = subprocess.run(["git", "--no-optional-locks", "--no-replace-objects", *args],
                            cwd=root, capture_output=True, env={**os.environ, "GIT_NO_LAZY_FETCH": "1"})
    if result.returncode:
        raise ValueError(f"Local git {args[0]} failed")
    return result.stdout


def clean(root, reviewed):
    if (not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", reviewed)
            or git(root, "rev-parse", "HEAD").decode().strip() != reviewed):
        raise ValueError("Supply the full reviewed commit ID at HEAD")
    if git(root, "status", "--porcelain", "--untracked-files=normal", "--ignore-submodules=none"):
        raise ValueError("Distribution requires a clean working tree and index")


def distribution(root, reviewed):
    clean(root, reviewed)
    listing = git(root, "ls-tree", "-rz", reviewed, "--", *PUBLIC, "tests")
    modes = {}
    for row in listing.split(b"\0"):
        if row:
            header, path = row.split(b"\t", 1)
            modes[path.decode(errors="replace")] = header.split()[0]
    files = manifest(modes)
    for name in files:
        if modes[name] not in (b"100644", b"100755") or (
                name.endswith((".command", ".sh")) and modes[name] != b"100755"):
            raise ValueError(f"Invalid committed file mode: {name}")
    data = git(root, "archive", "--format=zip", "--prefix=" + PREFIX, reviewed, "--", *files)
    expected = {PREFIX + name for name in files}
    folders = {str(parent) + "/" for name in expected for parent in PurePosixPath(name).parents if str(parent) != "."}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for entry in archive.infolist():
            if entry.filename in folders and entry.file_size == 0:
                folders.remove(entry.filename)
                continue
            if entry.filename not in expected or stat.S_ISLNK(entry.external_attr >> 16):
                raise ValueError("Unexpected archive entry")
            expected.remove(entry.filename)
            check(entry.filename[len(PREFIX):], archive.read(entry))
        if expected:
            raise ValueError("Incomplete git archive")
    clean(root, reviewed)
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", action="store_true", help="local working tree only")
    mode.add_argument("--reviewed", metavar="COMMIT", help="full reviewed HEAD hash")
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.output.suffix.lower() != ".zip":
            raise ValueError("Output must end in .zip")
        data = preview(ROOT) if args.preview else distribution(ROOT, args.reviewed)
        with args.output.open("xb") as output:
            output.write(data)
    except (ValueError, OSError, zipfile.BadZipFile) as error:
        parser.error(str(error))
    print("Local preview only. Do not distribute." if args.preview else f"Reviewed commit {args.reviewed}")
    print(args.output)


if __name__ == "__main__":
    main()
