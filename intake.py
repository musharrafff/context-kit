"""Staging area for agents that collect company context from other tools.

An agent uses the connectors its user already approved, then hands records to this
module. Records wait here until a person approves them. No network access.
"""
from collections import Counter
import csv
from datetime import date
from hashlib import sha256
import json
import re

import access
from briefs import mask
from engine import key as record_key, norm, records
import stack
import workspace

FIELDS = {"source": {"kind", "system", "external_id", "title", "date", "url", "text", "people", "access"},
          "item": {"kind", "type", "system", "external_id", "title", "text", "url", "date", "status", "owner", "team",
                   "stage", "priority", "due", "next_step", "people", "links", "access"},
          "contact": {"kind", "system", "email", "name", "company", "role", "access"}}
MAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
CONTACTS = "contacts-from-agents.csv"


def _line(record, field, size, required=False):
    value = record.get(field, "")
    if not isinstance(value, str) or len(value) > size or any(ord(c) < 32 for c in value) or (required and not value.strip()):
        raise ValueError(f"{field} needs {'1' if required else '0'} to {size} characters on one line.")
    return value.strip()


def validate(record, levels, types=("Account", "Task", "Meeting")):
    if not isinstance(record, dict) or record.get("kind") not in FIELDS:
        raise ValueError('kind must be "source", "item" or "contact".')
    extra = record.keys() - FIELDS[record["kind"]]
    if extra:
        raise ValueError("Unexpected fields: " + ", ".join(sorted(extra)))
    out = dict(kind=record["kind"], system=_line(record, "system", 40, True), access=_line(record, "access", 40))
    if not access.slug(out["system"]):
        raise ValueError("system needs a name such as slack or hubspot.")
    if out["access"]:
        level = access.find(out["access"], levels)
        if not level:
            raise ValueError("access must be one of: " + ", ".join(levels))
        out["access"] = level
    if record["kind"] == "contact":
        out.update(email=_line(record, "email", 200, True).casefold(), name=_line(record, "name", 120),
                   company=_line(record, "company", 120), role=_line(record, "role", 120))
        if not MAIL.fullmatch(out["email"]):
            raise ValueError("email is not a valid address.")
        return out
    text = record.get("text")
    if record["kind"] == "item":
        if record.get("type") not in types:
            raise ValueError("type must be one of: " + ", ".join(types) + ". Add others under kinds in private/settings.json.")
        text = record.get("text") or _line(record, "title", 115, True)
        out.update(type=record["type"], status=_line(record, "status", 60))
        out.update(workspace.validate({k: record.get(k, "") for k in ("owner", "team", "stage", "priority", "due", "next_step")}))
        links = record.get("links", [])
        if (not isinstance(links, list) or len(links) > 200
                or not all(isinstance(v, str) and re.fullmatch(r"[^/\s]+/\S.{0,299}", v) for v in links)):
            raise ValueError('links must be a list such as ["linear/ENG-12"], system name first.')
        out["links"] = list(dict.fromkeys(access.slug(v.partition("/")[0]) + "/" + v.partition("/")[2].casefold() for v in links))
    if not isinstance(text, str) or not text.strip() or len(text) > 40000 or "\0" in text:
        raise ValueError("text needs 1 to 40,000 characters.")
    out.update(external_id=_line(record, "external_id", 300, True), title=_line(record, "title", 115, True),
               date=_line(record, "date", 10), url=_line(record, "url", 2000), text=text.strip())
    if out["date"]:
        try:
            if date.fromisoformat(out["date"]).isoformat() != out["date"]:
                raise ValueError
        except ValueError:
            raise ValueError("date must be YYYY-MM-DD.") from None
    if out["url"] and not re.fullmatch(r"https?://[^\s<>]+", out["url"]):
        raise ValueError("url must start with https://")
    emails = record.get("people", [])
    if not isinstance(emails, list) or len(emails) > 100 or not all(isinstance(e, str) and MAIL.fullmatch(e) for e in emails):
        raise ValueError("people must be a list of email addresses.")
    out["people"] = list(dict.fromkeys(e.casefold() for e in emails))
    return stack.strip(out)


def ident(record):
    name = record["email"] if record["kind"] == "contact" else record["system"].casefold() + "/" + record["external_id"]
    return sha256((record["kind"] + "/" + name).encode()).hexdigest()[:14]


def types(folder):
    settings = stack.peek(folder / "settings.json")
    return stack.types(settings) if settings else ("Account", "Task", "Meeting")


_books = {}


def _book(path):
    """{email: level} of the contacts file, read again only when it changed."""
    stat = path.stat()
    stamp = (str(path), stat.st_mtime_ns, stat.st_size, stat.st_ino)
    if _books.get("stamp") != stamp:
        found = {}
        for _, row in records(path):
            found.setdefault(row.get("email"), []).append(row.get("contactaccess", ""))
        _books.update(stamp=stamp, found=found)
    return _books["found"]


def current(folder, record, hold=None):
    """Levels this record already has, waiting or approved."""
    held = [(hold.get(ident(record), {}) if hold is not None else stack.read(folder / "intake" / (ident(record) + ".json"), {})).get("access", "")]
    if record["kind"] == "item":
        held.append(stack.read(item_path(folder, record), {}).get("access", ""))
    elif record["kind"] == "source" and (saved := folder / "inbox" / path(record)).exists():
        line = re.search(r"(?m)^Access: (.+)$", "\n".join(saved.read_text(encoding="utf-8").splitlines()[:8]))
        held.append(line[1] if line else "")
    elif record["kind"] == "contact" and (book := folder / "inbox" / CONTACTS).exists():
        held += _book(book).get(record["email"], [])
    return held


def settle(folder, record, levels, hold=None):
    """Reading a record again may restrict it, never open it up. A lower level is a request to the admin."""
    asked = record["access"]
    record["access"] = access.strictest([stack.level(folder, record, levels), *current(folder, record, hold)], levels)
    record.pop("asked", None)
    if asked and record["access"] != asked:
        record["asked"] = asked
    return record


def stage(folder, record, levels, hold=None):
    """Validate one record and hold it. The same external ID replaces its earlier version.
    With hold, a dict, it waits there and not in a file. For records whose source the admin already agreed to."""
    record = settle(folder, validate(record, levels, types(folder)), levels, hold)
    stack.withhold(folder, record["system"], ident(record), record.get("title") or record.get("name") or "a contact", record.pop("removed", ()))
    if hold is not None:
        hold[ident(record)] = record
        return ident(record)
    target = folder / "intake"
    target.mkdir(parents=True, exist_ok=True)
    tmp = target / (ident(record) + ".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(tmp.with_suffix(".json"))
    return ident(record)


def pending(folder):
    return {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted((folder / "intake").glob("*.json"))}


def path(record):
    return access.slug(record["system"]) + "/" + ident(record) + ".md"


def item_path(folder, record):
    return folder / "items" / access.slug(record["system"]) / (ident(record) + ".json")


def note(record):
    out = ["# " + record["title"], ""]
    if record["access"]:
        out.append("Access: " + record["access"])
    origin = f"Imported from {record['system']}" + (f", {record['date']}" if record["date"] else "")
    out += [origin, "", record["text"]]
    if record["people"]:
        out += ["", "People", *record["people"]]
    if record["url"]:
        out += ["", record["url"]]
    return "\n".join(out) + "\n"


def report(folder):
    rows = pending(folder)
    lines = [f"{len(rows)} records waiting for approval. Nothing here is in the map yet."]
    for (system, kind), n in sorted(Counter((r["system"], r.get("type", r["kind"]).lower()) for r in rows.values()).items()):
        lines.append(f"  {system}: {n} {kind}{'' if n == 1 else 's'}")
    for key, r in list(rows.items())[:40]:
        name = r["title"] if r["kind"] != "contact" else (r["name"] or r["email"])
        state = "update" if (folder / "inbox" / path(r)).exists() or item_path(folder, r).exists() else "new"
        lines.append(f"  {key}  {state:6}  {r['access'] or 'default level'}  {name}")
        if r.get("asked"):
            lines.append(f"      asks to go from {r['access']} to {r['asked']}. It stays at {r['access']} unless you add --lower {key}")
    if len(rows) > 40:
        lines.append(f"  and {len(rows) - 40} more in private/intake")
    return "\n".join(lines + stack.withheld(folder))


def approve(folder, cfg, systems=None, lower=(), hold=None):
    """Move staged records into the inbox. systems limits this to tools the admin trusts.
    lower names the waiting records the admin agrees to open to more people."""
    rows = {k: r for k, r in (pending(folder) if hold is None else hold).items() if systems is None or access.slug(r["system"]) in systems}
    if not rows:
        return 0, []
    inbox = folder / "inbox"
    inbox.mkdir(exist_ok=True, parents=True)
    known = set()
    names = [norm(a) for a in cfg["aliases"]["email"]]
    for p in inbox.glob("*.csv"):
        if p.name != CONTACTS:
            known |= {next((row[a] for a in names if row.get(a)), "").casefold() for _, row in records(p)}
    book = {}
    if (inbox / CONTACTS).exists():
        book = {row["email"]: row for _, row in records(inbox / CONTACTS)}
    if unknown := set(lower) - {k for k, r in rows.items() if r.get("asked")}:
        raise ValueError("Not waiting for a lower level: " + ", ".join(sorted(unknown)))
    levels = access.names(cfg)
    added, skipped, refs = 0, [], stack.read(folder / "refs.json", {})
    for key, r in rows.items():
        asked = r.pop("asked", "")
        if key in lower:
            r["access"] = asked
        elif hold is None:  # What came straight here was compared with what there is a moment ago.
            r["access"] = access.strictest([r["access"], *current(folder, r)], levels)
        if r["kind"] == "contact":
            if r["email"] in known:
                skipped.append(r["email"])
                continue
            book[r["email"]] = {**r, "contactaccess": r["access"], "collectedfrom": r["system"]}
        elif r["kind"] == "item":
            if stack.read(item_path(folder, r)) != r:
                stack.store(item_path(folder, r), r)
        else:
            refs[stack.ref(r["system"], r["external_id"])] = record_key("source", path(r) + "/0")
            target = inbox / path(r)
            target.parent.mkdir(exist_ok=True)
            text = note(r)
            if not target.exists() or target.read_text(encoding="utf-8") != text:
                target.write_text(text, encoding="utf-8")
        added += 1
    if refs:
        stack.store(folder / "refs.json", refs)
    if book:
        with (inbox / CONTACTS).open("w", encoding="utf-8", newline="") as f:
            out = csv.writer(f)
            out.writerow(["email", "name", "company", "role", "Contact Access", "Collected From"])
            for r in book.values():
                out.writerow([r.get(k, "") for k in ("email", "name", "company", "role", "contactaccess", "collectedfrom")])
    for key in rows if hold is None else ():
        (folder / "intake" / (key + ".json")).unlink()
    return added, skipped
