"""Ranked passage search over one snapshot. Standard library only, no network.

An agent needs the sentence that matters, not the first lines of a document. So records are
split into short passages, ranked against the task, and the best passage is what gets quoted.
bridge() follows a problem to the work on it when the two share no link, name or code.
"""
from bisect import bisect_left
from collections import Counter
from functools import lru_cache
from hashlib import blake2b
from heapq import nsmallest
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


def passages(body, SIZE=SIZE):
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


WEIGHT = re.compile(r"(?i)\b(?:must|need|needs|require[sd]?|until|unless|before|condition|deadline|sign|signed|signing|agreed?|decided|decision|approved?|rejected|blocked|blocker|risk|waiting|promised?|commit(?:ted)?|"
                    r"cancel|competitor|discount|penalty|guarantee|proof|freeze|delayed|escalat\w+|\d+ (?:days?|weeks?|minutes?|hours?)|\d+(?:\.\d+)?%)(?!\w)|[$€£]\d")
FIELD = re.compile(r"[A-Z][^:.!?\n]{1,30}: +([^\n]*[^.!?\s])")


def once(text, title=""):
    """A text without what it says twice: repeated lines, the list of people, and closing fields that only repeat names from above."""
    return _once(text, title)[0]


def _once(text, title=""):
    """The same, and where its closing fields start, such as a call's length and tags."""
    lines, out, seen = re.sub(r"\n\s*People\n(?:[^\n]{1,80}(?:\n|\Z))+", "\n", text + "\n").splitlines(), [], set()
    end = max((k for k, line in enumerate(lines) if line.rstrip().endswith((".", "!", "?", "…"))), default=len(lines))
    said = set(WORD.findall((title + " " + " ".join(lines[:end + 1])).casefold()))
    close = None
    for k, line in enumerate(lines):
        if k == end + 1:
            close = len("\n".join(out))
        plain = " ".join(line.split())
        if plain == "[redacted]" or len(plain) > 30 and plain in seen:
            continue
        if k > end and (field := FIELD.fullmatch(plain)) and not any(c.isdigit() for c in field[1]) and said.issuperset(WORD.findall(field[1].casefold())):
            continue
        seen.add(plain)
        out.append(line)
    if any(line.strip() and not FIELD.fullmatch(" ".join(line.split())) and line.strip() != "[redacted]" for line in lines[end + 1:]):
        close = None  # A list without full stops is text, not closing fields.
    return "\n".join(out).rstrip(), close


class Postings:
    """{word: records that hold it}. Starting from an older one costs only what changed, and leaves the older one as it was."""

    def __init__(self, old=None):
        self.at, self.own, self.order, self.blob = dict(old.at) if old else {}, set(), old.order if old else None, None
        self.shared, self.fresh = bool(old), set()

    def _mine(self, word):
        if word not in self.at:
            self.at[word] = []
            self.fresh.add(word)
        elif self.shared and word not in self.own:
            self.at[word] = list(self.at[word])
        if self.shared:
            self.own.add(word)
        return self.at[word]

    def change(self, ident, now, was=frozenset()):
        for w in now if not was else now - was:
            self._mine(w).append(ident)
        for w in was - now if was else ():
            self._mine(w).remove(ident)

    def starting(self, stem):
        """Records with a word that starts like this."""
        if self.order is None or self.fresh:
            self.order, self.fresh = sorted(self.at) if self.order is None else sorted([*self.order, *self.fresh]), set()
        out, k = set(), bisect_left(self.order, stem)
        while k < len(self.order) and self.order[k].startswith(stem):
            out.update(self.at[self.order[k]])
            k += 1
        return out

    def within(self, part):
        """Records with a word that has this inside it."""
        self.blob = self.blob or "\n" + "\n".join(self.at) + "\n"
        out, k = set(), self.blob.find(part)
        while k >= 0:
            end = self.blob.index("\n", k)
            out.update(self.at[self.blob[self.blob.rindex("\n", 0, k) + 1:end]])
            k = self.blob.find(part, end)
        return out


@lru_cache(maxsize=200_000)
def _counted(mark, texts):
    """The words of one record. Every access level that holds it shares the answer."""
    head, rest = map(terms, texts.pair)
    counts = Counter(head * 3 + rest)
    return frozenset(head), dict(counts), sum(counts.values())


class _Texts:
    """Two texts that count as one thing to remember, by mark alone, so the cache does not hold them."""
    def __init__(self, pair):
        self.pair = pair

    def __eq__(self, other):
        return True

    def __hash__(self):
        return 0


def counted(head, rest):
    texts = _Texts((head, rest))
    try:
        return _counted(blake2b((head + "\0" + rest).encode("utf-8", "replace"), digest_size=16).digest(), texts)
    finally:
        texts.pair = None


class Index:
    """BM25 over records, with their title and fields counted beside the text. old is an earlier one to start from."""

    def __init__(self, rows, shown=lambda r: str(r.get("body") or "").partition("\n\nTeam notes\n")[0], who=lambda r: str(r.get("owner") or ""), old=None):
        self.rows, self.shown = {r["id"]: r for r in rows}, shown
        self.docs, self.heads, self.size, self.lift, self.worth, self.spots = {}, {}, {}, frozenset(), {}, {}
        words, self.about = Postings(old and old.words), Postings(old and old.about)
        for i, r in self.rows.items():
            if old and (old.rows.get(i) is r or old.rows.get(i) == r):
                self.heads[i], self.docs[i], self.size[i] = old.heads[i], old.docs[i], old.size[i]
                continue
            head = " ".join([str(r.get("title") or ""), str(r.get("ref") or "")])
            rest = " ".join([shown(r), str(r.get("next_step") or ""), str(r.get("stage") or ""), str(r.get("status") or ""), str(r.get("team") or ""), who(r), place(r.get("system"))])
            self.heads[i], self.docs[i], self.size[i] = counted(head, rest)
            before = old and i in old.docs
            words.change(i, self.docs[i].keys(), old.docs[i].keys() if before else frozenset())
            about_was = old.heads[i] if before else frozenset()
            self.about.change(i, self.heads[i], about_was)
        for i in old.rows.keys() - self.rows.keys() if old else ():
            words.change(i, frozenset(), old.docs[i].keys())
            self.about.change(i, frozenset(), old.heads[i])
        self.words, self.where = words, words.at
        self.mean = sum(self.size.values()) / max(1, len(self.size)) or 1

    def idf(self, term):
        if term not in self.worth:
            n = len(self.where.get(term, ()))
            self.worth[term] = math.log(1 + (len(self.rows) - n + 0.5) / (n + 0.5)) if n else 0
        return self.worth[term]

    def rank(self, query, keep=None, floor=0, top=0):
        """[(score, id)] best first. query is {term: weight}. lift raises records only this audience may see.
        floor leaves out what scores below that part of the best. top is how many to give."""
        score, docs, size, mean, rows = {}, self.docs, self.size, self.mean, self.rows
        for t, weight in query.items():
            worth = weight * self.idf(t)
            for i in self.where.get(t, ()):
                n = docs[i][t]
                # Length counts little: a long call transcript is as good a source as a short note.
                score[i] = score.get(i, 0) + worth * n * 2.2 / (n + 1.2 * (0.6 + 0.4 * size[i] / mean))
        for i in self.lift & score.keys() if self.lift else ():
            score[i] *= 1.3
        found = [(-s, i) for i, s in score.items() if keep is None or keep(rows[i])]
        if floor and found:
            least = min(found)[0] * floor
            found = [x for x in found if x[0] <= least]
        return [(-s, i) for s, i in (nsmallest(top, found) if top else sorted(found))]

    def value(self, words, query):
        """How well one passage answers the query."""
        have = set(words)
        return sum(w * self.idf(t) for t, w in query.items() if t in have) / (1 + 0.15 * math.log1p(len(words)))

    def quote(self, i, query, clean, n=1, size=SIZE, weigh=False):
        """The passages of one record that speak to the query, in reading order."""
        text, close = _once("\n".join(clean(x) for x in self.shown(self.rows[i]).splitlines()), clean(self.rows[i]["title"]))
        if len(text) <= size * n + size // 4:
            return " ".join(text.split())
        parts = passages(text[:close or None], size)
        worth = [self.value(terms(p), query) for p in parts]
        if weigh:  # A task needs what was asked for, promised or decided. Greetings share words with it too.
            most = max(worth) or 1
            worth = [w + 0.5 * most * min(1, len({m.casefold() for m in WEIGHT.findall(p)}) / 4) for w, p in zip(worth, parts)]
        best = sorted(range(len(parts)), key=lambda k: (-worth[k], k))[:n]
        out, last = "", -1
        for k in sorted(best):
            out += ("" if not out and k == 0 else " … " if k != last + 1 else " ") + " ".join(parts[k].split())
            last = k
        return out.strip() + (" …" if last < len(parts) - 1 else "")

    def said(self, i):
        """The words of each passage of a record."""
        if i not in self.spots:
            self.spots[i] = [set(terms(p)) for p in passages(self.shown(self.rows[i]))]
        return self.spots[i]

    def bridge(self, notes, others, skip=(), n=5):
        """Records about the same thing as something said in notes, though they share no link, name or code.

        A customer says "the alert came 14 minutes late". The ticket is called "Alerts slow under load" and names nobody.
        Returns [(strength, id, note id, words they share)], best first. The agent sees both sides and judges.
        """
        spots = [(i, words) for i in notes for words in self.said(i)]
        places, found = {}, []  # Which passages hold a word, one bit for each.
        for k, (_, words) in enumerate(spots):
            for t in words:
                places[t] = places.get(t, 0) | 1 << k
        said, least, alike = places.keys(), 0.8 * math.log(1 + len(self.rows)), {}
        for i in others:
            about = {t: self.idf(t) for t in self.heads[i] if t not in skip and t not in WEAK}
            if len(about) < 2 or len(about.keys() & said) < 2:
                continue
            # The title says what a record is about. Its text only settles ties.
            whole, more, best = sum(about.values()), None, (0, "", ())
            key = frozenset(about)
            if key not in alike:  # Many records share a title, such as a ticket that comes back every month.
                alike[key] = self._close(about, about.keys() & said, places, spots, 0.249 * whole, least)
            for k in alike[key]:
                more = more if more is not None else {t for t in self.docs[i] if t not in skip and t not in WEAK} - about.keys()
                note, words = spots[k]
                hit = about.keys() & words
                best = max(best, (sum(about[t] for t in hit) / whole + min(0.2, 0.01 * sum(self.idf(t) for t in more & words)), note, tuple(sorted(hit))))
            if best[0] >= 0.45 and sum(about[t] for t in best[2]) >= least:
                found.append((best[0] * math.sqrt(sum(about[t] for t in best[2])), i, best[1], best[2]))
        return sorted(found, key=lambda x: (-x[0], x[1]))[:n]

    @staticmethod
    def _close(about, shared, places, spots, enough, least):
        """The passages that could still win: they hold two words of the title and weigh enough, however the ties are settled."""
        if sum(about[t] for t in shared) < max(enough, least):
            return ()
        once = twice = 0
        for t in shared:
            twice |= once & places[t]
            once |= places[t]
        out, top = [], 0
        while twice:
            k = (twice & -twice).bit_length() - 1
            twice &= twice - 1
            weight = sum(about[t] for t in shared if places[t] >> k & 1)
            top = max(top, weight)
            if weight >= enough:
                out.append(k)
        return out if top >= least else ()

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
