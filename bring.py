"""Turn whatever a tool exports, or its API returns, into records. Standard library only, no network.

An agent saves what its connector gave it and points here. Nobody writes a field mapping:
the shape of the data says what is a title, a status, an owner, a text and a link. Fields without
a place of their own stay in the text, so nothing is lost when a guess is wrong.
"""
from collections import Counter
import csv
from datetime import date, datetime, timezone
from html import unescape
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import time

import access
import briefs
from engine import key as record_key, records
import intake
import stack

LEFT = "left_out.json"  # Records a person decided to keep out.
READS = {".json", ".jsonl", ".ndjson", ".csv", ".md", ".txt", ".html", ".htm", ".vtt", ".srt"}
CODE = re.compile(r"[A-Z][A-Z0-9]{0,9}-\d{1,7}")
MAIL = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
PARTS = 38000

# Names tools use for the same thing, best first. Compared without case, spaces, dots or underscores.
NAMES = dict(
    id="externalid id hsobjectid hscontactid uuid gid number key identifier ts messageid slug",
    code="identifier key ref ticketkey issuekey",
    title="title subject dealname task name summary topic objective headline displayname companyname question",
    text="description body bodytext content text notes note transcript messages comments thread details markdown plaintext summary keyresult snippet",
    status="status state dealstage stage lifecyclestage phase column resolution",
    owner="owner assignee assignees assignedto dealowner hubspotowner accountowner lead responsible dri host",
    author="author createdby user creator reporter requester",
    due="due duedate dueat dueon deadline scheduledat scheduledfor closedate targetdate launchdate publishon pubdate postdate",
    date="date started startedat start starttime sentat ts time timestamp createdat created createdate createdtime publishedat added dateadded senton",
    changed="updatedat updated lastmodifieddate hslastmodifieddate lastedited lastmodified modified modifiedat modifiedtime lasteditedtime lastactivity",
    url="url htmlurl permalink weburl link webviewlink viewurl pageurl threadurl alternatelink shorturl",
    priority="priority", next_step="nextstep nextaction", email="email emailaddress workemail primaryemail",
    first="firstname givenname", last="lastname familyname surname", company="company companyname organization organisation account accountname employer",
    role="role jobtitle position")
NAMES = {k: v.split() for k, v in NAMES.items()}
# What a file, folder or collection is called says what is in it.
KINDS = (("Contact", "contact contacts people person lead leads user users member members"),
         ("Account", "account accounts company companies customer customers organization organizations client clients"),
         ("Meeting", "meeting meetings event events calendar"),
         ("Source", "call calls thread threads message messages note notes email emails mail inbox ticket tickets conversation conversations transcript transcripts "
                    "doc docs document documents wiki page pages file files handbook discussion discussions comment comments channel review reviews survey"),
         ("Deal", "deal deals opportunity opportunities pipeline"),
         ("Issue", "issue issues bug bugs story stories pull pulls pr prs mergerequest mergerequests"),
         ("Project", "project projects epic epics initiative initiatives roadmap"),
         ("Campaign", "campaign campaigns launch launches"),
         ("Goal", "goal goals okr okrs objective objectives"),
         ("Content", "article articles post posts blog cms items content casestudy asset assets"),
         ("Task", "task tasks todo todos card cards application applications tracker"))
KINDS = [(k, set(v.split())) for k, v in KINDS]
SPECS = {"Deal": ("Sales", "deals opportunity"), "Issue": ("Product", "ticket bug"), "Project": ("Product", "epic initiative"),
         "Campaign": ("Marketing", "launch"), "Goal": ("Operations", "objective okr"), "Content": ("Marketing", "article page")}
CLOSED = re.compile(r"(?i)\b(done|closed|complete[d]?|cancel+ed|merged|shipped|released|resolved|solved|won|lost|published|archived|declined|duplicate|rejected|"
                    r"wont ?(?:do|fix)|won't (?:do|fix)|closedwon|closedlost|finished|live)\b")
NOISE = re.compile(r"(?i)^(?:_.*|.*(?:avatar|icon|cover|color|colour|locale|etag|cursor|checksum|hash|reactions?|node_?id|_?url|url_.*|links?|self|object|type|gid|uuid)|.*_url|.*_count|"
                   r"id|archived|in_trash|locked|has_more|position|sort.*)$")
CLOCK = re.compile(r"^\[[^\]]*\] (?:[^:\s][^:]{0,40}: )?")
# Places few people can open, by how they are named. Too strict is easy to undo. Too open is not.
CLOSED_PLACE = re.compile(r"(?i)(?<![a-z])(leadership|exec(?:utive)?s?|board|founders?|legal|hr|human resources|people ops|payroll|salar(?:y|ies)|compensation|m&a|acquisitions?|"
                          r"restricted|confidential|private|finance-private|investors?)(?![a-z])")
CLOSED_TEXT = re.compile(r"(?i)strictly confidential|leadership only|board only|confidential\s*[-—:.]|(?:do not|don't) (?:share|forward|distribute)(?=\W*(?:$|\n|[.!;:)]|this|these|it\b|outside|extern|beyond|with|further|wide|public|before|until|yet))|not for (?:wider )?distribution|need-to-know|need to know basis")
# "Ann Lee, Bo Chen only" is narrower than any level. A person has to decide about it.
NAME = r"[A-Z][\w'’-]+ [A-Z][\w'’-]+"
NAMED = re.compile(rf"(?:{NAME}(?:,? and |,? & |, ?)){{1,8}}{NAME},? only\b|(?:[Dd]istribution|[Cc]irculation|[Rr]estricted to|[Ee]yes only)\s*:?\s+{NAME}(?:,| and | &)")
SMALL = re.compile(r"(?i)[-_ ]+(?:leadership|private|restricted|confidential|only[-_ ]me)$")  # notion-leadership is still Notion.
PRIVATE = re.compile(r"(?i)^(?:private|confidential|restricted|internal ?only|secret|hidden)$")


def slim(name):
    return re.sub(r"[^a-z0-9]", "", str(name).casefold())


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("script", "style")
        if tag in ("p", "br", "div", "li", "tr", "h1", "h2", "h3", "h4"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        self.skip -= tag in ("script", "style") and self.skip > 0

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def untag(text):
    """HTML as plain text, without the comments that no reader sees. Anything else stays as it is."""
    text = re.sub(r"<!--.*?(?:-->|\Z)", "", text, flags=re.S)
    if not re.search(r"</?(?:p|div|br|span|li|ul|h\d|table|a|html|body)\b[^>]*>", text, re.I):
        return text
    reader = _Text()
    reader.feed(text)
    return re.sub(r"\n\s*\n+", "\n\n", unescape("".join(reader.out))).strip()


def day(value):
    """YYYY-MM-DD from a date, a timestamp or a Slack-style clock value. Empty when it is not one."""
    if isinstance(value, dict):
        value = next((value[k] for k in ("start", "dateTime", "date", "time") if value.get(k)), "")
    if isinstance(value, bool) or value is None:
        return ""
    text = str(value).strip()
    if m := re.match(r"(\d{4}-\d\d-\d\d)(?:$|[T ])", text):
        try:
            return date.fromisoformat(m[1]).isoformat()
        except ValueError:
            return ""
    if re.fullmatch(r"1\d{9}(?:\.\d+)?|1\d{12}", text):
        n = float(text)
        return datetime.fromtimestamp(n / 1000 if n > 1e11 else n, timezone.utc).date().isoformat()
    for form in ("%b %d, %Y", "%d %b %Y", "%B %d, %Y", "%d %B %Y"):
        try:
            return datetime.strptime(text, form).date().isoformat()
        except ValueError:
            pass
    return ""


def plain(value, deep=0):
    """One line for a value, however the tool wraps it: {"name": "Dan"}, [{"plain_text": "Hi"}], 12."""
    if value is None or isinstance(value, bool):
        return "yes" if value else ""
    if isinstance(value, (int, float, str)):
        return " ".join(untag(str(value)).split())
    if deep > 4:
        return ""
    if isinstance(value, list):
        return ", ".join(filter(None, (plain(v, deep + 1) for v in value[:50])))
    for k in ("displayName", "display_name", "name", "title", "plain_text", "email", "login", "username", "label", "value", "text", "content", "summary", "key", "start"):
        if value.get(k) not in (None, "", [], {}):
            return plain(value[k], deep + 1)
    kind = value.get("type")  # Notion puts the value under the name of its type.
    if isinstance(kind, str) and kind in value:
        return plain(value[kind], deep + 1)
    if isinstance(value.get("nodes"), list):
        return plain(value["nodes"], deep + 1)
    return ""


def prose(value, deep=0):
    """A text with its line breaks. A list of messages becomes who said what, and when."""
    if isinstance(value, str):
        return untag(value).strip()
    if isinstance(value, dict):
        for k in ("nodes", "messages", "comments", "content", "text", "body", "plain_text"):
            if value.get(k):
                return prose(value[k], deep + 1)
        return ""
    if not isinstance(value, list) or deep > 5:
        return plain(value)
    out = []
    for v in value:
        if not isinstance(v, dict):
            out.append(prose(v, deep + 1))
            continue
        said = next((prose(v[k], deep + 1) for k in ("text", "body", "content", "message", "comment", "plain_text", "sentence", "paragraph") if v.get(k)), "")
        who = next((plain(v[k]) for k in ("speaker", "speaker_name", "user", "author", "from", "sender", "name") if v.get(k)), "")
        when = next((d for k in ("date", "created_at", "createdAt", "time", "ts", "timestamp", "at") if (d := day(v.get(k)))), "") or plain(next((v[k] for k in ("start", "time") if v.get(k)), ""))[:10]
        if said:
            out.append((f"[{when}] " if when else "") + (f"{who}: " if who else "") + said)
    return "\n".join(filter(None, out))


def rows_of(data):
    """The list of records inside an API answer, whatever it is wrapped in."""
    if isinstance(data, list):
        return [r for r in data if isinstance(r, dict)]
    if not isinstance(data, dict):
        return []
    best = []
    for k, v in data.items():
        if isinstance(v, (list, dict)) and slim(k) not in ("messages", "comments", "transcript", "participants", "labels", "properties"):
            found = [r["node"] if set(r) <= {"node", "cursor"} and isinstance(r.get("node"), dict) else r for r in rows_of(v)]
            best = found if len(found) > len(best) else best
    whole = {slim(k) for k in data}
    return [data] if whole & {"title", "subject", "transcript", "messages", "identifier", "body"} else best


def load(path):
    """Rows of one file. A text file is one document."""
    if path.suffix.lower() in (".json", ".jsonl", ".ndjson"):
        text = path.read_text(encoding="utf-8-sig")
        try:
            return rows_of(json.loads(text))
        except json.JSONDecodeError:
            out = []
            for n, line in enumerate(text.splitlines(), 1):
                if line.strip():
                    try:
                        value = json.loads(line)
                    except json.JSONDecodeError:
                        raise ValueError(f"{path.name}, line {n}: this is not JSON.") from None
                    out += [value] if isinstance(value, dict) else rows_of(value)
            return out
    if path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as f:
            return [{k: v for k, v in row.items() if k and v} for row in csv.DictReader(f)]
    text = untag(path.read_text(encoding="utf-8-sig", errors="replace")).strip()
    # A file touched today was probably just copied here, which says nothing about its age.
    touched = path.stat().st_mtime
    touched = datetime.fromtimestamp(touched, timezone.utc).date().isoformat() if time.time() - touched > 86400 else ""
    head = re.search(r"(?m)^#\s+(.+)$", text) or re.search(r"(?m)^title:\s*[\"']?(.+?)[\"']?\s*$", text[:2000])
    when = re.search(r"(?m)^(?:date|updated|last_?updated):\s*(\S+)", text[:2000], re.I)
    return [dict(id=path.as_posix(), title=head[1] if head else path.stem.replace("-", " ").replace("_", " "), body=text, date=when[1] if when else touched)] if text else []


def flat(row):
    """Notion and Jira keep the real fields one level down."""
    out = dict(row)
    for k in ("properties", "fields", "attributes", "data"):
        if isinstance(row.get(k), dict):
            out = {**{a: b for a, b in out.items() if a != k}, **row[k]}
    for k in [k for k in out if str(k).startswith(("date:", "userDefined:"))]:  # How Notion's connector names some fields.
        value, (_, name, *part) = out.pop(k), k.split(":")
        if part in ([], ["start"]):
            out.setdefault(name, value)
    return out


def pick(row, what, used):
    """The first field that holds this, by the names tools give it."""
    by = {}
    for k in row:
        by.setdefault(slim(k), k)
    for name in NAMES[what]:
        if name in by and row[by[name]] not in (None, "", [], {}):
            used.add(by[name])
            return row[by[name]]
    return ""


def guess(where, rows):
    """What the rows of one file are. The fields decide, then the name of the file or folder."""
    fields = Counter(slim(k) for r in rows[:200] for k, v in flat(r).items() if v not in (None, "", [], {}))
    has = lambda *names: any(fields[n] * 2 >= min(len(rows), 200) for n in names)
    if has("messages", "transcript"):
        return "Source"
    for word in [w for part in reversed(where) for w in reversed(re.findall(r"[a-z]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", part).casefold()))]:
        for kind, words in KINDS:
            if word in words:
                return "Issue" if kind == "Source" and has("identifier", "pullrequest") else kind
    if has("dealname", "dealstage"):
        return "Deal"
    if has("email", "emailaddress") and not has("subject", "body", "text"):
        return "Contact"
    if has("identifier", "pullrequest") or has("key") and has("status", "summary"):
        return "Issue"
    if has("guests", "attendees"):
        return "Meeting"
    if has("assignee", "duedate", "due") and has("status", "state"):
        return "Task"
    if has("domain") and has("name"):
        return "Account"
    # A row that has a status and no text of its own is something to do, not something to read.
    return "Task" if has("status", "stage") and not has("body", "content", "text", "description", "plaintext", "markdown", "html") else "Source"


def convert(row, kind, system, level):
    """One record, and what is needed to link it once every file is read."""
    used, raw = set(), row
    row = flat(row)
    if kind == "Contact":
        name = plain(pick(row, "title", used)) or ""
        first, last = plain(pick(row, "first", used)), plain(pick(row, "last", used))
        mail = MAIL.search(plain(pick(row, "email", used)))
        return dict(kind="contact", system=system, email=mail[0] if mail else "", name=(" ".join(filter(None, (first, last))) or name)[:120],
                    company=plain(pick(row, "company", used))[:120], role=plain(pick(row, "role", used))[:120], access=level), row, set()
    ident = plain(pick(raw, "id", used)) or plain(pick(row, "id", used))
    code = next((c for k in (raw, row) if CODE.fullmatch(c := plain(pick(k, "code", used)))), "")
    if code:
        ident = code
    repo = None
    if isinstance(raw.get("number"), int) and (repo := re.search(r"github\.com/([\w.-]+/[\w.-]+)/", str(raw.get("html_url") or raw.get("url") or ""))):
        ident = f"{repo[1]}#{raw['number']}"
    title = next((plain(v) for v in row.values() if isinstance(v, dict) and v.get("type") == "title"), "") or plain(pick(row, "title", used))
    text, mine = "", set()
    for name in NAMES["text"]:  # A ticket has a description and a thread. Both matter.
        for k in row:
            if slim(k) == name and k not in used and (said := prose(row[k])) and said not in text:
                text += ("\n\n" if text else "") + said
                mine.add(k)
    used |= mine
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if not title:  # A table of jobs or applications often has no title, only a role and a company.
        both = [plain(pick(row, k, set())) for k in ("role", "company")]
        title = ", ".join(both) if all(both) else ""
    channel = plain(row.get("channel") or row.get("channel_name"))
    when = day(pick(row, "date", used))
    if not title and channel:
        title = f"{channel.lstrip('#')}: {re.sub(CLOCK, '', lines[0]) if lines else when}"
    title = " ".join((title or re.sub(r"^#+\s*", "", lines[0] if lines else "") or ident).split())
    if re.fullmatch(r"[0-9a-f-]{24,}", title):
        title = "Untitled"
    link = next((v for v in (plain(pick(raw, "url", used)), plain(pick(row, "url", used))) if re.fullmatch(r"https?://[^\s<>]{1,1990}", v)), "")
    ident = ident or link
    if briefs.mask(ident)[1]:  # Some tools use ids that look like keys. A short code for it works as well and gives nothing away.
        ident = "id-" + sha256(ident.encode()).hexdigest()[:20]
    status = plain(pick(row, "status", used))
    if raw.get("merged_at") or raw.get("mergedAt") or (isinstance(raw.get("pull_request"), dict) and raw["pull_request"].get("merged_at")):
        status = "Merged"
    changed = day(pick(row, "changed", used))
    owner = plain(pick(row, "owner", used))
    if not owner and (kind in ("Source", "Content") or "/pull/" in link or "/merge_requests/" in link):
        owner = plain(pick(row, "author", used))  # Whoever reports an issue does not own it. Whoever opens a change does.
    due, priority, step = day(pick(row, "due", used)), plain(pick(row, "priority", used)), plain(pick(row, "next_step", used))
    rest = [(k, v) for k, v in row.items() if k not in used and not NOISE.match(k) and v not in (None, "", [], {}, False)]
    extra = [f"{str(k).replace('_', ' ').strip().capitalize()}: {said[:400]}" for k, v in rest if (said := day(v) or plain(v)) and not re.fullmatch(r"[0-9a-f-]{24,}|\d{9,}", said)]
    hidden = any(PRIVATE.match(str(k)) and v in (True, "true", "yes") or slim(k) in ("visibility", "sharing", "privacy", "access") and PRIVATE.match(plain(v)) for k, v in row.items())
    if kind == "Source" and changed and not {slim(k) for k in row} & {"messages", "transcript", "started", "start", "ts"}:
        when = max(when, changed)  # A document is as old as its last edit. A call is as old as the call.
    record = dict(system=system, external_id=ident[:300], title=title[:115].strip(), access=level, url=link, date=when or changed)
    if len(title) > 115:
        text = title + "\n\n" + text
    if kind == "Source":
        if owner and "host" not in {slim(k) for k in used}:
            extra.insert(0, f"By: {owner}")
        if status:
            extra.insert(0, f"Status: {status}")
        record.update(kind="source", people=[])
    else:
        record.update(kind="item", type=kind, status=status[:60], owner=owner[:200], due=due, next_step=step[:300], people=[], links=[], date=when if kind != "Meeting" else when)
        if repo:  # "Closes #12" means number 12 in the same repository.
            record["links"] = [f"{access.slug(system)}/{repo[1]}#{n}".casefold() for n in dict.fromkeys(re.findall(r"(?<![\w/&])#(\d{1,7})\b", title + "\n" + text)) if int(n) != raw["number"]][:60]
        if priority and not re.fullmatch(r"\d+", priority):
            extra.append(f"Priority: {priority}")
    everyone = [m.casefold() for m in dict.fromkeys(MAIL.findall(json.dumps(raw, ensure_ascii=False)))]
    record["people"] = everyone[:100] if kind in ("Source", "Meeting") else []
    record["text"] = "\n\n".join(filter(None, ["\n".join(extra) if kind != "Source" else "", text, "\n".join(extra) if kind == "Source" else ""])).strip() or title
    place = " / ".join(plain(row.get(k)) for k in ("folder", "path", "space", "teamspace", "drive", "channel", "channel_name", "parent") if row.get(k))
    hidden = hidden or CLOSED_PLACE.search(place) or CLOSED_TEXT.search(text[:600] + " " + title)
    return record, row, {"hidden"} if hidden else set()


def _refs(row):
    """(field, value) for every plain value that may be another record's id."""
    for k, v in row.items():
        for x in v if isinstance(v, list) else [v]:
            if isinstance(x, dict):
                for name in ("identifier", "key", "id"):
                    if isinstance(x.get(name), (str, int)):
                        yield k, str(x[name])
            elif isinstance(x, (str, int)) and not isinstance(x, bool) and 1 < len(str(x)) <= 80:
                yield k, str(x)


def read(paths, system="", kind="", level=""):
    """Every file under the paths as (where, system, kind, rows). Folder names stand for the tool."""
    out = []
    for given in map(Path, paths):
        if not given.exists():
            raise ValueError(f"{given} does not exist.")
        base = given if given.is_dir() else given.parent
        files = sorted(p for p in given.rglob("*") if p.is_file() and p.suffix.lower() in READS and not any(x.startswith(".") for x in p.relative_to(base).parts)) if given.is_dir() else [given]
        texts = {}
        for path in files:
            if path.suffix.lower() not in READS:
                raise ValueError(f"{path.name}: save it as JSON, JSON Lines, CSV, Markdown, HTML or text first.")
            parts = path.relative_to(base).parts
            tool = system or (parts[0] if len(parts) > 1 else base.name if given.is_dir() else path.stem)
            rows = load(path)
            if path.suffix.lower() in (".json", ".jsonl", ".ndjson", ".csv"):
                if rows:
                    out.append((str(path.relative_to(base)), tool, kind or guess([tool, *parts[1:-1], path.stem] if len(parts) > 1 else [tool, path.stem], rows), rows))
            elif rows:
                rows[0]["id"] = path.relative_to(base).as_posix()
                texts.setdefault(tool, []).append(rows[0])
        out += [(f"{tool} text files", tool, kind or "Source", rows) for tool, rows in texts.items()]
    if not out:
        raise ValueError("Nothing to read there. Save each tool's records as JSON, JSON Lines, CSV or Markdown.")
    return out


def add(folder, cfg, paths, system="", kind="", level="", hold=None):
    """Stage everything found. Returns what to show the person. Nothing is in the map until they agree."""
    found, levels = read(paths, system, kind, level), access.names(cfg)
    if level and not (level := access.find(level, levels)):
        raise ValueError("--level must be one of: " + ", ".join(levels))
    kinds = dict(cfg.get("kinds", {}))
    teams = cfg["workspace"]["teams"]
    ready, by, report = [], {}, []
    for where, tool, what, rows in found:
        if not access.slug(tool):
            raise ValueError(f"{where}: say which tool this is with --system.")
        seen, skipped, top = Counter(), Counter(), levels[len(cfg["access"]["levels"]) - 1]
        closed_place = CLOSED_PLACE.search(f"{tool} {where}")
        tool = tool if system else SMALL.sub("", tool) or tool
        for row in rows:
            record, fields, flags = convert(row, what, tool[:40], level)
            if what == "Contact" and not record["email"]:
                skipped["no email address"] += 1
                continue
            if what != "Contact":
                if not record["external_id"]:
                    # Without an id of its own, the same title in the same place is the same record.
                    record["external_id"] = f"{access.slug(where)}/{record_key('row', record['title'] + record['date'])[-14:]}"
            if (flags or closed_place) and not level:
                record["access"] = top
                seen[f"look restricted, so only {top} will see them"] += 1
            entry = (record, fields, where, what)
            ready.append(entry)
            for name in ("id", "identifier", "key", "hs_object_id", "slug", "number", "ts"):
                if row.get(name) not in (None, ""):
                    by.setdefault(str(row[name]), []).append(entry)
        report.append((where, tool, what, len(rows), seen, skipped))
        if what in SPECS or what not in ("Account", "Task", "Meeting", "Source", "Contact"):
            team, words = SPECS.get(what, ("", ""))
            spec = dict(kinds.get(what) or dict(plural=what + "s" if what != "Content" else "Content", team=team if team in teams else "", words=words.split(), done=[]))
            closed = {s.casefold() for s in (r["status"] for r, _, w, k in ready if k == what) if CLOSED.search(s)}
            spec["done"] = sorted({*(w.casefold() for w in spec.get("done", [])), *closed})[:60]
            kinds[what] = spec
    # A shared id between two files is the strongest link there is.
    joined = 0
    names = {str(r["external_id"]): r for r, _, _, k in ready if k == "Account"}
    for record, fields, where, what in ready:
        for field, value in _refs(fields):
            for other, _, _, kind_ in by.get(value, ()):
                hint = slim(field)
                sure = len(value) >= 6 or CODE.fullmatch(value) or any(w in hint for k, words in KINDS if k == kind_ for w in words)
                if other is record or not sure or slim(field) in ("id", "number", "slug", "ts") or value == record.get("external_id"):
                    continue
                if what == "Contact":
                    record["company"] = record["company"] or (other["title"][:120] if kind_ == "Account" else "")
                elif kind_ != "Contact" and what != "Source":
                    record["links"].append(access.slug(other["system"]) + "/" + other["external_id"])
                    joined += 1
                elif kind_ == "Account" and other["title"] not in record["text"]:
                    record["text"] += f"\n\nAbout: {other['title']}"  # Naming the customer is what links a note.
                    joined += 1
    cfg = dict(cfg, kinds=kinds)
    stack.kinds(cfg)
    if kinds != load_kinds(folder):
        settings = json.loads((folder / "settings.json").read_text(encoding="utf-8"))
        stack.store(folder / "settings.json", dict(settings, kinds=kinds))
    # Reading a file again replaces what is still waiting from it, even when its records now count as something else.
    earlier = {(access.slug(f["system"]), f["where"]): f for f in stack.read(folder / "brought.json", {}).get("files", [])}
    here = [(access.slug(tool), where) for where, tool, *_ in report]
    waiting, held, kept = intake.pending(folder) if earlier and hold is None else {}, {}, {}
    old = {key for place in here for key in earlier.get(place, {}).get("keys", ()) if key in waiting}
    for r in (waiting[key] for key in old):
        if r["kind"] != "contact":
            held.setdefault((access.slug(r["system"]), r["external_id"]), []).append(r["access"])
    left = set(stack.read(folder / LEFT, []))
    failed, staged = Counter(), []
    for record, _, where, what in ready:
        text = record.get("text", "")
        pieces = [text[i:i + PARTS] for i in range(0, len(text), PARTS)] or [""]
        for n, piece in enumerate(pieces, 1):
            one = dict(record)
            if what != "Contact":
                one["text"] = piece
            if n > 1:
                one.update(external_id=f"{record['external_id']} part {n}", title=f"{record['title'][:100]} (part {n})")
            if before := held.get((access.slug(one["system"]), one.get("external_id"))):
                one["access"] = access.strictest([one.get("access", ""), *before], levels)
            if "links" in one:
                one["links"] = list(dict.fromkeys(one["links"]))[:200]
            if intake.ident(one) in left:
                continue
            try:
                kept.setdefault((access.slug(record["system"]), where), []).append(intake.stage(folder, one, levels, hold))
                staged.append(one)
            except ValueError as exc:
                failed[f"{where}: {exc}"] += 1
    for key in old - {key for keys in kept.values() for key in keys}:
        (folder / "intake" / (key + ".json")).unlink()
        stack.withhold(folder, waiting[key]["system"], key, "", ())
    files = [f for place, f in earlier.items() if place not in here]
    files += [dict(where=w, system=t, kind=k, records=n, keys=kept.get((access.slug(t), w), [])) for w, t, k, n, _, _ in report]
    stack.store(folder / "brought.json", dict(at=stack.stamp(), files=files))
    return show(report, staged, failed, joined)


def load_kinds(folder):
    return json.loads((folder / "settings.json").read_text(encoding="utf-8")).get("kinds", {})


def show(report, staged, failed, joined):
    out = ["Read, but not added yet:", ""]
    for where, tool, what, n, seen, skipped in report:
        out.append(f"  {tool} / {where}: {n} records, treated as {what}" + "".join(f". {c} {why}" for why, c in {**seen, **{f'left out, {k}': v for k, v in skipped.items()}}.items()))
    if any(seen for *_, seen, _ in report):
        out += ["", "Ask the person whether the restricted ones are right. To open a file to more people, add it again by itself with --level Team."]
    out += ["", f"{joined} links between records came from the tools' own ids. Names, emails and ticket codes link the rest."]
    if undated := sum(not r.get("date") for r in staged if r["kind"] == "source"):
        out += ["", f"{undated} documents have no date, so nobody is warned when they get old. Add a date field if the tool has one."]
    if failed:
        out += ["", "Could not be read:", *(f"  {c} in {why}" for why, c in failed.most_common(8))]
    if named := [r for r in staged if NAMED.search(r.get("text", "")[:900])]:
        out += ["", "These name the only people who may read them, and a level is wider than that. Ask the person whether to leave them out:"]
        out += [f"  {r['title']} (now {r['access'] or 'the default level'})" for r in named[:12]]
        out += ["To leave one out, now or later: python3 kit.py add --leave-out \"its title\""]
    kinds = {}
    for r in staged:
        kinds.setdefault(r.get("type") or r["kind"].capitalize(), []).append(r)
    out += ["", "One of each, to check that the fields landed right:"]
    for name, rows in kinds.items():
        r = max(rows, key=lambda r: sum(bool(v) for v in r.values()))
        out.append(f"  {name}: " + " | ".join(f"{k}={str(r[k])[:70]}" for k in ("title", "name", "company", "status", "owner", "due", "date", "role") if r.get(k)))
    return "\n".join(out)


def leave_out(folder, titles):
    """Take records out, waiting or approved, and never read them in again. Returns the titles taken out."""
    wanted = {" ".join(t.split()).casefold() for t in titles}
    found, gone = [], stack.read(folder / LEFT, [])
    for path in [*(folder / "intake").glob("*.json"), *(folder / "items").glob("*/*.json"), *(folder / "inbox").glob("*/*.md")]:
        text = path.read_text(encoding="utf-8")
        title = json.loads(text).get("title", "") if path.suffix == ".json" else text.partition("\n")[0].removeprefix("# ")
        if re.sub(r" \(part \d+\)$", "", " ".join(title.split())).casefold() in wanted and re.fullmatch(r"[0-9a-f]{14}", path.stem):
            path.unlink()
            gone.append(path.stem)
            found.append(title)
    stack.store(folder / LEFT, sorted(set(gone)))
    return list(dict.fromkeys(found))


def remember(folder, cfg):
    """Once approved, each tool is part of the plan, so a daily run knows what to read again and says when it gets old."""
    brought = stack.read(folder / "brought.json")
    if not brought:
        return
    data = stack.read(folder / "stack.json") or dict(workspace=dict(mode="existing"), systems=[])
    was = stack.approved(folder, data) if data["systems"] else True
    known = {access.slug(s["name"]): s for s in data["systems"]}
    for f in brought["files"]:
        s = known.get(access.slug(f["system"]))
        name = re.sub(r"\.\w+$", "", f["where"].replace("\\", "/").rpartition("/")[2])
        if not s:
            s = dict(name=f["system"][:40], reader="agent", scope="What the admin approved when it was first added", every_hours=24, collections=[])
            known[access.slug(f["system"])] = s
            data["systems"].append(s)
        if s.get("reader", "agent") == "agent" and not any(c["name"] == name for c in s["collections"]):
            s["collections"].append(dict(name=name, kind=f["kind"]))
    stack.validate(data, cfg)
    stack.store(folder / "stack.json", data)
    if was:  # Never approves a plan somebody else wrote and nobody has agreed to.
        stack.approve(folder, data)
        for system in {f["system"] for f in brought["files"]}:
            stack.collected(folder, cfg, system, brought["at"])
    (folder / "brought.json").unlink()
