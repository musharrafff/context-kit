"""Verification history. An append-only log of who checked which record, and when.

Entries are chained by hash so an edited or missing line shows up. That makes the log
tamper-evident for honest teams. It is not proof against someone who rewrites the file.
Nothing here decides that a statement is true. Only a named person can record a check.
"""
from datetime import datetime, timezone
from hashlib import sha256
import json

import access

LOG = "verifications.jsonl"
RESULTS = ("Verified", "Disputed", "Cleared", "Changed")
# Checks recorded outside the reviewer columns. The log is their only home until a sync.
DIRECT = ("Command line", "Workspace", "Fictional example")


def content(row):
    body = row["body"].partition("\n\nTeam notes\n")[0]
    return sha256(json.dumps([row["title"], body]).encode()).hexdigest()[:24]


def _seal(event):
    return sha256(json.dumps({k: v for k, v in event.items() if k != "hash"}, sort_keys=True).encode()).hexdigest()


def read(folder):
    path = folder / LOG
    if not path.exists():
        return []
    try:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    except ValueError:
        raise ValueError(f"The verification log is damaged. Restore {LOG} from a backup.") from None


def intact(events):
    """Position of the first broken entry, or None when the chain holds."""
    last = ""
    for i, e in enumerate(events, 1):
        if e.get("prev") != last or e.get("hash") != _seal(e):
            return i
        last = e["hash"]
    return None


def append(folder, row, result, by, on, source, note="", at=None):
    if result not in RESULTS:
        raise ValueError("Choose Verified or Disputed.")
    events = read(folder)
    event = dict(at=at or datetime.now(timezone.utc).isoformat(timespec="seconds"), record=row["id"], title=row["title"],
                 result=result, by=by, on=on, note=note, source=source, content=content(row),
                 prev=events[-1]["hash"] if events else "")
    event["hash"] = _seal(event)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / LOG).open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    return event


def observe(folder, rows, source):
    """Log reviewer changes made in Notion, a CSV or the workspace since the last build."""
    last, seen = {}, {}
    for e in read(folder):
        last[e["record"]] = e
        if e["result"] == "Verified":
            seen.setdefault(e["record"], set()).add((e["by"], e["on"]))
    for n in rows:
        if n["status"] == "Suggested":
            continue
        pair = (n.get("verified_by", ""), n.get("verified_on", ""))
        old = last.get(n["id"])
        if all(pair):
            if pair not in seen.get(n["id"], ()) or old["result"] in ("Cleared", "Changed"):
                append(folder, n, "Verified", *pair, source)
        elif old and old["result"] == "Verified" and old["source"] not in DIRECT:
            changed = old["content"] != content(n)
            append(folder, n, "Changed" if changed else "Cleared", "", "", source,
                   "The record changed after this check." if changed else "The reviewer fields were emptied.")


def attach(folder, rows):
    """Put the history and an honest state on each row. Call after review_state is set."""
    history = {}
    for e in read(folder):
        history.setdefault(e["record"], []).append(e)
    for n in rows:
        events = history.get(n["id"], [])
        n["history"] = [{k: e[k] for k in ("on", "at", "result", "by", "note", "source")} for e in reversed(events[-20:])]
        if not events:
            continue
        if events[-1]["result"] == "Disputed":
            n["review_state"] = "Disputed"
        elif events[-1]["result"] == "Changed" or (
                n.get("review_state") == "Checked" and events[-1]["content"] != content(n)):
            n["review_state"] = "Changed"


def seed(folder, rows, examples):
    """Fictional checks for the bundled demo. Real workspaces never start with history."""
    if read(folder):
        return
    by_title = {n["title"]: n for n in rows if n["kind"] in access.NOTES}
    for e in sorted(examples, key=lambda e: e["on"]):
        if e["title"] not in by_title:
            continue
        append(folder, by_title[e["title"]], e["result"], e["by"], e["on"], "Fictional example", e.get("note", ""),
               at=e["on"] + "T09:00:00+00:00")


def direct(folder):
    """Reviewer fields from checks that were recorded in the log itself, newest per record."""
    last = {}
    for e in read(folder):
        last[e["record"]] = e
    return {k: dict(verified_by=e["by"], verified_on=e["on"]) for k, e in last.items()
            if e["result"] == "Verified" and e["source"] in DIRECT}


def review(folder, rows, days, source):
    """Fill reviewer fields, extend the log and set review_state and history on every row."""
    import workspace
    observe(folder, rows, source)
    known = direct(folder)
    for n in rows:
        n.update(known.get(n["id"], {}))
        n["review_state"] = workspace.review_state(n, days)
    attach(folder, rows)


def text(history):
    """The history as plain lines for a Notion column."""
    return "\n".join(" ".join(filter(None, [e["on"] or e["at"][:10], e["result"], e["by"] and "by " + e["by"],
                                            e["note"] and "- " + e["note"]])) for e in history)


def timeline(rows, size=8):
    events = [dict(id=n["id"], title=n["title"], **e) for n in rows for e in n.get("history", ())]
    return sorted(events, key=lambda e: e["at"], reverse=True)[:size]
