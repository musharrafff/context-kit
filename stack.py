"""The company's own tools, described once and read from then on.

private/stack.json is the blueprint an agent writes after looking at what a company
already uses. Work stays in those tools. This module turns approved records from them
into graph records that link back to the original. Nothing here writes to any tool.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import re
import uuid

import access
import engine  # engine imports this module too, so use its names only inside functions.
import notion
import workspace
from briefs import mask, owner

BUILTIN = ("Account", "Contact", "Source", "Meeting", "Topic", "Brief", "Task")
READERS = ("agent", "notion")
MODES = ("existing", "new")
FIELDS = ("title", "text", "status", "owner", "team", "stage", "priority", "due", "next_step", "date", "url",
          "people", "links", "email", "company", "role")
CODE = re.compile(r"(?<![\w-])[A-Z][A-Z0-9]{1,9}-\d{1,7}(?![\w-])")
LINK = re.compile(r"https?://[^\s<>\"')\]]+")


def read(path, default=None):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


_seen = {}


def peek(path, default=None):
    """The same as read, for looking only. A file that did not change is not read again."""
    try:
        stat = path.stat()
    except OSError:
        return default
    stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
    if _seen.get(str(path), (None,))[0] != stamp:
        if len(_seen) > 50:
            _seen.clear()
        _seen[str(path)] = stamp, read(path, default)
    return _seen[str(path)][1]


def store(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


# Record types

def kinds(cfg):
    """Extra record types this company uses, such as Project, Issue, Campaign or Content."""
    table = cfg.get("kinds", {})
    if not isinstance(table, dict) or len(table) > 12:
        raise ValueError("kinds in settings.json holds up to 12 record types.")
    out = {}
    for name, spec in table.items():
        if not re.fullmatch(r"[A-Z][A-Za-z ]{1,29}", name) or name in BUILTIN:
            raise ValueError(f"Rename the record type {name[:40]!r}. Use letters, start with a capital and avoid built-in names.")
        if not isinstance(spec, dict) or spec.keys() - {"plural", "team", "words", "done", "match_title"}:
            raise ValueError(f"{name} accepts plural, team, words, done and match_title.")
        for field in ("words", "done"):
            if not isinstance(spec.get(field, []), list) or not all(isinstance(w, str) and w.strip() for w in spec.get(field, [])):
                raise ValueError(f"{name}.{field} must be a list of words.")
        if spec.get("team") and spec["team"] not in workspace.options(cfg)["teams"]:
            raise ValueError(f"{name}.team must be one of workspace.teams.")
        out[name] = dict(plural=str(spec.get("plural") or name + "s")[:40], team=spec.get("team", ""),
                         words=[w.casefold() for w in spec.get("words", [])],
                         done=[w.casefold() for w in spec.get("done", [])], match_title=spec.get("match_title") is True)
    return out


def names(cfg):
    """Short names people use for a customer, by the full account name."""
    table = cfg.get("account_names", {})
    if not isinstance(table, dict) or not all(isinstance(v, list) and all(isinstance(w, str) and len(w.strip()) >= 3 for w in v)
                                              for v in table.values()):
        raise ValueError('account_names in settings.json maps a full account name to a list of other names, such as {"Blue Oak Ltd": ["Blue Oak"]}.')
    return {k.casefold(): v for k, v in table.items()}


def types(cfg):
    """What an item record may be. Sources and contacts have their own record format."""
    return ("Account", "Task", "Meeting", *kinds(cfg))


def finished(n, table):
    """Closed work, in the company's own words."""
    return n["status"].casefold() in {*workspace.DONE, *table.get(n["kind"], {}).get("done", [])}


# Blueprint

def ref(system, external_id):
    return access.slug(system) + "/" + external_id.strip().casefold()


def validate(data, cfg):
    if not isinstance(data, dict) or data.keys() - {"workspace", "systems"}:
        raise ValueError("stack.json holds workspace and systems.")
    place = data.get("workspace", {})
    if not isinstance(place, dict) or place.keys() - {"mode", "hub"} or place.get("mode", "existing") not in MODES:
        raise ValueError('workspace.mode is "existing" or "new". hub is the Notion page the team already opens.')
    systems = data.get("systems")
    if not isinstance(systems, list) or not systems:
        raise ValueError("List at least one system.")
    seen, levels = set(), access.names(cfg)
    allowed = {*types(cfg), "Source", "Contact"}
    for s in systems:
        if not isinstance(s, dict) or s.keys() - {"name", "role", "reader", "scope", "every_hours", "collections"}:
            raise ValueError("A system accepts name, role, reader, scope, every_hours and collections.")
        name = s.get("name")
        if not isinstance(name, str) or not access.slug(name) or access.slug(name) in seen:
            raise ValueError("Each system needs its own name.")
        seen.add(access.slug(name))
        if s.get("reader", "agent") not in READERS:
            raise ValueError(f'{name}: reader is "agent" or "notion".')
        if not isinstance(s.get("scope"), str) or not s["scope"].strip():
            raise ValueError(f"{name}: say in scope exactly what may be read.")
        if type(s.get("every_hours", 24)) is not int or not 1 <= s.get("every_hours", 24) <= 8760:
            raise ValueError(f"{name}: every_hours is a whole number from 1 to 8760.")
        if not isinstance(s.get("collections"), list) or not s["collections"]:
            raise ValueError(f"{name}: list the collections to read, such as a board or a pipeline.")
        for c in s["collections"]:
            if not isinstance(c, dict) or c.keys() - {"name", "kind", "source", "fields", "status", "access", "body",
                                                      "since_days", "note"}:
                raise ValueError(f"{name}: a collection accepts name, kind, source, fields, status, access, body, since_days and note.")
            where = f"{name} / {c.get('name', '?')}"
            if not isinstance(c.get("name"), str) or c.get("kind") not in allowed:
                raise ValueError(f"{where}: kind must be one of {', '.join(sorted(allowed))}. Add new ones under kinds in settings.json.")
            if not isinstance(c.get("fields", {}), dict) or c.get("fields", {}).keys() - set(FIELDS):
                raise ValueError(f"{where}: fields maps {', '.join(FIELDS)} to the tool's own names.")
            if not isinstance(c.get("status", {}), dict) or type(c.get("body", False)) is not bool:
                raise ValueError(f"{where}: status maps names to names and body is true or false.")
            if "since_days" in c and (type(c["since_days"]) is not int or c["since_days"] < 1):
                raise ValueError(f"{where}: since_days is a whole number of days.")
            if c.get("access") and not access.find(c["access"], levels):
                raise ValueError(f"{where}: access must be one of {', '.join(levels)}.")
            if s.get("reader") == "notion":
                try:
                    uuid.UUID(str(c.get("source", "")).removeprefix("collection://"))
                except ValueError:
                    raise ValueError(f"{where}: source needs the Notion data source ID.") from None
                if c["kind"] == "Contact" and not c.get("fields", {}).get("email"):
                    raise ValueError(f"{where}: contacts need fields.email.")
    return data


def load(folder, cfg):
    data = read(folder / "stack.json")
    return validate(data, cfg) if data is not None else None


def fingerprint(data):
    return sha256(json.dumps(data["systems"], sort_keys=True).encode()).hexdigest()


def approved(folder, data):
    """The admin approved exactly these systems, collections and scopes."""
    return bool(data) and read(folder / "stack-approved.json", {}).get("fingerprint") == fingerprint(data)


def approve(folder, data):
    store(folder / "stack-approved.json", dict(fingerprint=fingerprint(data), at=stamp()))


def stamp(when=None):
    return (when or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")


# Secrets. The kit keeps the record, never the value, and tells the admin where one was.

SECRETS = "withheld.json"


def strip(record):
    """Remove credential values from every text field. Names what was found in removed."""
    found = set()
    for field in ("title", "text", "page_body", "url", "status", "next_step", "owner", "name", "role", "company"):
        if isinstance(record.get(field), str):
            text, kinds = mask(record[field])
            if kinds:
                record[field] = "" if field == "url" else text
                found |= set(kinds)
    if mask(record.get("external_id", ""))[1]:
        raise ValueError("external_id holds a password or key. Use the tool's own ID.")
    if found:
        record["removed"] = sorted(found)
    return record


def withhold(folder, system, ident, title, kinds):
    """Remember that a secret was left out, for the admin. Forget it once the original is clean."""
    before = peek(folder / SECRETS, {})
    if ident not in before and not kinds:
        return
    log = dict(before)
    log.pop(ident, None)
    if kinds:
        log[ident] = dict(system=system, title=title, found=list(kinds))
    if log != before:
        store(folder / SECRETS, log)


def withheld(folder):
    log = read(folder / SECRETS, {})
    if not log:
        return []
    lines = ["", f"Secrets were left out of {len(log)} record{'' if len(log) == 1 else 's'}. Context Kit never stores them, and no agent will add them for you.",
             "Look at each original. If it holds a real key or password, take it out and replace it, because others may have seen it. If someone needs it, share it yourself in a password manager. Some may be false alarms, and then there is nothing to do."]
    lines += [f"  {r['system']}: {r['title']} ({', '.join(r['found'])})" for r in list(log.values())[:20]]
    return lines + ([f"  and {len(log) - 20} more in private/{SECRETS}"] if len(log) > 20 else [])


def level(folder, record, levels):
    """Level for a record, given what it says itself and what the admin approved for that tool.
    One tool can hold open and restricted folders. An agent that does not say which gets the strictest."""
    system = next((s for s in (peek(folder / "stack.json") or {}).get("systems", []) if access.slug(s["name"]) == access.slug(record["system"])), None)
    kind = record.get("type") or record["kind"].title()
    found = [c for c in system["collections"] if c.get("kind") == kind] or system["collections"] if system else []
    named = [c["access"] for c in found if c.get("access")]
    if not named or record["access"] and len(named) < len(found):
        return record["access"]
    return access.settled(record["access"], named, levels)


def uses_notion(folder):
    data = read(folder / "stack.json") or {}
    return any(s.get("reader") == "notion" for s in data.get("systems", []) if isinstance(s, dict))


def existing(folder):
    """True when the company keeps its own Notion workspace, so no second database is made."""
    data = read(folder / "stack.json") or {}
    return bool(data) and data.get("workspace", {}).get("mode", "existing") == "existing"


def collected(folder, cfg, name, through="", note=""):
    """An agent finished reading one system up to a point in time. The next run starts there."""
    data = load(folder, cfg)
    system = next((s for s in (data or {}).get("systems", []) if access.slug(s["name"]) == access.slug(name)), None)
    if not system:
        raise ValueError("That system is not in stack.json.")
    through = through or stamp()
    try:
        moment = datetime.fromisoformat(through.replace("Z", "+00:00"))
        moment = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError("through must look like 2026-01-31T09:00:00Z.") from None
    if moment > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise ValueError("through cannot be in the future.")
    log = read(folder / "collected.json", {})
    log[access.slug(name)] = dict(through=stamp(moment.astimezone(timezone.utc)), at=stamp(), note=" ".join(note.split())[:300])
    store(folder / "collected.json", log)
    return log[access.slug(name)]


def status(folder, rows=()):
    """Freshness per system. Holds no scope text, so it is safe in every copy."""
    data = read(folder / "stack.json") or {}
    log = read(folder / "collected.json", {})
    count = Counter(access.slug(r["system"]) for r in rows if r.get("system"))
    out = []
    for s in data.get("systems", []):
        slug = access.slug(s["name"])
        last = log.get(slug, {}).get("through", "")
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds() / 3600 if last else None
        # Half a cycle of slack, so a run that starts a little late is not reported.
        out.append(dict(name=s["name"], role=s.get("role", ""), records=count[slug], through=last,
                        every_hours=s.get("every_hours", 24),
                        state="Never read" if age is None else "Stale" if age > 1.5 * s.get("every_hours", 24) else "Current"))
    return out


def plan(folder, cfg):
    """What a collecting agent needs: approved scope, mapping and where the last run stopped."""
    data = load(folder, cfg)
    if not data:
        raise ValueError("No stack.json yet. Follow ADAPT.md to map the company's tools.")
    if not approved(folder, data):
        raise ValueError("The admin has not approved this scope. Ask them to run python3 kit.py stack --approve.")
    fresh = {s["name"]: s for s in status(folder)}
    return [dict(s, reader=s.get("reader", "agent"), last_read_through=fresh[s["name"]]["through"] or None,
                 state=fresh[s["name"]]["state"]) for s in data["systems"]]


# Reading existing Notion databases in place

def _plain(prop):
    """Any Notion property as text."""
    kind = prop["type"]
    v = prop.get(kind)
    if v is None:
        return ""
    if kind in ("title", "rich_text"):
        return "".join(t["plain_text"] for t in v)
    if kind in ("select", "status"):
        return v["name"]
    if kind == "multi_select":
        return ", ".join(x["name"] for x in v)
    if kind == "people":
        return ", ".join(x.get("name") or "" for x in v if x.get("name"))
    if kind in ("created_by", "last_edited_by"):
        return v.get("name") or ""
    if kind == "date":
        return v["start"][:10]
    if kind == "checkbox":
        return "Yes" if v else "No"
    if kind == "unique_id":
        return "-".join(str(x) for x in (v.get("prefix"), v.get("number")) if x is not None)
    if kind == "formula":
        inner = v.get(v["type"])
        return "" if inner is None else inner["start"][:10] if v["type"] == "date" else str(inner)
    if kind == "rollup":
        if v["type"] == "array":
            return ", ".join(filter(None, (_plain(x) for x in v["array"])))
        inner = v.get(v["type"])
        return "" if inner is None else inner["start"][:10] if v["type"] == "date" else str(inner)
    if kind in ("url", "email", "phone_number", "created_time", "last_edited_time", "number"):
        return str(v)
    return ""


def _relation(page, prop):
    if prop.get("has_more"):
        return [v["relation"]["id"] for v in notion._all(f"pages/{page['id']}/properties/{prop['id']}")]
    return [v["id"] for v in prop["relation"]]


def _body(page):
    lines, size = [], 0
    for block in notion._all(f"blocks/{page}/children"):
        text = "".join(t["plain_text"] for t in block.get(block["type"], {}).get("rich_text", []))
        if text:
            lines.append(text)
            size += len(text)
            if size > 30000:
                break
    return "\n".join(lines)[:30000]


def _line(text, size):
    return " ".join("".join(c if ord(c) >= 32 else " " for c in text).split())[:size]


def _row(page, system, spec, cached):
    props, names = page["properties"], spec.get("fields", {})
    title = names.get("title") or next(k for k, p in props.items() if p["type"] == "title")
    missing = [n for v in names.values() for n in (v if isinstance(v, list) else [v]) if n not in props]
    if missing:
        raise ValueError(f"{spec['name']} no longer has the property {missing[0]}. Update fields in stack.json.")
    get = lambda f: _plain(props[names[f]]) if f in names and isinstance(names[f], str) else ""
    many = lambda f: names[f] if isinstance(names.get(f), list) else [names[f]] if f in names else []
    body = cached if cached is not None else _body(page["id"]) if spec.get("body") else ""
    text = [f"{n}: {_plain(props[n])}" for n in many("text") if _plain(props[n])]
    people = []
    for n in many("people"):
        if props[n]["type"] == "people":
            people += [(x.get("person") or {}).get("email") for x in props[n]["people"]]
        else:
            people += re.findall(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+", _plain(props[n]))
    links = [ref(system, i.replace("-", "")) for n in many("links") if props[n]["type"] == "relation" for i in _relation(page, props[n])]
    state = get("status")
    row = dict(type=spec["kind"], system=system, external_id=page["id"].replace("-", ""), collection=spec["name"],
               title=_line(_plain(props[title]), 115), text="\n".join([*text, body]).strip(),
               url=page.get("url", ""), status=_line(spec.get("status", {}).get(state, state), 60), access=spec.get("access", ""),
               people=sorted({p.casefold() for p in people if p}), links=links, edited=page["last_edited_time"], page_body=body,
               date=get("date")[:10], email=get("email").casefold(), company=_line(get("company"), 120), role=_line(get("role"), 120))
    row.update({f: _line(get(f), 1000 if f == "next_step" else 100).replace(",", " /" if f in ("team", "stage", "priority") else ",")
                for f in ("owner", "team", "stage", "priority", "next_step")}, due=get("due")[:10])
    return row


def refresh(folder, cfg):
    """Read the approved Notion databases where they are. Read-only. Keeps the last good copy on failure."""
    data = load(folder, cfg)
    if not data or not any(s.get("reader") == "notion" for s in data["systems"]):
        return []
    if not approved(folder, data):
        raise ValueError("The scope in stack.json changed or was never approved. Run python3 kit.py stack --approve.")
    skipped = []
    for s in data["systems"]:
        if s.get("reader") != "notion":
            continue
        target = folder / "existing" / (access.slug(s["name"]) + ".json")
        old = {r["external_id"]: r for r in read(target, {"rows": []})["rows"]}
        began, rows = datetime.now(timezone.utc), []
        for c in s["collections"]:
            ident = uuid.UUID(str(c["source"]).removeprefix("collection://"))
            extra = {}
            if c.get("since_days"):
                day = (began - timedelta(days=c["since_days"])).date().isoformat()
                extra["filter"] = {"timestamp": "last_edited_time", "last_edited_time": {"on_or_after": day}}
            for page in notion._all(f"data_sources/{ident}/query", "POST", extra):
                if page.get("in_trash") or page.get("archived"):
                    continue
                before = old.get(page["id"].replace("-", ""), {})
                same = before.get("edited") == page["last_edited_time"] and before.get("collection") == c["name"]
                row = _row(page, s["name"], c, before.get("page_body") if same else None)
                if not row["title"] or (row["type"] == "Contact" and "@" not in row["email"]):
                    skipped.append(f"{s['name']} / {c['name']}: a row without a {'title' if not row['title'] else 'valid email'}")
                else:
                    strip(row)
                    if same and before.get("removed"):  # The cached page text is already clean.
                        row["removed"] = sorted({*before["removed"], *row.get("removed", ())})
                    withhold(folder, s["name"], ref(s["name"], row["external_id"]), row["title"], row.get("removed", ()))
                    rows.append(row)
        gone = {ref(s["name"], i) for i in old} - {ref(s["name"], r["external_id"]) for r in rows}
        for i in gone:
            withhold(folder, s["name"], i, "", ())
        store(target, dict(rows=rows, skipped=skipped))
        collected(folder, cfg, s["name"], stamp(began))
    return skipped


# Graph records

def rows(folder, seen=None):
    """Approved items from agents plus rows read from existing Notion databases. seen remembers unchanged files between runs."""
    seen, out, here = {} if seen is None else seen, [], set()
    for name, stat in engine.files(folder / "items"):
        if name.count("/") == 1 and name.endswith(".json"):
            here.add(name)
            stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino)
            if seen.get(name, (None,))[0] != stamp:
                seen[name] = stamp, read(folder / "items" / name)
            out.append(seen[name][1])
    for gone in seen.keys() - here:
        del seen[gone]
    for p in sorted((folder / "existing").glob("*.json")):
        out += read(p)["rows"]
    examples = folder / "items.jsonl"  # Fictional demo only.
    if examples.exists():
        out += [json.loads(line) for line in examples.read_text(encoding="utf-8").splitlines() if line.strip()]
    return out


def ident(row):
    if row["type"] == "Account":
        return engine.key("account", row["title"])
    if row["type"] == "Contact":
        return engine.key("contact", row["email"])
    prefix = "source-" if row["type"] in access.NOTES else "item-"
    return prefix + sha256(ref(row["system"], row["external_id"]).encode()).hexdigest()[:14]


def merge(nodes, folder, cfg, paths=None, demo=False, seen=None):
    """Add records from the company's tools to the imported ones. Returns how many links lead nowhere yet."""
    known, table, found = types(cfg), kinds(cfg), rows(folder, seen)
    levels = access.names(cfg)
    index = dict(read(folder / "refs.json", {}))
    index.update({ref(r["system"], r["external_id"]): ident(r) for r in found})
    dangling = 0
    systems = (read(folder / "stack.json") or {}).get("systems", [])
    called = {access.slug(s["name"]): s["name"] for s in systems}
    # Calls and threads an agent staged are files here. Say which tool they came from.
    for origin, i in read(folder / "refs.json", {}).items():
        if i in nodes:
            nodes[i].update(system=called.get(origin.partition("/")[0], origin.partition("/")[0]))
    states = {}
    for s in systems:
        for c in s["collections"]:
            for theirs, ours in c.get("status", {}).items():
                states[access.slug(s["name"]), c["kind"], theirs.casefold()] = ours
    for r in found:
        if "collection" not in r:  # The Notion reader has already mapped its own.
            r = dict(r, status=states.get((access.slug(r["system"]), r["type"], r.get("status", "").casefold()), r.get("status", "")))
        kind = r["type"]
        if kind not in known and kind not in ("Source", "Contact"):
            continue  # The type was removed from settings.
        i = ident(r)
        about = "\n".join(filter(None, [r.get("text", ""), f"Date: {r['date']}" if r.get("date") else "",
                                        *(["People", *r["people"]] if r.get("people") else [])]))
        n = engine.node(kind, i, r["title"], about or r["title"], status=r.get("status") or ("Example" if demo else "Review" if kind in access.EVIDENCE else "Open"),
                 url=r.get("url", ""))
        if kind == "Contact":
            n["body"] = "\n".join(filter(None, [r["email"], r.get("role"), r.get("company"), r.get("text")]))
            if r.get("company"):
                a = engine.key("account", r["company"])
                nodes.setdefault(a, engine.node("Account", a, r["company"], f"Organization in {r['system']}: {r['company']}"))
                n["links"], n["why"] = [a], {a: f"Listed at {r['company']} in {r['system']}"}
        if kind in ("Account", "Contact") and i in nodes:
            # A CRM record enriches the person or company already imported from a file.
            n = nodes[i]
            if r.get("text") and r["text"] not in n["body"]:
                n["body"] += "\n\n" + r["text"]
            n["url"] = n["url"] or r.get("url", "")
        n.update({f: owner(r[f]) if f == "owner" else r[f] for f in ("owner", "team", "stage", "priority", "due", "next_step") if r.get(f)})
        n.update(system=r["system"], ref=r["external_id"])
        if r.get("edited"):
            n["modified"] = r["edited"][:10]
        # An item exists only in its tool. An account or contact may also have fields people keep here.
        work = ("owner", "team", "stage", "priority", "due", "next_step")
        n["held"] = [*work, "status"] if n["id"].startswith("item-") else sorted({*n.get("held", ()), *(f for f in work if r.get(f))})
        if r.get("access"):
            n["access"] = access.strictest([n.get("access", ""), r["access"]], levels)
        nodes[i] = n
        if paths is not None:
            paths.setdefault(i, []).append(f"{r['system']} / {r['external_id']}")
    for r in found:
        n = nodes.get(ident(r))
        for target in r.get("links", []) if n else []:
            other = index.get(target.casefold())
            if other and other in nodes and other != n["id"]:
                if other not in n["links"]:
                    n["links"].append(other)
                n.setdefault("why", {}).setdefault(other, f"Linked in {r['system']}")
            else:
                dangling += 1
    return dangling


def mentions(items):
    """Look up work items named in text by their code, their link or, where asked, their full title."""
    codes = {n["ref"].upper(): n for n in items if n.get("ref") and CODE.fullmatch(n["ref"].upper())}
    urls = {n["url"].rstrip("/"): n for n in items if n.get("url")}

    def look(found, links):
        for code in found:
            if code in codes:
                yield codes[code], f"Mentions {code}"
        for url in links:
            if url in urls:
                yield urls[url], "Links to it"
    return look


def references(text):
    """The codes and links in a text, for look() above."""
    return CODE.findall(text), [url.rstrip("/.,;") for url in LINK.findall(text)]


def report(folder, cfg):
    data = load(folder, cfg)
    if not data:
        return "No stack.json yet. An agent writes it by following ADAPT.md."
    mode = data.get("workspace", {}).get("mode", "existing")
    lines = ["Notion: " + ("your existing boards stay as they are. The context area sits beside them." if mode == "existing" else "a new Context Kit database."),
             "Scope: " + ("approved." if approved(folder, data) else "NOT approved yet. Review it below, then run python3 kit.py stack --approve.")]
    found = rows(folder)
    state = {s["name"]: s for s in status(folder)}
    count = Counter((access.slug(r["system"]), r["type"]) for r in found)
    graph = read(folder / "graph.json", {"nodes": []})["nodes"]
    count.update((access.slug(n["system"]), n["kind"]) for n in graph if n.get("system") and n["kind"] in ("Source", "Contact") and not n.get("ref"))
    waiting = Counter(access.slug(read(p)["system"]) for p in (folder / "intake").glob("*.json"))
    for s in data["systems"]:
        fresh = state[s["name"]]
        lines.append(f"\n{s['name']}" + (f", {s['role']}" if s.get("role") else ""))
        lines.append(f"  Reads: {s['scope']}")
        lines.append(f"  {'Read directly from Notion' if s.get('reader') == 'notion' else 'Read by your agent'} every {s.get('every_hours', 24)} hours. "
                     f"{fresh['state']}" + (f", through {fresh['through']}." if fresh["through"] else ".")
                     + (f" {waiting[access.slug(s['name'])]} records wait for approval." if waiting[access.slug(s["name"])] else ""))
        for c in s["collections"]:
            lines.append(f"  {c['name']} becomes {c['kind']}. {count[(access.slug(s['name']), c['kind'])]} records. "
                         f"Visible to {c.get('access') or access.options(cfg)['default']}." + (f" Note: {c['note']}" if c.get("note") else ""))
    nodes = {}
    dangling = merge(nodes, folder, cfg)
    if dangling:
        lines.append(f"\n{dangling} links point at records that are not collected yet.")
    for p in sorted((folder / "existing").glob("*.json")):
        gone = Counter(read(p).get("skipped", []))
        lines += [f"Skipped {n}: {what}" for what, n in gone.items()]
    return "\n".join(lines + withheld(folder))
