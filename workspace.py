"""Assignment rules and local workspace edits. No network or Notion writes."""
from datetime import date
from hashlib import sha256
import json
import re

FIELDS = ("team", "owner", "stage", "priority", "due", "next_step", "verified_by", "verified_on")
DONE = ("done", "closed", "complete", "completed", "cancelled", "canceled", "archived", "ignore", "ignored")
TASK_STATES = ("Review", "In progress", "Blocked", "Done", "Cancelled")
DEFAULTS = {
    "teams": ["Sales", "Marketing", "Product", "Operations", "Customer success"],
    "stages": ["Discovery", "Evaluation", "Pilot", "Blocked", "Won", "Lost"],
    "priorities": ["Urgent", "High", "Normal", "Low"],
    "routing": {"Account": "Sales", "Contact": "Sales", "Topic": "Marketing",
                "sales": "Sales", "marketing": "Marketing", "audit": "Operations"},
}


def view_key(team):
    # Preserve identifiers stored by earlier releases and avoid collisions with Kind names.
    return team if team in ("Sales", "Marketing") else "team-" + team


def options(cfg):
    prefs = cfg.get("workspace", {})
    if not isinstance(prefs, dict) or prefs.keys() - DEFAULTS.keys():
        raise ValueError("Check workspace settings. Use teams, stages, priorities and routing.")
    result = {**DEFAULTS, **prefs, "review_days": cfg["review_days"]}
    for field in ("teams", "stages", "priorities"):
        values = result[field]
        if not isinstance(values, list) or not 1 <= len(values) <= 30 or not all(
                isinstance(v, str) and v.strip() == v and 0 < len(v) <= 80 and "," not in v
                for v in values) or len({v.casefold() for v in values}) != len(values):
            raise ValueError(f"workspace.{field} needs 1 to 30 unique short names without commas.")
    routing = result["routing"]
    if not isinstance(routing, dict) or any(v not in result["teams"] for v in routing.values()):
        raise ValueError("Each workspace.routing destination must be in workspace.teams.")
    return result


def validate(fields):
    if not isinstance(fields, dict) or fields.keys() - set(FIELDS):
        raise ValueError("Unexpected assignment fields.")
    clean = {}
    for k, v in fields.items():
        if not isinstance(v, str) or len(v) > (1000 if k == "next_step" else 100) or any(ord(c)<32 for c in v):
            raise ValueError(f"Use short, single-line text for {k}.")
        v = v.strip()
        if k in ("team", "stage", "priority") and "," in v:
            raise ValueError(f"Remove the comma in {k}.")
        if v and k in ("due", "verified_on"):
            if not re.fullmatch(r"\d{4}-\d\d-\d\d", v):
                raise ValueError(f"Use YYYY-MM-DD for {k}.")
            try:
                when = date.fromisoformat(v)
            except ValueError:
                raise ValueError(f"Use a valid calendar date for {k}.") from None
            if k == "verified_on" and when > date.today():
                raise ValueError("Check dates cannot be in the future.")
        clean[k] = v
    return clean


def review_state(record, days, today=None):
    today = today or date.today()
    if not record.get("verified_by") or not record.get("verified_on"):
        return "Unchecked"
    try:
        age = (today - date.fromisoformat(record["verified_on"])).days
    except ValueError:
        return "Invalid date"
    return "Invalid date" if age < 0 else "Expired" if age > days else "Checked"


def signature(record):
    content = [record.get(k) for k in ("title", "body", "kind", "status")]
    content.append(sorted(record["links"]))
    return sha256(json.dumps(content).encode()).hexdigest()


def assign(rows, cfg, remote, overrides, demo=False):
    rules = options(cfg)["routing"]
    synced = {r["id"]: r for r in remote}
    for n in rows:
        key = n["id"]
        if key in synced:
            # Empty values matter. A teammate can intentionally clear a field.
            # Fields that another tool owns are only changed in that tool.
            held = n.get("held", ())
            n.update({k: synced[key].get(k, "") for k in FIELDS if k not in held})
            if n["kind"] == "Task" and "status" in synced[key] and "status" not in held:
                n["status"] = synced[key]["status"]
            if "team" not in held or n.get("team"):
                continue
        role = ("sales" if key.startswith("sales-") else "marketing" if key.startswith("review-")
                else key if key in ("marketing", "audit") else n["kind"])
        if not n.get("team"):
            n["team"] = rules.get(role, rules.get(n["kind"], cfg.get("kinds", {}).get(n["kind"], {}).get("team", "")))
        if key in overrides:
            entry = overrides[key]
            n.update(validate(entry["fields"]))
            if n["kind"] == "Task" and entry.get("task_status") in TASK_STATES:
                n["status"] = entry["task_status"]
            if signature(n) != entry["signature"]:
                n.update(verified_by="", verified_on="")


def entry(graph, request):
    if not isinstance(request, dict) or not request.get("version") or request["version"] != graph["generated"]:
        raise ValueError("Workspace changed. Reload before saving.")
    n = next((r for r in graph["nodes"] if r["id"] == request.get("id")), None)
    if not n or n["status"].casefold() in ("suggested", "archived", "ignore", "ignored"):
        raise ValueError("Choose an active record.")
    if n.get("system"):
        raise ValueError(f"This record lives in {n['system']}. Change it there and it updates here.")
    fields = validate(request.get("fields"))
    if set(fields) != set(FIELDS) or bool(fields["verified_on"]) != bool(fields["verified_by"]):
        raise ValueError("Provide both the reviewer and check date or leave both empty.")
    saved = dict(fields=fields)
    if n["kind"] == "Task":
        status = request.get("task_status", n["status"])
        if status not in TASK_STATES:
            raise ValueError("Choose a valid task status.")
        n = dict(n, status=status)
        saved["task_status"] = status
    elif "task_status" in request:
        raise ValueError("Only tasks have a task status.")
    saved["signature"] = signature(n)
    return n["id"], saved
