"""Who may see what. Levels are ordered from widest to most restricted.
Departments are optional and stand beside each other: each sees the default level plus its own records.

A copy for a level is rebuilt from the records that level may see, so topics,
briefs and tasks never quote or count anything above it. Context Kit prepares the
copies. The actual gate is the sharing setting on each folder and Notion page.
"""
from collections import Counter
from datetime import datetime, timezone
from functools import lru_cache
import json
import re

from corpus import Corpus, fold as _fold

DEFAULTS = {"levels": ["Everyone", "Team", "Leadership"], "default": "Team", "rules": [], "departments": {}, "open_names": []}
ADMIN = "Admin only"  # Restricted by two groups at once, or by a department that is gone. In no copy.
NOTES = ("Source", "Meeting")  # What people said or wrote. Topics, checks and decisions come from these.
EVIDENCE = ("Account", "Contact", *NOTES)


# "Project Team" is not a codename.
ORDINARY = set("team plan planning board management launch website redesign migration onboarding support sales marketing product engineering "
               "finance legal security research review update roadmap budget hiring pricing leadership customer customers platform mobile data "
               "status timeline overview summary brief manager lead owner name names goals scope charter office proposal kickoff tracker charge".split())
# How a document gives a project a name of its own: Project Juniper, codename "Juniper".
CODENAME = re.compile(r"\b(?:[Pp]roject|PROJECT|[Oo]peration|[Cc]ode ?names?d?|[Ii]nitiative)\s*:?\s+[\"'“‘]?([A-Z][A-Za-z0-9]{3,})\b")
PROJECT_FIELD = re.compile(r"(?m)^Project: (.{1,80})$")


def original(n):
    """Came from a file, a person or one of the company's tools, not from Context Kit."""
    return n["kind"] in EVIDENCE or n["id"].startswith(("item-", "notion-"))


@lru_cache(maxsize=50_000)
def slug(level):
    return re.sub(r"[^a-z0-9]+", "-", level.casefold()).strip("-")


def options(cfg):
    prefs = cfg.get("access", {})
    if not isinstance(prefs, dict) or prefs.keys() - DEFAULTS.keys():
        raise ValueError("Check access settings. Use levels, default, rules, departments and open_names.")
    result = {**DEFAULTS, **prefs}
    levels = result["levels"]
    if (not isinstance(levels, list) or not 1 <= len(levels) <= 8
            or not all(isinstance(v, str) and v.strip() == v and 0 < len(v) <= 40 and "," not in v and slug(v)
                       for v in levels) or len({slug(v) for v in levels}) != len(levels)):
        raise ValueError("access.levels needs 1 to 8 unique short names, widest audience first.")
    if result["default"] not in levels:
        raise ValueError("access.default must be one of access.levels.")
    departments = result["departments"]
    if not isinstance(departments, dict) or len(departments) > 20 or not all(
            v.strip() == v and 0 < len(v) <= 40 and "," not in v and slug(v) and isinstance(d, dict)
            and not d.keys() - {"top", "retired"} and all(type(x) is bool for x in d.values()) for v, d in departments.items()):
        raise ValueError("access.departments holds up to 20 short names. Add one with kit.py departments.")
    if departments and len({slug(v) for v in (*levels, *departments, ADMIN)}) != len(levels) + len(departments) + 1:
        raise ValueError(f"Levels and departments need different names, and {ADMIN} is taken.")
    if result["default"] == levels[-1] and any(d.get("top") for d in departments.values()):
        raise ValueError("A department opens to the top level only when that level is above access.default.")
    if not isinstance(result["open_names"], list) or not all(isinstance(w, str) and w.strip() for w in result["open_names"]):
        raise ValueError("access.open_names is a list of project names everyone may see.")
    if not isinstance(result["rules"], list):
        raise ValueError("access.rules must be a list.")
    for rule in result["rules"]:
        if (not isinstance(rule, dict) or rule.keys() - {"level", "kind", "match"} or rule.get("level") not in (*levels, *departments)
                or not (rule.get("kind") or rule.get("match"))
                or not isinstance(rule.get("match", []), list)
                or not all(isinstance(w, str) and w.strip() for w in rule.get("match", []))):
            raise ValueError("Each access rule needs a known level or department plus a kind or a list of match words.")
    return result


class Names(list):
    """Every access name a record can have. views says which copies show it."""
    views = {}
    gone = ()  # Removed departments. Their folders and labels still restrict.


def _views(names):
    return getattr(names, "views", None) or {v: frozenset(names[i:]) for i, v in enumerate(names)}


def names(cfg):
    """Without departments this is the plain list of levels."""
    opts = options(cfg)
    levels, departments = opts["levels"], opts["departments"]
    if not departments:
        return list(levels)
    active = [v for v in departments if not departments[v].get("retired")]
    out = Names([*levels, *active, ADMIN])
    out.gone = [v for v in departments if v not in active]
    shared = levels.index(opts["default"])
    out.views = {v: frozenset([*levels[i:], *(active if i <= shared else ())]) for i, v in enumerate(levels)}
    out.views.update({v: frozenset([v, *(levels[-1:] if departments[v].get("top") else ())]) for v in active})
    out.views[ADMIN] = frozenset()
    return out


def copies(cfg):
    """Every audience that gets its own copy."""
    return [v for v in names(cfg) if v != ADMIN or not options(cfg)["departments"]]


def visible(name, copy, cfg):
    return copy in _views(names(cfg)).get(name, ())


def contains(copy, other, cfg):
    """Whether everything in the other copy may also be seen by this one."""
    return all(copy in seen for seen in _views(names(cfg)).values() if other in seen)


def find(name, levels):
    name = name.strip().casefold()
    if name in (v.casefold() for v in getattr(levels, "gone", ())):
        return ADMIN
    return next((v for v in levels if v.casefold() == name), None)


def strictest(given, levels):
    """The level only people allowed by every one of the given names may see.
    A name nobody configured counts as the most restricted one."""
    views = _views(levels)
    seen = [views[find(n, levels) or levels[-1]] for n in given if n and n.strip()]
    if not seen:
        return ""
    both = frozenset.intersection(*seen)
    return next((v for v in levels if views[v] == both), levels[-1])


def settled(asked, options, levels):
    """The level of a record from a place with these levels. Unstated means the strictest of them.
    A stated one holds only if the place has it, or something wider."""
    views = _views(levels)
    if not asked:
        return strictest(options, levels)
    union = frozenset().union(*(views[find(n, levels) or levels[-1]] for n in options))
    if views[find(asked, levels) or levels[-1]] <= union:
        return asked
    floor = next((v for v in levels if views[v] == union), "")
    return strictest([asked, floor] if floor else options, levels)


def declared(rel, text, levels):
    """Read a level from the folder name and from an 'Access: Level' line near the top of a note."""
    said = [v for part in rel.parts[:-1] if (v := find(part, levels))]
    lines = text.splitlines()
    for i, line in enumerate(lines[:8]):
        m = re.fullmatch(r"\s*access\s*:\s*(.+?)\s*", line, re.I)
        if m:
            said.append(m[1])
            text = "\n".join(lines[:i] + lines[i + 1:]).strip()
            break
    unknown = next((n for n in said if not find(n, levels)), None)
    return strictest(said, levels), text, unknown


def resolve(rows, given, cfg, corpus=None):
    """Set the effective level on every row. Signals only ever restrict, never loosen."""
    opts = options(cfg)
    levels, known = opts["levels"], names(cfg)
    memo, corpus = {}, Corpus() if corpus is None else corpus
    def tight(*given):
        if given not in memo:
            memo[given] = strictest(given, known)
        return memo[given]
    by_id, number = {n["id"]: n for n in rows}, None
    for n in rows:
        said = [given.get(n["id"], ""), n.get("access", "")]
        for rule in opts["rules"]:
            text = (n["title"] + "\n" + n["body"]).casefold()
            if (not rule.get("kind") or rule["kind"] == n["kind"]) and (
                    not rule.get("match") or any(re.search(r"(?<!\w)" + re.escape(w.casefold()) + r"(?!\w)", text)
                                                 for w in rule["match"])):
                said.append(rule["level"])
        explicit = tight(*said)
        n["access"] = explicit or (opts["default"] if n["kind"] in EVIDENCE or n["id"].startswith("item-") else levels[0])
    # A person at a restricted company, or a note naming either, would give the company away.
    for kind, parents in (("Contact", ("Account",)), ("Source", ("Account", "Contact")), ("Meeting", ("Account", "Contact")), ("item", ("Account", "Contact"))):
        for n in rows:
            if n["id"].startswith("item-") if kind == "item" else n["kind"] == kind:
                for other in n["links"]:
                    o = by_id.get(other)
                    if o and o["kind"] in parents:
                        n["access"] = tight(n["access"], o["access"])
    # The same goes for restricted work, such as a project nobody should know about yet.
    hidden = [n for n in rows if n["id"].startswith(("item-", "notion-")) and n["kind"] not in EVIDENCE
              and tight(n["access"], opts["default"]) != opts["default"]]
    told = {o["id"]: o["access"] for o in hidden}
    number, named = _numbers(rows, corpus) if hidden else {}, {}
    for o in hidden:
        words, name = _names(o["title"], str(o.get("ref") or ""))
        if words:  # Nearly every text lacks the name, so only those with its words are tried.
            for k in corpus.look(("name", words), words, name.search):
                named.setdefault(k, set()).add(o["access"])
    linked = {}
    for o in hidden:
        for i in o["links"]:
            linked[i] = tight(linked.get(i, ""), o["access"])
    for n in rows if hidden else ():
        if not (n["kind"] in NOTES or n["id"].startswith(("item-", "notion-"))):
            continue
        found = [told[i] for i in n["links"] if i in told] + sorted(named.get(number[n["id"]], ()))
        if n["kind"] not in NOTES:
            found.append(linked.get(n["id"], ""))
        n["access"] = tight(n["access"], *found)
    for name, (level, wide, spread) in codenames(rows, cfg, corpus).items():
        for n in wide if not spread else ():
            n["access"] = tight(n["access"], level)
    return derive(rows, cfg)


def derive(rows, cfg):
    """The level of what is made from records: as strict as they are together."""
    opts, known, memo, by_id = options(cfg), names(cfg), {}, {n["id"]: n for n in rows}
    def tight(*given):
        if given not in memo:
            memo[given] = strictest(given, known)
        return memo[given]
    # Topics first, then briefs and tasks that build on them.
    for kinds in (("Topic",), ("Brief", "Task")):
        for n in rows:
            if n["kind"] in kinds and not n["id"].startswith("item-"):
                seen = sorted({by_id[i]["access"] for i in n["links"] if i in by_id})
                n["access"] = tight(n.get("access") or opts["levels"][0], *(seen or [opts["default"]]))
    return rows


def _text(n):
    return n["title"] + "\n" + n["body"]


def _numbers(rows, corpus):
    return {n["id"]: corpus.add(_text(n) + "\n") for n in rows}  # The same text that linking looked at.


def _open(rows, cfg):
    """Names nobody hides: the company, customers, people, and projects the default level already has a record for."""
    opts, known = options(cfg), names(cfg)
    out = {w.casefold() for w in [*opts["open_names"], *re.findall(r"\w+", cfg.get("company", ""))]}
    narrow = {}
    for n in rows:
        level = n.get("access", "")
        if level not in narrow:
            narrow[level] = strictest([level, opts["default"]], known) != strictest([opts["default"]], known)
        if narrow[level]:
            continue
        if n["kind"] in ("Account", "Contact"):
            out.update(w.casefold() for w in re.findall(r"\w+", n["title"]))
        elif n["id"].startswith(("item-", "notion-")) and n["kind"] not in NOTES:
            m = CODENAME.match(n["title"].strip())
            out.add((m[1] if m and m.end() == len(n["title"].strip()) else n["title"].strip()).casefold())
            # A tool that files open work under "Project: Kayak" keeps no secret about Kayak.
            out.update(w.casefold() for name in PROJECT_FIELD.findall(n["body"]) for w in re.findall(r"\w+", name))
    return out


def named(rows, cfg, corpus=None):
    """[(name, level, records it keeps at that level)], so the person hears about it and can say it is no secret."""
    out = []
    corpus = Corpus() if corpus is None else corpus
    names_ = codenames(rows, cfg, corpus)
    number = _numbers(rows, corpus) if names_ else {}
    for name, (level, _, spread) in names_.items():
        used = set(_using(corpus, name))
        n = sum(n["access"] == level and original(n) and number[n["id"]] in used for n in rows)
        if n > 1 and not spread:
            out.append((name, level, n))
    return out


def _using(corpus, name):
    pattern = re.compile(r"(?i)(?<!\w)" + re.escape(name) + r"(?!\w)")
    return corpus.look(("code", name), (name,), pattern.search)


def codenames(rows, cfg, corpus=None):
    """Project names that only restricted notes introduce: {name: (level, wider records using it, too common to hide)}.

    Nobody has to list them. A thread that drops the name in passing would give the project away.
    """
    opts, known = options(cfg), names(cfg)
    base, views = strictest([opts["default"]], known), _views(known)
    higher = {}
    def above(n):
        level = n.get("access", "")
        if level not in higher:
            higher[level] = strictest([level, base], known) != base
        return higher[level]
    ours = [n for n in rows if n["kind"] in NOTES or (n["id"].startswith(("item-", "notion-")) and n["kind"] not in EVIDENCE)]
    said = {}
    for n in ours:
        if above(n):
            for m in CODENAME.finditer(_text(n)):
                said.setdefault(m[1].casefold(), set()).add(n["access"])
    if not said:
        return {}
    corpus = Corpus() if corpus is None else corpus
    open_names, wider, holders, out = _open(rows, cfg), [n for n in ours if not above(n)], {}, {}
    for n in wider:
        holders.setdefault(corpus.add(_text(n) + "\n"), []).append(n)
    for name, levels in sorted(said.items()):
        if name in ORDINARY or name in open_names:
            continue
        # Everyone who may read one of the documents already knows the name.
        level = next((v for v in levels if all(views[v] >= views[o] for o in levels)), None) or strictest(levels, known)
        hits = [n for k in _using(corpus, name) for n in holders.get(k, ())]
        # An everyday word would take half the company's notes with it. The admin decides about those.
        out[name] = (level, hits, len(hits) > max(10, len(wider) / 10))
    return out


def lookalikes(rows, cfg):
    """Names that several restricted notes share with one to three wider ones. For the admin to read, nothing is hidden."""
    opts, known = options(cfg), names(cfg)
    base = strictest([opts["default"]], known)
    notes = [(strictest([n.get("access", ""), base], known) != base, _text(n)) for n in rows if n["kind"] in NOTES]
    skip = _open(rows, cfg) | set(codenames(rows, cfg)) | ORDINARY
    for n in rows:  # Places, tools and colleagues.
        skip.update(w.casefold() for k in ("owner", "team", "system") for w in re.findall(r"\w+", str(n.get(k) or "")))
        skip.update(w for a in re.findall(r"([\w.+-]+)@", n["body"]) for w in re.split(r"[\W_]+", a.casefold()))
    count = Counter(w for above, text in notes if above for w in {m.casefold() for m in re.findall(r"(?<=[a-z,] )[A-Z][a-z]{4,}\b", text)})
    out = []
    for w in sorted(w for w, c in count.items() if c > 1 and w not in skip):
        wide = sum(bool(re.search(r"(?i)(?<!\w)" + w + r"(?!\w)", text)) for above, text in notes if not above)
        if 1 <= wide <= 3:
            out.append((w, count[w], wide))
    return sorted(out, key=lambda x: (x[2] - x[1], x[0]))[:12]


@lru_cache(maxsize=50_000)
def _names(title, ref):
    """How others would mention this work: its code, its title, or the codename in "Project Juniper"."""
    title = title.strip()
    code = re.match(r"(?i)(?:project|operation|codename|initiative)\s*:?\s+(\w{4,})$", title)
    words = [title] if len(title.split()) > 1 and len(title) >= 10 else []
    if code and code[1].casefold() not in ORDINARY:
        words.append(code[1])
    elif code:
        words = []
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9]*-\d+", ref):
        words.append(ref)
    return tuple(_fold(w) for w in words), re.compile(r"(?i)(?<!\w)(?:" + "|".join(map(re.escape, words)) + r")(?!\w)") if words else None


def allowed(rows, level, cfg):
    views = _views(names(cfg))
    return {n["id"] for n in rows if level in views[n["access"]]}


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


def person_level(level, cfg):
    known, levels = copies(cfg), options(cfg)["levels"]
    held = [find(v, known) for v in level.split(",")]
    if not all(held) or sum(v in levels for v in held) > 1 or len(set(held)) != len(held):
        raise ValueError("Choose one of these levels: " + ", ".join(levels) + (". Departments can be added after a comma: " + ", ".join(known[len(levels):]) if known[len(levels):] else ""))
    return ", ".join(sorted(held, key=known.index))


def grant(folder, cfg, person, level):
    """Record a level for a person, or remove them with level=None. Keeps a dated trail.
    Someone can hold one level and any departments, as in "Leadership, HR"."""
    person = " ".join(person.split())
    if not person or len(person) > 120:
        raise ValueError("Give a name or work email.")
    if level is not None:
        level = person_level(level, cfg)
    current = people(folder)
    key = next((k for k in current if k.casefold() == person.casefold()), person)
    before = current.pop(key, "")
    if level is None and not before:
        raise ValueError(f"{person} is not on the access list.")
    if level is not None:
        current[key] = level
    tmp = folder / "access.tmp"
    tmp.write_text(json.dumps({"people": current}, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(folder / "access.json")
    with (folder / "access-log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "person": key,
                            "from": before, "to": current.get(key, "")}, ensure_ascii=False) + "\n")
    return before, current.get(key, "")


# Departments. An agent may ask for one. Only a person can add or remove it, because each is a new audience.

def requests(folder):
    path = folder / "departments.json"
    return {"asked": {}, "declined": [], "confirmed": {}, **(json.loads(path.read_text(encoding="utf-8")) if path.exists() else {})}


def record(folder, data):
    tmp = folder / "departments.tmp"
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(folder / "departments.json")


def confirmed(folder, cfg):
    """Stop when the settings hold departments that no person confirmed."""
    if options(cfg)["departments"] != requests(folder)["confirmed"]:
        raise ValueError("The departments in private/settings.json are not the ones an admin confirmed. "
                         "Put them back, then use python3 kit.py departments to ask for a change.")


def checklist(folder, cfg, rows):
    """Markdown an admin can work through. Levels, counts and the names that need a decision, never record text."""
    levels, views = copies(cfg), _views(names(cfg))
    who = {p: v.split(", ") for p, v in people(folder).items()}
    count = Counter(n["access"] for n in rows if n.get("access") in views)
    locked = sum(n.get("access") == ADMIN and original(n) for n in rows)
    out = ["# Access checklist", "", "In Notion, keep one group per level and share each page with that group. People then join or leave the group, and the page never changes.",
           "Share folders with the people listed for that level and nobody else.",
           "Never place the page or folder of a more restricted level inside one that is shared more widely. "
           "Notion subpages inherit access from their parent.", ""]
    for level in levels:
        target = folder / "shared" / slug(level)
        saved = folder / "notion-levels" / slug(level) / "notion.json"
        state = json.loads(saved.read_text(encoding="utf-8")) if saved.exists() else {}
        held = sorted(p for p, v in who.items() if level in v)
        out += [f"## {level}", "", f"- Records in the full graph this level may see: {sum(c for v, c in count.items() if level in views[v])}",
                "- People: " + (", ".join(held) or "none listed"),
                f"- Map and workspace: shared/{slug(level)}" + ("" if (target / "map.html").exists() else " (not built yet, run kit.py share)"),
                "- Notion: " + (state.get("home_url") or state.get("url") or
                                f'not connected. Create an empty page for this level, then run kit.py sync --apply --level "{level}"'), ""]
    if locked:
        out += [f"{ADMIN}: {locked} record{'' if locked == 1 else 's'}. More than one group restricts them, or their department is gone, so no copy has them. "
                "Give each one a single level or department if somebody needs it.", ""]
    hidden = codenames(rows, cfg)
    if hidden:
        out += ["## Project names", "", "Only restricted notes introduce these names, so every record that uses one is restricted too. "
                "If a name is no secret, add it to access.open_names in private/settings.json.", ""]
        out += [f"- {name.capitalize()}: {level}" + (f". NOT hidden, because {len(hits)} wider records use it. If it is a secret, add an access rule for it." if spread else "")
                for name, (level, hits, spread) in hidden.items()] + [""]
    if near := lookalikes(rows, cfg):
        out += ["Names that restricted notes share with a few wider ones. Nothing is hidden for these. Add an access rule for any that is a secret: "
                + ", ".join(w.capitalize() for w, _, _ in near) + ".", ""]
    stale = sorted(v for held in who.values() for v in held if v not in levels)
    if stale:
        out += ["Some people hold a level that no longer exists: " + ", ".join(sorted(set(stale))) + ".", ""]
    if (folder / "shared").exists():
        old = [p.name for p in (folder / "shared").iterdir() if p.is_dir() and p.name not in map(slug, levels)]
        if old:
            out += ["Folders for removed levels. Unshare and delete them: " + ", ".join(sorted(old)), ""]
    return "\n".join(out)
