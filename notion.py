"""Notion REST bridge. Only sync(..., apply=True) writes remote data."""
from datetime import date
import hashlib
import json
import os
import time
import uuid
import access
import verify
from briefs import mask
import workspace
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

# Data source and views API. Append positions use position.after_block.
VERSION = "2026-12-01"
KINDS = ("Contact", "Account", "Source", "Meeting", "Topic", "Brief", "Task")
# Team-owned properties are never part of MANAGED or the sync stamp.
TEAM_FIELDS = {
    "owner": "Owner", "team": "Team", "stage": "Stage", "priority": "Priority",
    "due": "Due", "verified_by": "Verified by", "verified_on": "Verified on",
    "next_step": "Next step", "access": "Access",
}
HISTORY = "Check history"  # Written from the verification log. Outside the sync stamp.
REASONS = "Connection notes"  # Why each connection exists. Written for agents, outside the sync stamp.
ADDED = (*TEAM_FIELDS.values(), HISTORY, REASONS)
SCHEMA = {
    "Name": "title", "Kind": "select", "Status": "select",
    "Context": "rich_text", "Notes": "rich_text", "Origin": "url",
    "Key": "rich_text", "Sync stamp": "rich_text", "Connections": "relation",
    "Owner": "rich_text", "Team": "select", "Stage": "select", "Priority": "select",
    "Due": "date", "Verified by": "rich_text", "Verified on": "date", "Next step": "rich_text",
    "Access": "select", "Check history": "rich_text", "Connection notes": "rich_text",
}
MANAGED = {
    "title": "Name", "kind": "Kind", "status": "Status", "body": "Context",
    "origin": "Origin", "links": "Connections",
}
VIEWS = [(k, k + "s", {"property": "Kind", "select": {"equals": k}})
         for k in ("Task", "Brief", "Contact", "Account", "Source", "Meeting", "Topic")]
VIEWS += [("Changed", "Changed this week", {"timestamp": "last_edited_time", "last_edited_time": {"past_week": {}}}),
          ("Review", "Needs review", {"property": "Status", "select": {"equals": "Review"}}),
          ("Due", "By due date", {"property": "Due", "date": {"is_not_empty": True}}),
          ("Unassigned", "Unassigned tasks", {"and": [
              {"property": "Kind", "select": {"equals": "Task"}},
              {"property": "Owner", "rich_text": {"is_empty": True}}]}),
          ("Verify", "Sources to verify", {"and": [
              {"or": [{"property": "Kind", "select": {"equals": k}} for k in access.NOTES]},
              {"property": "Verified by", "rich_text": {"is_empty": True}}]})]
VIEWS += [(role, role, {"property": "Team", "select": {"equals": role}})
          for role in ("Sales", "Marketing")]
HINTS = {
    400: "Notion rejected the request. Check that the Context Kit properties still have their original names and types.",
    401: "Notion rejected the token. Copy the Internal Integration Secret again from notion.com/my-integrations.",
    403: "The connection is missing a capability. In notion.com/my-integrations enable Read, Update and Insert content.",
    404: "Notion cannot see that page. Open the page, choose ••• then Connections, and add your Context Kit connection.",
    409: "Someone edited the same item during sync. Wait a minute and run it again.",
}


class NotionError(RuntimeError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def _api(method, path, data=None):
    token = os.getenv("NOTION_TOKEN")
    if not token:
        raise RuntimeError("Set NOTION_TOKEN for your private Notion connection.")
    kind = "application/json"
    if isinstance(data, tuple):
        # (file name, bytes) goes out as one multipart file.
        name, content = data
        edge = "context-kit-" + uuid.uuid4().hex
        kind = "multipart/form-data; boundary=" + edge
        payload = (f'--{edge}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                   "Content-Type: text/html\r\n\r\n").encode() + content + f"\r\n--{edge}--\r\n".encode()
    else:
        payload = None if data is None else json.dumps(data, ensure_ascii=False).encode()
    req = Request("https://api.notion.com/v1/" + path, data=payload,
                  headers={"Authorization": "Bearer " + token, "Notion-Version": VERSION,
                           "Content-Type": kind}, method=method)
    # A timeout on a create can mean it already succeeded. Never retry blindly.
    creating = ((method == "POST" and not path.partition("?")[0].endswith("/query"))
                or (method == "PATCH" and path.endswith("/children")))
    for attempt in range(5):
        delay = 2 ** attempt
        try:
            with urlopen(req, timeout=40) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code in (429, 529):
                delay = max(delay, int(exc.headers.get("Retry-After", "1")))
            elif creating or exc.code < 500:
                hint = HINTS.get(exc.code, "Check page access, schema and integration capabilities.")
                raise NotionError(f"{hint} (Notion {method} {path.partition('?')[0]}: HTTP {exc.code})",
                                  exc.code) from exc
        except (URLError, TimeoutError, ConnectionError) as exc:
            if creating:
                raise NotionError("Notion create result unknown. Check the workspace before rerunning.") from exc
        if attempt < 4:
            time.sleep(delay)
    raise NotionError("Cannot reach Notion. Check your internet connection and try again later.")


def _all(path, method="GET", extra=None):
    cursor = None
    while True:
        args = {"page_size": 100, **(extra or {})}
        if cursor:
            args["start_cursor"] = cursor
        result = (_api(method, path, args) if method == "POST"
                  else _api(method, path + "?" + urlencode(args)))
        if (result.get("request_status") or {}).get("type") == "incomplete":
            raise RuntimeError("Notion returned incomplete data. Split large imports into separate workspaces.")
        yield from result["results"]
        if not result.get("has_more"):
            return
        cursor = result["next_cursor"]


def _text(value):
    # Up to 2,000 UTF-16 units per object, including emoji.
    return [{"type": "text", "text": {"content": value[i:i+1000]}}
            for i in range(0, len(value), 1000)]


def _prop(name, value):
    kind = SCHEMA[name]
    if kind == "date":
        return {kind: {"start": value} if value else None}
    if kind == "select":
        return {kind: {"name": value} if value else None}
    if kind == "url":
        return {kind: value or None}
    if kind == "relation":
        return {kind: [{"id": v} for v in value]}
    return {kind: _text(value)}


def _read(page, name):
    prop = page["properties"][name]
    kind = SCHEMA[name]
    value = prop[kind]
    if kind == "date":
        return value["start"][:10] if value else ""  # Workspace dates are calendar days.
    if kind == "select":
        return value["name"] if value else ""
    if kind == "url":
        return value or ""
    if kind == "relation":
        if prop.get("has_more"):
            items = _all(f"pages/{page['id']}/properties/{prop['id']}")
            return [v["relation"]["id"] for v in items]
        return [v["id"] for v in value]
    return "".join(v["plain_text"] if "plain_text" in v else v["text"]["content"] for v in value)


def _hash(value):
    if isinstance(value, list):
        value = sorted(value)
    return hashlib.sha256(json.dumps(value).encode()).hexdigest()[:24]


def _state(folder):
    path = Path(folder) / "notion.json"
    if not path.exists():
        return {}
    state = json.loads(path.read_text(encoding="utf-8"))
    parent = os.getenv("NOTION_PARENT_ID")
    if parent and str(uuid.UUID(parent.strip())) != state["parent"]:
        raise ValueError("This folder belongs to a different Notion parent. Use a new folder.")
    return state


def _save(folder, state):
    path = Path(folder) / "notion.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(path)


def _column(name, options):
    key = {"Team": "teams", "Priority": "priorities", "Stage": "stages", "Access": "levels"}.get(name)
    if key:
        roles = options.get(key) or access.DEFAULTS["levels"]
        return {"select": {"options": [{"name": role} for role in roles]}}
    return {SCHEMA[name]: {}}


def _setup(folder, company, options=None):
    choices = options or workspace.DEFAULTS
    state = _state(folder)
    if state and state["company"] != company:
        raise ValueError("This folder belongs to a different company.")
    if not state:
        if not os.getenv("NOTION_PARENT_ID"):
            raise ValueError("Set NOTION_PARENT_ID to the destination page ID.")
        parent = str(uuid.UUID(os.environ["NOTION_PARENT_ID"].strip()))
        title = company + " — Context Kit"
        # Refuse to adopt an unrelated database or duplicate one after state loss.
        for block in _all(f"blocks/{parent}/children"):
            if block.get("child_database", {}).get("title") == title:
                raise ValueError("Matching database already exists. Restore the original notion.json.")
        schema = {k: _column(k, choices) for k, v in SCHEMA.items() if v != "relation"}
        schema["Kind"]["select"] = {"options": [{"name": k} for k in dict.fromkeys([*KINDS, *choices.get("kinds", ())])]}
        db = _api("POST", "databases", {
            "parent": {"type": "page_id", "page_id": parent},
            "title": _text(title), "initial_data_source": {"properties": schema},
            "description": _text("Use Notes for team observations. Edit Context to override an import. "
                                 "New rows need a Name. Leave Key and Sync stamp alone."),
        })
        state = dict(company=company, parent=parent, database=db["id"],
                     source=db["data_sources"][0]["id"], url=db.get("url", ""))
        _save(folder, state)
    source = state["source"]
    schema = _api("GET", f"data_sources/{source}")["properties"]
    additions = {name: _column(name, choices) for name in ADDED if name not in schema}
    if "Connections" not in schema and not state.get("ready"):
        rel = {"data_source_id": source, "type": "single_property", "single_property": {}}
        additions["Connections"] = {"relation": rel}
    # Refuse incompatible columns before making any changes to an existing database.
    def validate(properties, pending):
        invalid = [k for k, v in SCHEMA.items()
                   if k not in pending and properties.get(k, {}).get("type") != v]
        if invalid or ("Connections" not in pending and
                       properties["Connections"]["relation"]["data_source_id"] != source):
            raise ValueError("Restore the Context Kit schema before syncing: " + ", ".join(invalid or ["Connections"]))
    validate(schema, additions)
    if additions:
        schema = _api("PATCH", f"data_sources/{source}", {"properties": additions})["properties"]
        validate(schema, {})
    if not state.get("ready"):
        state["ready"] = True
        _save(folder, state)
    views = VIEWS
    if options:
        views = [v for v in VIEWS if v[0] not in ("Sales","Marketing")]
        views += [(workspace.view_key(role), role, {"property":"Team","select":{"equals":role}})
                  for role in choices["teams"]]
    if not all(state.get("view_" + k) for k, _, _ in views):
        try:
            for kind, name, rule in views:
                if state.get("view_" + kind):
                    continue
                spec = {"database_id": state["database"], "data_source_id": source,
                        "type": "table", "name": name, "filter": rule}
                if kind == "Changed":
                    spec["sorts"] = [{"timestamp": "last_edited_time", "direction": "descending"}]
                elif kind.startswith("team-") or kind in ("Due", "Sales", "Marketing", "Unassigned"):
                    spec["sorts"] = [{"property": "Due", "direction": "ascending"}]
                state["view_" + kind] = _api("POST", "views", spec)["id"]
                _save(folder, state)
            state["views"] = True
            _save(folder, state)
        except RuntimeError as exc:
            print(f"Optional Notion filtered views unavailable. {exc}")
    print("Notion workspace:", state["url"])
    return state


def check_access(parent):
    """Read-only preflight before anything is created."""
    try:
        ident = str(uuid.UUID(parent.strip()))
    except ValueError:
        raise ValueError("That is not a Notion page link. In Notion use Share, then Copy link.") from None
    page = _api("GET", "pages/" + ident)
    if page.get("archived") or page.get("in_trash"):
        raise ValueError("That Notion page is in the trash. Restore it or choose another page.")
    return page.get("url", "")


def view_url(state, kind):
    view = state.get("view_" + kind)
    base = state.get("url", "")
    return base + "?v=" + view.replace("-", "") if base and view else base or None


def _children(page):
    return [b["id"] for b in _all(f"blocks/{page}/children")]


def _append(page, children, after=None):
    """Append one batch. Verify the exact insertion before claiming its IDs."""
    before = _children(page)
    at = before.index(after) + 1 if after else len(before)
    body = {"children": children}
    if after:
        body["position"] = {"type": "after_block", "after_block": {"id": after}}
    _api("PATCH", f"blocks/{page}/children", body)
    current = _children(page)
    added = current[at:at + len(children)]
    if (len(added) != len(children) or set(added).intersection(before)
            or current != before[:at] + added + before[at:]):
        raise ValueError("The Context Kit home changed during sync. Check the inserted blocks before retrying.")
    return added


ANCHOR = {"object": "block", "type": "callout", "callout": {"rich_text": _text(
    "Open a task to see its owner and evidence. Keep team updates under Team notes below.")}}
TAIL = [{"object": "block", "type": "divider", "divider": {}},
        {"object": "block", "type": "heading_2", "heading_2": {"rich_text": _text("Team notes")}},
        {"object": "block", "type": "paragraph", "paragraph": {"rich_text": _text(
            "Anything below this heading stays as you write it. Sync never edits it.")}}]


def _home_region(state):
    """Only top-level blocks still between the two markers are safe to replace."""
    blocks = list(_all(f"blocks/{state['home']}/children"))
    anchor = state["home_anchor"]
    start = next((i for i, b in enumerate(blocks)
                  if b["id"] == anchor and b["type"] == "callout"), None)
    if start is None:
        raise ValueError("Restore the Context Kit home top callout before syncing.")
    # Older installations stored only the callout ID. Find the original heading once.
    for i, block in enumerate(blocks):
        if block["type"] != "heading_2":
            continue
        text = "".join(t.get("plain_text", t.get("text", {}).get("content", ""))
                       for t in block["heading_2"]["rich_text"])
        if text == "Team notes":
            if i <= start or block["id"] != state.get("home_notes", block["id"]):
                break
            state["home_notes"] = block["id"]
            return {b["id"] for b in blocks[start + 1:i] if not b.get("has_children")}
    raise ValueError("Restore the original Team notes heading below the top callout before syncing.")


def _home(folder, state, title, children):
    """Generated blocks sit between a fixed callout and Team notes. User blocks are never touched."""
    digest = hashlib.sha256(json.dumps([title, children], sort_keys=True).encode()).hexdigest()
    if state.get("home"):
        # A 404 can mean lost access. Only replace a confirmed trashed page.
        page = _api("GET", "pages/" + state["home"])
        if page.get("archived") or page.get("in_trash"):
            for k in [k for k in state if k.startswith("home") and k != "home_changes"]:
                del state[k]
            _save(folder, state)
    if not state.get("home"):
        page = _api("POST", "pages", {"parent": {"type": "page_id", "page_id": state["parent"]},
                                      "properties": {"title": {"title": _text(title)}}})
        state.update(home=page["id"], home_url=page.get("url", ""))
        _save(folder, state)
    if not state.get("home_anchor"):
        if _children(state["home"]):
            raise ValueError("Home setup was interrupted. Check the existing blocks before retrying.")
        ids = _append(state["home"], [ANCHOR] + TAIL)
        state.update(home_anchor=ids[0], home_notes=ids[2], home_blocks=[])
        _save(folder, state)
        print("Notion home:", state["home_url"])

    region = _home_region(state)
    # Checkpoint new IDs before deleting anything. Interrupted cleanup resumes
    # without appending the same content again, even if a block has since moved.
    if state.get("home_hash") != digest:
        old = state.get("home_cleanup", []) + state["home_blocks"]
        added = []
        # The map stays at the top, above the generated text.
        after = state["home_map"] if state.get("home_map") in region else state["home_anchor"]
        for i in range(0, len(children), 90):
            batch = _append(state["home"], children[i:i + 90], after=after)
            added.extend(batch)
            after = added[-1]
            if len(added) < len(children):
                # If a later batch fails, these partial blocks are safe to retire.
                state.setdefault("home_cleanup", []).extend(batch)
                _save(folder, state)
        state.update(home_blocks=added, home_hash=digest,
                     home_cleanup=[b for b in old if b in region])
        _save(folder, state)
        if state["home_cleanup"]:
            region = _home_region(state)
    if state.get("home_cleanup"):
        for old in state["home_cleanup"]:
            if old in region:
                _api("DELETE", "blocks/" + old)
        del state["home_cleanup"]
        _save(folder, state)


def put_map(folder, html, digest):
    """Show the map on the home page as an HTML block, and swap its file when the records change.

    Whoever can open the page can use the map. Only the block created here is ever replaced.
    """
    state = _state(folder)
    if not state.get("home_anchor"):
        return False
    block = state.get("home_map")
    if block:
        try:
            found = _api("GET", "blocks/" + block)
            gone = found.get("archived") or found.get("in_trash")
        except NotionError as exc:
            if exc.code != 404:
                raise
            gone = True
        if gone:
            block = None
        elif state.get("home_map_hash") == digest:
            return False
    content = html.encode()
    if len(content) > 20_000_000:
        raise NotionError("The map is over 20 MB, too large for one upload.")
    name = "context-map.html"
    upload = _api("POST", "file_uploads", {"filename": name, "content_type": "text/html"})["id"]
    _api("POST", f"file_uploads/{upload}/send", (name, content))
    fresh = {"object": "block", "type": "embed",
             "embed": {"type": "file_upload", "file_upload": {"id": upload}}}
    old = None
    if block:
        try:
            _api("PATCH", "blocks/" + block, {"embed": {"file_upload": {"id": upload}}})
        except NotionError as exc:
            if exc.code != 400:
                raise
            # Notion would not swap the file in place. Put the new block beside the old one, then remove it.
            old, block = block, None
    if not block:
        after = old if old and old in _children(state["home"]) else state["home_anchor"]
        block = _append(state["home"], [fresh], after=after)[0]
    state.update(home_map=block, home_map_hash=digest)
    _save(folder, state)
    if old:
        _api("DELETE", "blocks/" + old)
    return True


def _snapshot(state, columns=SCHEMA):
    query = urlencode([("filter_properties", name) for name in SCHEMA if name in columns])
    pages = list(_all(f"data_sources/{state['source']}/query?{query}", "POST"))
    by_id, records = {}, {}
    for page in pages:
        key = _read(page, "Key") or "notion-" + uuid.UUID(page["id"]).hex
        if key in records:
            raise ValueError("Duplicate Key in Notion. Resolve it before syncing.")
        by_id[page["id"]] = key
        records[key] = page
    for key, page in records.items():
        item = {k: _read(page, col) for k, col in MANAGED.items()}
        stamp = _read(page, "Sync stamp")
        native = not _read(page, "Key")
        if native and stamp:
            raise ValueError("A synced row lost its Key. Restore it before syncing.")
        hashes = json.loads(stamp or "{}")
        if hashes and hashes.get("key") != _hash(key):
            raise ValueError("An imported Key was edited. Restore it in Notion before syncing.")
        overrides = [k for k in MANAGED if hashes.get(k) != _hash(item[k])]
        for field, name in TEAM_FIELDS.items():
            item[field] = _read(page, name) if name in page["properties"] else ""
        item["check_history"] = _read(page, HISTORY) if HISTORY in page["properties"] else ""
        item["reasons"] = _read(page, REASONS) if REASONS in page["properties"] else ""
        item["links"] = [by_id[p] for p in item["links"] if p in by_id]
        item["kind"] = item["kind"] or "Source"
        item.update(id=key, url=page["url"], native=native, notes=_read(page, "Notes"),
                    overrides=overrides)
        records[key] = (page, item, hashes)
    return records


def pull(folder):
    """Read all titled records. Notes and original URL are separate from Context and url."""
    state = _state(folder)
    if not state.get("ready"):
        return []
    # Pull also runs *before* setup on an upgrade. Only request existing columns.
    columns = _api("GET", f"data_sources/{state['source']}")["properties"]
    for name in ADDED:
        if name in columns and columns[name]["type"] != SCHEMA[name]:
            raise ValueError(f"Restore the Context Kit schema before syncing: {name}")
    return [n for _, n, _ in _snapshot(state, columns).values() if n["title"]]


def _seeds(node):
    seeds = {}
    for field, name in TEAM_FIELDS.items():
        value = node.get(field, "")
        kind = SCHEMA[name]
        try:
            if not isinstance(value, str) or len(value) > 90000:
                raise ValueError
            if not value.strip():
                value = ""
            elif kind == "select" and (len(value) > 100 or "," in value):
                raise ValueError
            elif kind == "date":
                if date.fromisoformat(value).isoformat() != value:
                    raise ValueError
        except ValueError:
            raise ValueError(f"Check Notion {name} for {node['id']}.") from None
        seeds[field] = value
    return seeds


def _reasons(nodes):
    """One line per connection, in both directions, so an agent reading one row learns where to go next."""
    lines = {i: {} for i in nodes}
    for i, n in nodes.items():
        for other in n["links"]:
            if other in nodes and other != i:
                why = " ".join(((n.get("why") or {}).get(other) or (nodes[other].get("why") or {}).get(i) or "").split())
                for a, b in ((i, other), (other, i)):
                    if not lines[a].get(b):
                        lines[a][b] = f"{nodes[b]['kind']}: {nodes[b]['title']}" + (f" ({why[:200]})" if why else "")
    return {i: "\n".join(list(v.values())[:40]) for i, v in lines.items()}


def _values(node, kinds=KINDS):
    origin = node.get("origin", node.get("url", ""))
    item = {k: node.get(k, "") for k in MANAGED}
    item.update(origin=origin, links=[])
    if (not node["id"] or len(node["id"]) > 1000 or not item["title"]
            or len(item["title"]) > 1000 or len(item["body"]) > 90000
            or len(item["status"]) > 100 or "," in item["status"]
            or item["kind"] not in kinds or len(origin) > 2000
            or (origin and urlsplit(origin).scheme not in ("http", "https"))):
        raise ValueError(f"Check Notion field limits, Kind and source URL for {node['id']}.")
    return item


def ancestors(page):
    """IDs above a page, as far as this connection can see."""
    found = []
    for _ in range(20):
        try:
            parent = _api("GET", "pages/" + page).get("parent") or {}
            while parent.get("type") in ("block_id", "database_id", "data_source_id"):
                kind = parent["type"]
                if parent.get("database_id"):
                    kind = "database_id"
                path = {"block_id": "blocks/", "database_id": "databases/", "data_source_id": "data_sources/"}[kind]
                parent = _api("GET", path + parent[kind]).get("parent") or {}
        except NotionError:
            break
        if parent.get("type") != "page_id" or parent["page_id"] in found:
            break
        page = parent["page_id"]
        found.append(str(uuid.UUID(page)))
    return found


# A level copy mirrors the full workspace. These fields travel both ways.
SHARED = tuple(k for k in TEAM_FIELDS if k != "access") + ("status",)


def _shared(item):
    return {k: item.get(k, "") for k in SHARED if k != "status" or item["kind"] == "Task"}


def harvest(folder):
    """Read a level copy. Returns (rows, edits people made there since the last sync). Read-only."""
    rows = pull(folder)
    state = _state(folder)
    base = state.get("mirror", {})
    edits, seen = {}, {}
    for r in rows:
        if r["native"]:
            continue
        now = _shared(r)
        seen[r["id"]] = now
        if r["id"] in base:
            changed = {k: v for k, v in now.items() if v != base[r["id"]].get(k, "")}
            if changed:
                edits[r["id"]] = changed
    return rows, edits, seen


def sync(nodes, folder, company, apply=False, home=None, options=None, edits=None, mirror=None, extras=None):
    """Publish imports then self-relations. Remote changes take priority per field.

    home(records, changes, link) returns (title, blocks) for the workspace home page.
    edits holds approved team fields per Key, collected from level copies or the check log.
    mirror marks a level copy. It holds the team fields last read there, so an edit made
    during this run is left alone, and records this level may no longer see are taken out.
    extras(state) may add its own pages beside the database and returns link targets for the home page.
    """
    inputs = {n["id"]: n for n in nodes}
    if len(inputs) != len(nodes):
        raise ValueError("Duplicate input IDs.")
    kinds = {*KINDS, *(options or {}).get("kinds", ())}
    values = {k: _values(n, kinds) for k, n in inputs.items() if not n.get("native")}
    seeds = {k: _seeds(inputs[k]) for k in values}
    if len(values) > 10000:
        raise ValueError("Notion connector supports up to 10,000 records per database.")
    if not apply:
        print(f"Preview only. {len(values)} records eligible for Notion. No network access.")
        return list(nodes)
    state = _setup(folder, company, options)
    existing = _snapshot(state)
    if len(set(existing) | set(values)) > 10000:
        raise ValueError("Combined Notion records exceed 10,000. Split this workspace before syncing.")
    ids = {key: page["id"] for key, (page, _, _) in existing.items()}
    reasons = _reasons(inputs)
    created, updated = [], []
    for key, fields in values.items():
        if key in existing:
            continue
        created.append(key)
        hashes = {k: _hash(v) for k, v in fields.items()}
        hashes["key"] = _hash(key)
        props = {col: _prop(col, fields[k]) for k, col in MANAGED.items()}
        props.update({col: _prop(col, seeds[key][k]) for k, col in TEAM_FIELDS.items()
                      if seeds[key][k]})
        history = verify.text(inputs[key].get("history", []))
        if history:
            props[HISTORY] = _prop(HISTORY, history)
        if reasons[key]:
            props[REASONS] = _prop(REASONS, reasons[key])
        props["Key"] = _prop("Key", key)
        props["Sync stamp"] = _prop("Sync stamp", json.dumps(hashes))
        page = _api("POST", "pages", {
            "parent": {"type": "data_source_id", "data_source_id": state["source"]},
            "properties": props})
        ids[key] = page["id"]
        existing[key] = (page, dict(fields, **seeds[key], id=key, url=page["url"], native=False,
                                    notes="", overrides=[], check_history=history, reasons=reasons[key]), hashes)
    result, gone = [], []
    for key, (page, item, hashes) in existing.items():
        if key in values and not item["native"]:
            fields = values[key]
            links = list(dict.fromkeys(i for i in inputs[key]["links"] if i in ids and i != key))
            if len(links) > 100:
                print(f"Notion relation limit for {key}. Extra links remain local.")
            fields["links"] = [ids[i] for i in links[:100]]
            changes, held = {}, inputs[key].get("held", ())
            for field, value in fields.items():
                # A record that lives in another tool is only changed there.
                edited = field in item["overrides"]
                if edited and "status" not in held:
                    continue
                item[field] = links if field == "links" else value
                if edited or _hash(value) != hashes.get(field):
                    col = MANAGED[field]
                    changes[col] = _prop(col, value)
                    hashes[field] = _hash(value)
            stamped = bool(changes)
            wanted = dict((edits or {}).get(key, {}))
            if mirror is not None and key not in created:
                seen = mirror.get(key, {})
                for field, value in _shared(inputs[key]).items():
                    # Leave out fields this level may not see, and edits newer than our read.
                    if field in inputs[key] and item[field] == seen.get(field, ""):
                        wanted[field] = value
                if item["access"] != seeds[key]["access"]:
                    wanted["access"] = seeds[key]["access"]
            wanted.update({f: seeds[key][f] for f in held if f in seeds[key]})
            for field, value in wanted.items():
                if item[field] != value:
                    col = "Status" if field == "status" else TEAM_FIELDS[field]
                    changes[col] = _prop(col, value)
                    item[field] = value
                    if field == "status" and mirror is not None:
                        hashes[field], stamped = _hash(value), True
            history = verify.text(inputs[key].get("history", []))
            if item["check_history"] != history:
                changes[HISTORY] = _prop(HISTORY, history)
            if item["reasons"] != reasons[key]:
                changes[REASONS] = _prop(REASONS, reasons[key])
            if stamped:
                changes["Sync stamp"] = _prop("Sync stamp", json.dumps(hashes))
            if changes:
                _api("PATCH", "pages/" + page["id"], {"properties": changes})
                if key not in created:
                    updated.append(key)
        elif not item["native"]:
            if mirror is not None:
                # Empty the row first, since anyone with this page can restore from its trash.
                blank = {"Name": "Removed", "Context": "", "Notes": "", "Origin": "", "Connections": [], "Next step": "",
                         "Owner": "", "Verified by": "", HISTORY: "", REASONS: ""}
                _api("PATCH", "pages/" + page["id"], {
                    "properties": {k: _prop(k, v) for k, v in blank.items()}, "in_trash": True})
                gone.append(key)
            elif key.startswith("item-") and item["status"] != "Archived":
                # Its tool no longer lists it. Agents searching Notion should not take it for open work.
                _api("PATCH", "pages/" + page["id"], {"properties": {"Status": _prop("Status", "Archived")}})
            continue
        if item["title"]:
            if item["notes"]:
                item["body"] += "\n\nTeam notes\n" + mask(item["notes"])[0]
            result.append({**inputs.get(key, {}), **item})
    if mirror is not None:
        base = state.get("mirror", {})
        state["mirror"] = {}
        for item in result:
            if not item["native"]:
                now, want = _shared(item), _shared(inputs[item["id"]])
                # An edit we did not take over yet keeps its old baseline and is picked up next time.
                state["mirror"][item["id"]] = {
                    k: v if item["id"] in created or v == want[k] or k not in inputs[item["id"]]
                    else base.get(item["id"], {}).get(k, "") for k, v in now.items()}
        _save(folder, state)
        if gone:
            print(f"Took {len(gone)} records out of this copy. Notion keeps page history, so delete them from "
                  "its trash if they were sensitive.")
    active = {n["id"] for n in result}
    for item in result:
        item["links"] = [k for k in item["links"] if k in active]
    if home:
        if created or updated:
            # Kept until the next sync with changes, so reruns stay write-free.
            first = not state.get("home")
            state["home_changes"] = None if first else dict(
                when=date.today().isoformat(), new=len(created), updated=len(updated), removed=0,
                items=[dict(id=k, title=values[k]["title"], change="new" if k in created else "updated")
                       for k in (created + updated)[:8]])
            _save(folder, state)
        urls = {key: page["url"] for key, (page, _, _) in existing.items()}
        more = extras(state) if extras else {}
        def link(target):
            if target.startswith("factory:"):
                return more.get(target)
            return view_url(state, target[5:]) if target.startswith("view:") else urls.get(target)
        title, children = home(result, state.get("home_changes"), link)
        _home(folder, state, title, children)
    return result
