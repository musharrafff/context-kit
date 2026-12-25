"""Ranked passage search over one snapshot. Standard library only, no network.

An agent needs the sentence that matters, not the first lines of a document. So records are
split into short passages, ranked against the task, and the best passage is what gets quoted.
bridge() follows a problem to the work on it when the two share no link, name or code.
"""
from collections import Counter
from functools import lru_cache
import math
import re

SIZE = 420
NAME = 2.2
WORD = re.compile(r"[^\W_]+(?:[.,']\d+)*")
STOP = set("a about after again all also am an and any are as at be been before being but by can could did do does doing done for from get go got had "
           "has have he her here him his how i if in into is it its just let like ll make me more most my need no nor not now of off on once only or "
           "other our out over own please re s same she should so some such t than that the their them then there these they this those through to "
           "too under until up us ve very was we were what when where which while who whom why will with would yes you your yet still one "
           "tell know find look give want thing things really show shows showed shown".split())
# People name the place, not the product: "by email" means Gmail or Outlook.
PLACES = {"email": "gmail outlook mail mailbox inbox", "chat": "slack teams discord", "call": "gong fathom fireflies granola zoom", "drive": "google-drive dropbox onedrive sharepoint",
          "ticket": "linear jira zendesk intercom freshdesk", "crm": "hubspot salesforce pipedrive attio", "code": "github gitlab bitbucket", "social": "buffer hootsuite"}
# What people say about a request, not what the request is about.
ASK = set("answer anyone already anything assess check claim claims current currently document draft drafting everything explain figure identify list "
          "outline overview planned plan prepare preparing present report review reviewing right someone something start starting status "
          "summarise summarize summary task today tomorrow track update week work working write writing".split())
DAYS = set("january february march april may june july august september october november december monday tuesday wednesday thursday friday saturday sunday "
           "jan feb mar apr jun jul aug sep sept oct nov dec mon tue wed thu fri sat sun".split())
NUMBERS = {w: str(n) for n, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
NUMBERS.update(fifteen="15", twenty="20", thirty="30", forty="40", fifty="50", sixty="60", ninety="90")


@lru_cache(maxsize=200_000)
def stem(word):
    """Alerts, alerting and alerted meet at alert. Crude on purpose: the same rule runs on both sides."""
    word = NUMBERS.get(word, word)
    if len(word) < 4 or word.isdigit():
        return word
    for end, put in (("ational", "ate"), ("isation", "iz"), ("ization", "iz"), ("ising", "iz"), ("izing", "iz"), ("ised", "iz"), ("ized", "iz"),
                     ("ise", "iz"), ("ize", "iz"), ("ations", "at"), ("ation", "at"), ("ments", ""), ("ment", ""), ("ingly", ""), ("ing", ""), ("edly", ""),
                     ("ies", "y"), ("ied", "y"), ("ed", ""), ("sses", "ss"), ("es", ""), ("ss", "ss"), ("s", ""), ("e", "")):
        if word.endswith(end) and len(word) - len(end) + len(put) >= 3:
            word = word[:-len(end)] + put
            break
    return word[:-1] if len(word) > 4 and word[-1] == word[-2] and word[-1] not in "ls" else word


# Too general to show that two records are about the same thing.
WEAK = {stem(w) for w in ("new add added adding fix fixed issue issues support customer customers team call notes meeting internal first next draft "
                         "set all page data update updates request question plan project follow renewal deal account").split()}


def terms(text):
    return [stem(w) for w in WORD.findall(text.casefold()) if w not in STOP]


def place(system):
    """The tool a record came from, by its name and by what people call it."""
    names = set(re.split(r"[\s_-]+", str(system or "").casefold())) | {str(system or "").casefold()}
    return " ".join([str(system or ""), *(word for word, tools in PLACES.items() if names & set(tools.split()))])


def passages(body):
    """Short stretches of a text that read on their own. A long line is cut at sentences."""
    out = [""]
    for line in body.splitlines():
        line = line.strip()
        for part in re.split(r"(?<=[.!?])\s+(?=[A-Z\"“\[])", line) if len(line) > SIZE else [line]:
            for piece in (part[i:i + SIZE] for i in range(0, len(part), SIZE)):
                if out[-1] and len(out[-1]) + len(piece) > SIZE:
                    out.append("")
                out[-1] += ("\n" if out[-1] and piece else "") + piece
    return [p for p in out if p.strip()] or [""]


class Index:
    """BM25 over records, with their title and fields counted beside the text."""

    def __init__(self, rows, shown=lambda r: str(r.get("body") or "").partition("\n\nTeam notes\n")[0], who=lambda r: str(r.get("owner") or "")):
        self.rows, self.shown = {r["id"]: r for r in rows}, shown
        self.docs, self.heads, self.where, self.lift = {}, {}, {}, frozenset()
        for i, r in self.rows.items():
            head = terms(" ".join([str(r.get("title") or ""), str(r.get("ref") or "")]))
            rest = terms(" ".join([shown(r), str(r.get("next_step") or ""), str(r.get("stage") or ""), str(r.get("status") or ""), str(r.get("team") or ""), who(r), place(r.get("system"))]))
            self.heads[i], self.docs[i] = set(head), Counter(head * 3 + rest)
            for t in self.docs[i]:
                self.where.setdefault(t, []).append(i)
        self.size = {i: sum(d.values()) for i, d in self.docs.items()}
        self.mean = sum(self.size.values()) / max(1, len(self.size)) or 1

    def idf(self, term):
        n = len(self.where.get(term, ()))
        return math.log(1 + (len(self.rows) - n + 0.5) / (n + 0.5)) if n else 0

    def rank(self, query, keep=lambda r: True):
        """[(score, id)] best first. query is {term: weight}. lift raises records only this audience may see."""
        score = Counter()
        for t, weight in query.items():
            worth = weight * self.idf(t)
            for i in self.where.get(t, ()):
                n = self.docs[i][t]
                # Length counts little: a long call transcript is as good a source as a short note.
                score[i] += worth * n * 2.2 / (n + 1.2 * (0.6 + 0.4 * self.size[i] / self.mean))
        return sorted(((s * (1.3 if i in self.lift else 1), i) for i, s in score.items() if keep(self.rows[i])), key=lambda x: (-x[0], x[1]))

    def value(self, words, query):
        """How well one passage answers the query."""
        have = set(words)
        return sum(w * self.idf(t) for t, w in query.items() if t in have) / (1 + 0.15 * math.log1p(len(words)))

    def quote(self, i, query, clean, n=1):
        """The passages of one record that speak to the query, in reading order."""
        text = "\n".join(clean(x) for x in self.shown(self.rows[i]).splitlines())
        if len(text) <= SIZE * (n + 1):
            return " ".join(text.split())
        parts = passages(text)
        best = sorted(range(len(parts)), key=lambda k: (-self.value(terms(parts[k]), query), k))[:n]
        out, last = "", -1
        for k in sorted(best):
            out += ("" if not out and k == 0 else " … " if k != last + 1 else " ") + " ".join(parts[k].split())
            last = k
        return out.strip() + (" …" if last < len(parts) - 1 else "")

    def bridge(self, notes, others, skip=(), n=5):
        """Records about the same thing as something said in notes, though they share no link, name or code.

        A customer says "the alert came 14 minutes late". The ticket is called "Alerts slow under load" and names nobody.
        Returns [(strength, id, note id, words they share)], best first. The agent sees both sides and judges.
        """
        spots = [(i, set(terms(p))) for i in notes for p in passages(self.shown(self.rows[i]))]
        said = set().union(*(words for _, words in spots)) if spots else set()
        found = []
        for i in others:
            about = {t: self.idf(t) for t in self.heads[i] if t not in skip and t not in WEAK}
            if len(about) < 2 or len(about.keys() & said) < 2:
                continue
            # The title says what a record is about. Its text only settles ties.
            whole, more = sum(about.values()), {t for t in self.docs[i] if t not in skip and t not in WEAK} - about.keys()
            best = (0, "", ())
            for note, words in spots:
                hit = about.keys() & words
                if len(hit) > 1:
                    best = max(best, (sum(about[t] for t in hit) / whole + min(0.2, 0.01 * sum(self.idf(t) for t in more & words)), note, tuple(sorted(hit))))
            if best[0] >= 0.45 and sum(about[t] for t in best[2]) >= 0.8 * math.log(1 + len(self.rows)):
                found.append((best[0] * math.sqrt(sum(about[t] for t in best[2])), i, best[1], best[2]))
        return sorted(found, key=lambda x: (-x[0], x[1]))[:n]

    def spell(self, i, stems):
        """Stems as the record writes them."""
        full = {}
        for w in WORD.findall((str(self.rows[i].get("title")) + " " + self.shown(self.rows[i])).casefold()):
            full.setdefault(stem(w), w)
        return [full.get(t, t) for t in stems]


def named(text):
    """Names in a request, such as a project. A capital inside a sentence marks one: {stem: as written}."""
    return {stem(w.casefold()): w for w in re.findall(r"(?<=[a-z0-9,] )[A-Z][^\W_]{2,}", text) if w.casefold() not in STOP | ASK | DAYS}


def query(text, drop=()):
    """Weights for a request in plain words. drop holds terms to leave out, such as a customer's name."""
    out = {}
    for w in WORD.findall(text.casefold()):
        if w not in STOP and (t := stem(w)) not in drop:
            out[t] = max(out.get(t, 0), 0.35 if w in ASK else 1.0)
    return out
