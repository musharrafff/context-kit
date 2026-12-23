"""Who may see what. Levels are ordered from widest to most restricted.

A copy for a level is rebuilt from the records that level may see, so topics,
briefs and tasks never quote or count anything above it. Context Kit prepares the
copies. The actual gate is the sharing setting on each folder and Notion page.
"""
from collections import Counter
from datetime import datetime, timezone
import json
import re

DEFAULTS = {"levels": ["Everyone", "Team", "Leadership"], "default": "Team", "rules": []}
NOTES = ("Source", "Meeting")  # What people said or wrote. Topics, checks and decisions come from these.
EVIDENCE = ("Account", "Contact", *NOTES)


# "Project Team" is not a codename.
ORDINARY = set("team plan planning board management launch website redesign migration onboarding support sales marketing product engineering "
               "finance legal security research review update roadmap budget hiring pricing leadership customer customers platform mobile data".split())


def original(n):
    """Came from a file, a person or one of the company's tools, not from Context Kit."""
    return n["kind"] in EVIDENCE or n["id"].startswith(("item-", "notion-"))


def slug(level):
    return re.sub(r"[^a-z0-9]+", "-", level.casefold()).strip("-")


def options(cfg):
    prefs = cfg.get("access", {})
    if not isinstance(prefs, dict) or prefs.keys() - DEFAULTS.keys():
        raise ValueError("Check access settings. Use levels, default and rules.")
    result = {**DEFAULTS, **prefs}
    levels = result["levels"]
    if (not isinstance(levels, list) or not 1 <= len(levels) <= 8
            or not all(isinstance(v, str) and v.strip() == v and 0 < len(v) <= 40 and "," not in v and slug(v)
                       for v in levels) or len({slug(v) for v in levels}) != len(levels)):
        raise ValueError("access.levels needs 1 to 8 unique short names, widest audience first.")
    if result["default"] not in levels:
        raise ValueError("access.default must be one of access.levels.")
    if not isinstance(result["rules"], list):
        raise ValueError("access.rules must be a list.")
    for rule in result["rules"]:
        if (not isinstance(rule, dict) or rule.keys() - {"level", "kind", "match"} or rule.get("level") not in levels
                or not (rule.get("kind") or rule.get("match"))
                or not isinstance(rule.get("match", []), list)
                or not all(isinstance(w, str) and w.strip() for w in rule.get("match", []))):
            raise ValueError("Each access rule needs a known level plus a kind or a list of match words.")
    return result


def find(name, levels):
    return next((v for v in levels if v.casefold() == name.strip().casefold()), None)


def strictest(names, levels):
    """The most restricted of the given levels. A name nobody configured counts as the top level."""
    ranks = [levels.index(find(n, levels)) if find(n, levels) else len(levels) - 1 for n in names if n and n.strip()]
    return levels[max(ranks)] if ranks else ""


def declared(rel, text, levels):
    """Read a level from the folder name and from an 'Access: Level' line near the top of a note."""
    names = [v for part in rel.parts[:-1] if (v := find(part, levels))]
    lines = text.splitlines()
    for i, line in enumerate(lines[:8]):
        m = re.fullmatch(r"\s*access\s*:\s*(.+?)\s*", line, re.I)
        if m:
            names.append(m[1])
            text = "\n".join(lines[:i] + lines[i + 1:]).strip()
            break
    unknown = next((n for n in names if not find(n, levels)), None)
    return strictest(names, levels), text, unknown


def resolve(rows, given, cfg):
    """Set the effective level on every row. Signals only ever restrict, never loosen."""
    opts = options(cfg)
    levels = opts["levels"]
    rank = levels.index
    by_id = {n["id"]: n for n in rows}
    for n in rows:
        names = [given.get(n["id"], ""), n.get("access", "")]
        for rule in opts["rules"]:
            text = (n["title"] + "\n" + n["body"]).casefold()
            if (not rule.get("kind") or rule["kind"] == n["kind"]) and (
                    not rule.get("match") or any(re.search(r"(?<!\w)" + re.escape(w.casefold()) + r"(?!\w)", text)
                                                 for w in rule["match"])):
                names.append(rule["level"])
        explicit = strictest(names, levels)
        n["access"] = explicit or (opts["default"] if n["kind"] in EVIDENCE or n["id"].startswith("item-") else levels[0])
    # A person at a restricted company, or a note naming either, would give the company away.
    for kind, parents in (("Contact", ("Account",)), ("Source", ("Account", "Contact")), ("Meeting", ("Account", "Contact")), ("item", ("Account", "Contact"))):
        for n in rows:
            if n["id"].startswith("item-") if kind == "item" else n["kind"] == kind:
                for other in n["links"]:
                    o = by_id.get(other)
                    if o and o["kind"] in parents and rank(o["access"]) > rank(n["access"]):
                        n["access"] = o["access"]
    # The same goes for restricted work, such as a project nobody should know about yet.
    hidden = [n for n in rows if n["id"].startswith(("item-", "notion-")) and n["kind"] not in EVIDENCE and rank(n["access"]) > rank(opts["default"])]
    told = {o["id"]: (rank(o["access"]), names) for o in hidden if (names := _names(o)) is not None}
    linked = {}
    for o in hidden:
        for i in o["links"]:
            linked[i] = max(linked.get(i, 0), rank(o["access"]))
    for n in rows if hidden else ():
        if not (n["kind"] in NOTES or n["id"].startswith(("item-", "notion-"))):
            continue
        text = n["title"] + "\n" + n["body"]
        found = [told[i][0] for i in n["links"] if i in told] + [r for r, name in told.values() if name and name.search(text)]
        if n["kind"] not in NOTES:
            found.append(linked.get(n["id"], 0))
        n["access"] = levels[max([rank(n["access"]), *found])]
    # Topics first, then briefs and tasks that build on them.
    for kinds in (("Topic",), ("Brief", "Task")):
        for n in rows:
            if n["kind"] in kinds and not n["id"].startswith("item-"):
                seen = [by_id[i]["access"] for i in n["links"] if i in by_id]
                if not seen and rank(n["access"]) < rank(opts["default"]):
                    seen = [opts["default"]]
                n["access"] = max([n["access"], *seen], key=rank)
    return rows


def _names(n):
    """How others would mention this work: its code, its title, or the codename in "Project Juniper"."""
    title = n["title"].strip()
    code = re.match(r"(?i)(?:project|operation|codename|initiative)\s*:?\s+(\w{4,})$", title)
    names = [title] if len(title.split()) > 1 and len(title) >= 10 else []
    if code and code[1].casefold() not in ORDINARY:
        names.append(code[1])
    elif code:
        names = []
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9]*-\d+", str(n.get("ref") or "")):
        names.append(n["ref"])
    return re.compile(r"(?i)(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)") if names else ""


def allowed(rows, level, cfg):
    levels = options(cfg)["levels"]
    top = levels.index(level)
    return {n["id"] for n in rows if levels.index(n["access"]) <= top}


def prune(rows):
    """Drop links and reasons that point outside this copy."""
    ids = {n["id"] for n in rows}
    for n in rows:
        n["links"] = [i for i in n["links"] if i in ids]
        if "why" in n:
            n["why"] = {k: v for k, v in n["why"].items() if k in ids}
        for k in ("native", "overrides", "paths"):
            n.pop(k, None)
    return rows


# People. This list drives the admin checklist. It never changes sharing by itself.

def people(folder):
    path = folder / "access.json"
    return json.loads(path.read_text(encoding="utf-8")).get("people", {}) if path.exists() else {}


def grant(folder, cfg, person, level):
    """Record a level for a person, or remove them with level=None. Keeps a dated trail."""
    person = " ".join(person.split())
    if not person or len(person) > 120:
        raise ValueError("Give a name or work email.")
    levels = options(cfg)["levels"]
    if level is not None and not find(level, levels):
        raise ValueError("Choose one of these levels: " + ", ".join(levels))
    current = people(folder)
    key = next((k for k in current if k.casefold() == person.casefold()), person)
    before = current.pop(key, "")
    if level is None and not before:
        raise ValueError(f"{person} is not on the access list.")
    if level is not None:
        current[key] = find(level, levels)
    tmp = folder / "access.tmp"
    tmp.write_text(json.dumps({"people": current}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(folder / "access.json")
    with (folder / "access-log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "person": key,
                            "from": before, "to": current.get(key, "")}, ensure_ascii=False) + "\n")
    return before, current.get(key, "")


def checklist(folder, cfg, rows):
    """Markdown an admin can work through. Level names and counts only, never record text."""
    levels = options(cfg)["levels"]
    who = people(folder)
    count = Counter(levels.index(n["access"]) for n in rows if n.get("access") in levels)
    out = ["# Access checklist", "", "In Notion, keep one group per level and share each page with that group. People then join or leave the group, and the page never changes.",
           "Share folders with the people listed for that level and nobody else.",
           "Never place the page or folder of a more restricted level inside one that is shared more widely. "
           "Notion subpages inherit access from their parent.", ""]
    for i, level in enumerate(levels):
        target = folder / "shared" / slug(level)
        saved = folder / "notion-levels" / slug(level) / "notion.json"
        state = json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else {}
        names = sorted(p for p, v in who.items() if v == level)
        out += [f"## {level}", "", f"- Records in the full graph this level may see: {sum(count[j] for j in range(i + 1))}",
                "- People: " + (", ".join(names) or "none listed"),
                f"- Map and workspace: shared/{slug(level)}" + ("" if (target / "map.html").exists() else " (not built yet, run kit.py share)"),
                "- Notion: " + (state.get("home_url") or state.get("url") or
                                f'not connected. Create an empty page for this level, then run kit.py sync --apply --level "{level}"'), ""]
    stale = sorted(v for v in who.values() if v not in levels)
    if stale:
        out += ["Some people hold a level that no longer exists: " + ", ".join(sorted(set(stale))) + ".", ""]
    if (folder / "shared").exists():
        old = [p.name for p in (folder / "shared").iterdir() if p.is_dir() and p.name not in map(slug, levels)]
        if old:
            out += ["Folders for removed levels. Unshare and delete them: " + ", ".join(sorted(old)), ""]
    return "\n".join(out)
