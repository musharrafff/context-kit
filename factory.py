"""Shared jobs in Notion. Someone adds a request, one agent drafts it, a person checks it.

The board and the job instructions are created once beside the context database. After that
they belong to the team. Nothing here changes or deletes a page that already exists.
"""
import re

import notion

STATUSES = ("To do", "In progress", "Needs info", "Ready for review", "Needs changes", "Done")
TYPES = ("Routine", "Instructions", "Test cases", "Template")
STAGES = ("Production", "Testing", "Retired")
SHARED = ("run", "template")  # Pages every setup gets, next to its jobs.
DEFAULTS = {"enabled": [], "level": ""}


def options(cfg):
    prefs = cfg.get("factories", {})
    if not isinstance(prefs, dict) or prefs.keys() - DEFAULTS.keys():
        raise ValueError("Check factories settings. Use enabled and level.")
    result = {**DEFAULTS, **prefs}
    names = result["enabled"]
    if (not isinstance(names, list) or len(names) > 20 or len(set(map(str, names))) != len(names)
            or not all(isinstance(n, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,40}", n) and n not in SHARED
                       and not n.endswith("-tests") for n in names)):
        raise ValueError("factories.enabled is a list of job file names, such as call-prep.")
    if not isinstance(result["level"], str):
        raise ValueError("factories.level is an access level, or empty for the full workspace.")
    return result


def load(folder, cfg):
    """The pages to create, as (id, title, type, job name, status, text)."""
    names = options(cfg)["enabled"]
    if not names:
        return []

    def page(name):
        path = folder / (name + ".md")
        if not path.is_file():
            raise ValueError(f"Missing job page {path.name} in {folder.name}. Copy it from the factories folder of the kit.")
        head, _, body = path.read_text(encoding="utf-8").strip().partition("\n")
        if not head.startswith("# ") or not body.strip():
            raise ValueError(f"{path.name} needs a title line that starts with # and some text under it.")
        return head[2:].strip()[:100].replace(",", " "), body.strip()
    run, text = page("run")
    out = [("run", run, "Routine", "", "Production", text)]
    jobs = set()
    for name in names:
        title, text = page(name)
        if title.casefold() in jobs:
            raise ValueError(f"Two jobs are called {title}.")
        jobs.add(title.casefold())
        out.append((name, title + ", version 1", "Instructions", title, "Production", text))
        if (folder / (name + "-tests.md")).is_file():
            tests, text = page(name + "-tests")
            out.append((name + "-tests", tests, "Test cases", title, "Production", text))
    title, text = page("template")
    return out + [("template", title, "Template", "", "Testing", text)]


def blocks(text):
    """The small part of Markdown these pages use, as Notion blocks."""
    out = []
    marks = (("## ", "heading_2"), ("### ", "heading_3"), ("- ", "bulleted_list_item"), ("> ", "quote"))
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        kind = next((k for mark, k in marks if line.startswith(mark)), None)
        if kind:
            line = line.split(" ", 1)[1]
        elif re.match(r"\d{1,2}\. ", line):
            kind, line = "numbered_list_item", line.split(" ", 1)[1]
        else:
            kind = "paragraph"
        out.append({"object": "block", "type": kind, kind: {"rich_text": notion._text(line)}})
    if len(out) > 100:
        raise ValueError("A job page holds up to 100 lines. Shorten it.")
    return out


def _select(names):
    return {"select": {"options": [{"name": n} for n in names]}}


def _database(state, title, about, columns):
    for block in notion._all(f"blocks/{state['parent']}/children"):
        if block.get("child_database", {}).get("title") == title:
            raise ValueError(f'"{title}" already exists on that page but this folder did not finish creating it. '
                             "Rename or remove it in Notion, then sync again.")
    db = notion._api("POST", "databases", {
        "parent": {"type": "page_id", "page_id": state["parent"]}, "title": notion._text(title),
        "description": notion._text(about), "initial_data_source": {"properties": columns}})
    return dict(id=db["id"], source=db["data_sources"][0]["id"], url=db.get("url", ""), title=title)


def _views(db, wanted):
    try:
        for name, rule in wanted:
            notion._api("POST", "views", {"database_id": db["id"], "data_source_id": db["source"], "type": "table",
                                          "name": name, "filter": rule})
    except RuntimeError as exc:
        print(f"Optional Notion filtered views unavailable. {exc}")


def _board(db):
    """Requests side by side by Status. Notion groups a view by property ID, so look it up first."""
    try:
        status = notion._api("GET", f"data_sources/{db['source']}")["properties"].get("Status", {})
        if status.get("id"):
            notion._api("POST", "views", {
                "database_id": db["id"], "data_source_id": db["source"], "type": "board", "name": "Board",
                "configuration": {"type": "board", "group_by": {"type": "select", "property_id": status["id"], "sort": {"type": "manual"}}}})
    except RuntimeError as exc:
        print(f"Optional Notion board view unavailable. Add a Board view grouped by Status by hand. {exc}")


def create(folder, state, title, pages):
    """Add whatever is missing. Every step is saved, so an interrupted run continues where it stopped."""
    if not pages:
        return
    made = state.setdefault("factory", {})
    jobs = [job for _, _, kind, job, _, _ in pages if kind == "Instructions"]
    if "jobs" not in made:
        made["jobs"] = _database(state, title + " — Job instructions",
                                 "What the shared agent follows. Only a person sets a page to Production.",
                                 {"Name": {"title": {}}, "Type": _select(TYPES), "Job": _select(jobs), "Status": _select(STAGES),
                                  "Version": {"number": {}}, "What changed": {"rich_text": {}}})
        notion._save(folder, state)
    if "requests" not in made:
        link = {"relation": {"data_source_id": state["source"], "type": "single_property", "single_property": {}}}
        made["requests"] = _database(state, title + " — Requests",
                                     "Add a row, choose the job and the customer, then set Status to To do. An agent drafts it. You check it.",
                                     {"Request": {"title": {}}, "Job": _select(jobs), "Status": _select(STATUSES), "Customer": link,
                                      "Needed by": {"date": {}}, "Details": {"rich_text": {}}, "Feedback": {"rich_text": {}},
                                      "Agent note": {"rich_text": {}}, "Reviewer": {"people": {}}, "Requested by": {"created_by": {}},
                                      "Picked up": {"date": {}}, "Instructions used": {"rich_text": {}}})
        notion._save(folder, state)
    if not made.get("views"):
        made["views"] = True  # One attempt. A view the team removes stays removed.
        notion._save(folder, state)
        _board(made["requests"])
        status = lambda rule: {"property": "Status", "select": rule}
        _views(made["requests"], [("Open requests", status({"does_not_equal": "Done"})),
                                  ("Ready for review", status({"equals": "Ready for review"}))])
        _views(made["jobs"], [("In use", status({"equals": "Production"}))])
    saved = made.setdefault("pages", {})
    todo = [p for p in pages if p[0] not in saved]
    if not todo:
        return
    # A page whose creation was never confirmed may still be there. Take it over instead of adding a second one.
    there = {"".join(t["plain_text"] if "plain_text" in t else t["text"]["content"] for t in p["properties"]["Name"]["title"]): p["id"]
             for p in notion._all(f"data_sources/{made['jobs']['source']}/query", "POST")}
    names = {"requests": f'"{made["requests"]["title"]}" ({made["requests"]["url"]})',
             "jobs": f'"{made["jobs"]["title"]}" ({made["jobs"]["url"]})',
             "context": f'"{title} — Context Kit" ({state["url"]})'}
    for ident, name, kind, job, status, text in todo:
        if name not in there:
            if ident == "run":
                for key, value in names.items():
                    text = text.replace("{" + key + "}", value)
            props = {"Name": {"title": notion._text(name)}, "Type": {"select": {"name": kind}}, "Status": {"select": {"name": status}}}
            if job:
                props["Job"] = {"select": {"name": job}}
            if kind == "Instructions":
                props["Version"] = {"number": 1}
            there[name] = notion._api("POST", "pages", {
                "parent": {"type": "data_source_id", "data_source_id": made["jobs"]["source"]},
                "properties": props, "children": blocks(text)})["id"]
        saved[ident] = there[name]
        notion._save(folder, state)
    # A job added later also has to be a choice on the board.
    schema = notion._api("GET", f"data_sources/{made['requests']['source']}")["properties"]
    have = schema.get("Job", {}).get("select", {}).get("options", [])
    extra = [j for j in jobs if j not in {o["name"] for o in have}]
    if extra and schema.get("Job", {}).get("type") == "select":
        notion._api("PATCH", f"data_sources/{made['requests']['source']}",
                    {"properties": {"Job": {"select": {"options": [*have, *({"name": j} for j in extra)]}}}})
    print("Requests board:", made["requests"]["url"])


def ensure(folder, state, title, pages):
    """Create the board, and say where it is. The context matters more, so a problem here never fails the sync."""
    try:
        create(folder, state, title, pages)
        return links(state) if pages else {}
    except (RuntimeError, ValueError) as exc:
        print(f"The records are in Notion, but the Requests board is not ready. {exc}")
        return {}


def links(state):
    """Addresses for the home page. Empty once the team has removed the board."""
    made = state.get("factory", {})
    if not {"requests", "jobs"} <= made.keys():
        return {}
    for name in ("requests", "jobs"):
        try:
            db = notion._api("GET", "databases/" + made[name]["id"])
        except notion.NotionError as exc:
            if exc.code != 404:
                raise
            return {}
        if db.get("in_trash") or db.get("archived"):
            return {}
    return {"factory:requests": made["requests"]["url"], "factory:jobs": made["jobs"]["url"]}
