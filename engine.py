"""Local evidence graph. Imports are data, never commands."""
import csv
import hashlib
import re
from datetime import date, timedelta
import access
import home
from briefs import mask, owner
import stack
import workspace
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def key(kind, value):
    return kind.lower() + "-" + hashlib.sha256(value.casefold().encode()).hexdigest()[:14]


def node(kind, ident, title, body, links=(), status="Review", url=""):
    return dict(kind=kind, id=ident, title=title, body=body, status=status,
                links=list(dict.fromkeys(links)), url=url)


def norm(s):
    return re.sub(r"[\W_]+", "", s.casefold())


def match(text, phrase):
    # The plain check first: it is far faster, and nearly every text fails it.
    return bool(phrase.strip() and phrase.strip().lower() in text.lower() and re.search(r"(?<!\w)" + re.escape(phrase.strip()) + r"(?!\w)", text, re.I))


def records(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        sample = f.readline()
        f.seek(0)
        sep = max(",;\t", key=sample.count)
        for index, row in enumerate(csv.DictReader(f, delimiter=sep), 2):
            if None in row:
                raise ValueError(f"{path.name} row {index}: extra columns. Quote fields containing delimiters.")
            yield index, {norm(k): (v or "").strip() for k, v in row.items()}


def assignments(row, where, issues, prefix=""):
    try:
        fields = workspace.validate({k: row[prefix+norm(k)] for k in workspace.FIELDS
                                     if row.get(prefix+norm(k))})
        if bool(fields.get("verified_by")) != bool(fields.get("verified_on")):
            raise ValueError("Supply both Verified by and Verified on.")
        if fields.get("owner"):
            fields["owner"] = owner(fields["owner"])
        return fields
    except ValueError as error:
        issues.append(f"{where} {prefix or 'source'} assignment skipped. {error}")
        return {}


def ingest(inbox, cfg, demo=False):
    nodes, issues, paths, marks = {}, [], {}, {}
    levels = access.names(cfg)
    def mark(ident, names, where):
        """Remember access levels. An unknown name is reported and treated as the most restricted."""
        names = [n for n in names if n]
        for name in names:
            if not access.find(name, levels):
                issues.append(f"{where} uses the access level \"{name[:40]}\". Use one of: {', '.join(levels)}.")
        marks.setdefault(ident, []).extend(names)
    def safe(text, where):
        """Leave out credentials, also from files a person dropped here. The value is never repeated."""
        text, kinds = mask(text)
        if kinds:
            issues.append(f"{where} holds a secret ({', '.join(kinds)}). It was left out. Take it out of the file and keep it in a password manager.")
        return text
    def add(n, path):
        old = nodes.get(n["id"])
        if old and n["kind"]=="Account":
            for field in workspace.FIELDS:
                if field in old:
                    n.setdefault(field,old[field])
                elif field in n:
                    old[field]=n[field]
        if old and old != n:
            issues.append(f"Conflicting {n['kind']} in {path}. Kept first record for {old['title']}.")
            return
        nodes[n["id"]] = n
        paths.setdefault(n["id"], []).append(path)

    for p in sorted(inbox.rglob("*")):
        rel = p.relative_to(inbox)
        shown = rel.as_posix()  # The same path, and so the same record ID, on every system.
        if any(s.startswith(".") for s in rel.parts) or p.is_symlink() or not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext not in {".csv", ".md", ".txt", ".json", ".vtt", ".srt"}:
            issues.append(f"Unsupported file {shown}. Export as text, Markdown or CSV.")
            continue
        if p.stat().st_size > 25_000_000:
            issues.append(f"Split {shown} into files under 25 MB.")
            continue
        if ext == ".csv" and rel.parts[0].lower() == "sources":
            for i,row in records(p):
                title = row.get("name") or row.get("title") or row.get("subject") or f"{p.stem} {i}"
                body = "\n".join(f"{k} — {v}" for k,v in row.items() if v)
                where = f"{shown} row {i}"
                if not body or len(body)>40000:
                    issues.append(f"{where} needs between 1 and 40,000 characters.")
                    continue
                rid = row.get("id") or row.get("recordid") or hashlib.sha256(body.encode()).hexdigest()
                # Keep the legacy fallback ID, but never treat a due or review date as an event.
                metadata = {norm(k) for k in workspace.FIELDS} | {"access"}
                context = "\n".join(f"{k} — {v}" for k,v in row.items() if v and k not in metadata)
                if not context:
                    issues.append(f"{where} needs source text in addition to assignment fields.")
                    continue
                source=node("Source",key("source",f"{shown}/row/{rid}"),safe(title,where)[:115],safe(context,where))
                source.update(assignments(row,where,issues))
                mark(source["id"],[access.declared(rel,"",levels)[0],row.get("access")],where)
                add(source,where)
            continue
        if ext == ".csv":
            for i, row in records(p):
                def get(field):
                    return next((row[norm(a)] for a in cfg["aliases"][field] if row.get(norm(a))), "")
                mail = get("email").casefold()
                where = f"{shown} row {i}"
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", mail):
                    issues.append(f"{where} needs an email address. Check aliases in settings.json.")
                    continue
                name = get("name") or " ".join(filter(None, [row.get("firstname") or row.get("givenname"),
                                                             row.get("lastname") or row.get("familyname")])) or mail
                org = get("company")
                links = []
                if org:
                    ident = key("account", org)
                    account=node("Account", ident, org, f"Organization in the contacts export — {org}")
                    account.update(assignments(row,where,issues,"account"))
                    mark(ident,[row.get("accountaccess")],where)
                    add(account, where)
                    links.append(ident)
                body = "\n".join(filter(None, [mail, get("role"), org]))
                person = node("Contact", key("contact", mail), name, body, links)
                person.update(assignments(row,where,issues,"contact"))
                if row.get("collectedfrom"):
                    person["system"] = row["collectedfrom"]
                mark(person["id"],[access.declared(rel,"",levels)[0],row.get("contactaccess") or row.get("access")],where)
                if org:
                    person["why"] = {links[0]: f"Listed at {org} in {rel.name}"}
                add(person, where)
            continue
        text = p.read_text(encoding="utf-8-sig").strip()
        if "\0" in text:
            issues.append(f"Binary file {shown}. Export as UTF-8 text.")
            continue
        if not text:
            issues.append(f"Empty file {shown}")
            continue
        level, text, unknown = access.declared(rel, safe(text, shown), levels)
        if not text:
            issues.append(f"Empty file {shown}")
            continue
        title = text.splitlines()[0].lstrip("# ").strip()[:115] if text.startswith("#") else p.stem
        url = re.search(r"(?m)^https?://[^\s<>]+$", text)
        chunks = [text[i:i+40000] for i in range(0, len(text), 40000)]
        for i, body in enumerate(chunks):
            label = title + (f" ({i+1}/{len(chunks)})" if len(chunks)>1 else "")
            status = "Public" if demo and "Public product reference" in text else "Example" if demo else "Review"
            ident = key("source", f"{shown}/{i}")
            mark(ident, [unknown or level] if not i else [level], shown)
            add(node("Source", ident, label or p.name, body,
                     status=status, url=url[0] if url else ""), shown)
    for ident, names in marks.items():
        if names:
            nodes[ident]["access"] = access.strictest(names, levels)
    return nodes, issues, paths


def build(nodes, cfg, remote=()):
    """Compose from scratch each run. Keep Notes separate from generated fields."""
    remote = {r["id"]: r for r in remote}
    for ident, r in remote.items():
        if r.get("native"):
            nodes[ident] = dict(r, url=r.get("origin",""))
    def merge(n):
        r = remote.get(n["id"], {})
        for field in r.get("overrides", []):
            if field == "origin":
                n["url"] = r.get("origin", "")
            if field in ("body", "status", "title", "links", "kind", "url"):
                n[field] = r.get("origin","") if field == "url" else r[field]
        nodes[n["id"]] = n
        return n
    def evidence(n):
        return "\n".join((n["title"], n["body"], remote.get(n["id"], {}).get("notes","")))
    for n in list(nodes.values()):
        merge(n)
    def active(kind):
        return [n for n in nodes.values() if n["kind"] == kind and n["status"].lower() not in ("archived", "ignore", "ignored")]
    accounts = {n["id"]: n for n in active("Account")}
    contacts = active("Contact")
    sources = [n for kind in access.NOTES for n in active(kind)]
    items = [n for n in nodes.values() if n["id"].startswith("item-") and n["status"].lower() not in ("archived", "ignore", "ignored")]
    table = stack.kinds(cfg)
    look = stack.mentions(items)
    called = stack.names(cfg)
    named = [n for n in items if table.get(n["kind"], {}).get("match_title") and len(n["title"]) >= 8]
    by_email = {}
    for c in contacts:
        for addr in re.findall(r"[\w.+-]+@[\w.-]+", c["body"]):
            by_email[addr.casefold().rstrip(".")] = c
    def why(n, ident, reason):
        n.setdefault("why", {}).setdefault(ident, reason)
    for s in sources + items:
        text = evidence(s)
        links = list(s["links"])
        for addr in re.findall(r"[\w.+-]+@[\w.-]+", text):
            addr = addr.casefold().rstrip(".")
            c = by_email.get(addr)
            if c:
                links.extend([c["id"], *[x for x in c["links"] if x in accounts]])
                why(s, c["id"], f"Mentions {addr}")
                for x in c["links"]:
                    if x in accounts:
                        why(s, x, f"Mentions {addr}, a contact at {accounts[x]['title']}")
        for aid, a in accounts.items():
            said = next((w for w in (a["title"], *called.get(a["title"].casefold(), ())) if len(w) >= 3 and match(text, w)), None)
            if said:
                links.append(aid)
                why(s, aid, f"Names {said}")
        for other, reason in [*look(text), *((n, f"Names {n['title']}") for n in named if match(text, n["title"]))]:
            # An explicit link in either direction already says more than a mention.
            if other is not s and s["id"] not in other["links"]:
                links.append(other["id"])
                why(s, other["id"], reason)
        if not s.get("native"):
            s["links"] = list(dict.fromkeys(links))
            merge(s)
        s["_accounts"] = set(s["links"] if "links" in remote.get(s["id"],{}).get("overrides",[]) and not s.get("native") else links) & set(accounts)
    by_account = {a: [] for a in accounts}
    people_by_account = {a: [] for a in accounts}
    work_by_account = {a: [] for a in accounts}
    for n in items:
        for a in n["_accounts"]:
            if not stack.finished(n, table):
                work_by_account[a].append(n)
    for s in sources:
        for a in s["_accounts"]:
            by_account[a].append(s)
    for c in contacts:
        for a in c["links"]:
            if a in accounts:
                people_by_account[a].append(c)
                c.setdefault("why", {}).setdefault(a, f"Works at {accounts[a]['title']}")
    topics = []
    for label, phrases in cfg["topics"].items():
        found = {s["id"]: next((p for p in phrases if match(evidence(s), p)), None) for s in sources}
        hits = [s for s in sources if found[s["id"]]]
        work = {n["id"]: p for n in items if (p := next((p for p in phrases if match(evidence(n), p)), None))}
        if not hits:
            continue
        aids = sorted(set().union(*(s["_accounts"] for s in hits)))
        names = ", ".join(accounts[a]["title"] for a in aids)
        body = f"{len(hits)} matching source records across {len(aids)} linked accounts.\n{names}\n\nKeyword matches indicate mentions only. Check the latest decision before assigning cause."
        if work:
            body += f"\n\n{len(work)} work items mention it too."
        # Only phrases found in these records, so a copy never shows a word from above its level.
        texts = [evidence(s) for s in hits] + [evidence(nodes[i]) for i in work]
        body += "\n\nPhrases found: " + ", ".join(p for p in phrases if any(match(x, p) for x in texts))
        t = node("Topic", key("topic",label), label, body, [s["id"] for s in hits] + list(work))
        t["why"] = {**{s["id"]: f'Mentions "{found[s["id"]]}"' for s in hits}, **{i: f'Mentions "{p}"' for i, p in work.items()}}
        t = merge(t)
        topics.append((len(aids), t, hits))
    topics.sort(key=lambda x: -x[0])
    enabled = cfg["enabled_agents"]
    if "sales" in enabled:
        for aid, a in accounts.items():
            hits = by_account[aid]
            people = people_by_account[aid]
            work = work_by_account[aid]
            body = "Contacts\n" + "\n".join(c["title"] for c in people)
            body += "\n\nEvidence to review\n" + ("\n".join("• "+s["title"] for s in hits) or "No linked notes. Ask for the most recent conversation.")
            if work:
                body += "\n\nOpen work for this account\n" + "\n".join(f"• {n['title']} ({n['kind']}, {n['status']})" for n in work)
            body += "\n\nBefore the next call, separate open questions from resolved objections. Confirm who makes the decision."
            brief = node("Brief", "sales-"+aid, a["title"]+" — call prep", body,
                         [aid]+[n["id"] for n in people+hits+work], "Draft")
            brief["why"] = {aid: "Call prep for this account",
                            **{c["id"]: f"Contact at {a['title']}" for c in people},
                            **{s["id"]: f"Evidence about {a['title']}" for s in hits},
                            **{n["id"]: f"Open work for {a['title']}" for n in work}}
            merge(brief)
    if "marketing" in enabled:
        picks = [(k,t,h) for k,t,h in topics if k >= cfg["min_accounts"]]
        rows = [f"• {t['title']} — {k} accounts, {len(h)} sources" for k,t,h in picks]
        body = "\n".join(rows) or "No topic meets the account threshold. Collect more buyer evidence."
        body += "\n\nReview one conversation per account. Check whether buyers asked the same question before drafting shared content."
        brief = node("Brief","marketing","Recurring topics",body,[t["id"] for _,t,_ in picks],"Draft")
        brief["why"] = {t["id"]: f"Raised by {k} accounts" for k,t,_ in picks}
        merge(brief)
        for k,t,h in picks:
            task = node("Task","review-"+t["id"],"Investigate "+t["title"].lower(),
                        f"Marketing • {k} linked accounts\nCompare buyer questions, identify exceptions and check existing assets. Draft one test with a success measure. Remove customer identifiers before review.",
                        [t["id"]]+[s["id"] for s in h])
            task["why"] = {t["id"]: "Topic to investigate", **{s["id"]: f"Evidence for {t['title'].lower()}" for s in h}}
            merge(task)
    if "audit" in enabled:
        cutoff = (date.today()-timedelta(days=cfg["review_days"])).isoformat()
        check, reasons = [], {}
        # A team meeting is about projects and work. It does not need a customer.
        internal = lambda s: s["kind"]=="Meeting" and any(i.startswith("item-") for i in s["links"])
        for s in sources:
            every = [day for day, line in home.dates(evidence(s))]
            dates = [day for day in every if day<=date.today().isoformat()]
            planned = s["kind"]=="Meeting" and every  # Its date is still ahead.
            alone = not s["_accounts"] and not internal(s)
            if alone or (not dates and not planned) or (dates and max(dates)<cutoff):
                check.append(s)
                reasons[s["id"]] = ("No account match" if alone else
                                    "No valid past or current date" if not dates else f"Latest date {max(dates)} is before {cutoff}")
        task = node("Task","audit","Review evidence quality",
                    f"{len(check)} of {len(sources)} sources lack an account match or a recent date (since {cutoff}). Check dates manually. Public references may stand alone.",
                    [s["id"] for s in check])
        task["why"] = reasons
        merge(task)
    for s in sources + items:
        s.pop("_accounts",None)
    for n in nodes.values():  # Last check, so text typed in Notion is covered too.
        for field in ("title", "body", "next_step"):
            if n.get(field):
                n[field] = mask(n[field])[0]
    return list(nodes.values())
