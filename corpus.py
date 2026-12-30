"""Finds which texts hold a name without reading every text for every name. Standard library only.

Linking and access rules ask the same question a million times: is this customer named in that text?
This keeps the words of every text it has seen. A name can only be in a text that holds its rarest
word, so only those few are tried, with exactly the test the caller gives. The answer is the same as
trying them all. A new text is only looked at once, and every access level shares the work.
"""
from bisect import bisect_left
from functools import lru_cache
import re

WORD = re.compile(r"\w+")
MAIL = re.compile(r"[\w.+-]+@[\w.-]+")


def fold(text):
    """Folds at least every pair of letters that a pattern ignoring case treats as one."""
    return (text if text.isascii() else text.replace("İ", "i").replace("ı", "i")).casefold()


@lru_cache(maxsize=100_000)
def bounded(phrase):
    return re.compile(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", re.I)


def match(text, phrase):
    # The plain check first: it is far faster, and nearly every text fails it.
    phrase = phrase.strip()
    return bool(phrase and phrase.lower() in text.lower() and bounded(phrase).search(text))


class Corpus:
    def __init__(self):
        self.ids, self.texts, self.where, self.known, self.odd, self.kept = {}, [], {}, {}, [], {}

    def add(self, text):
        n = self.ids.get(text)
        if n is None:
            n = self.ids[text] = len(self.texts)
            self.texts.append(text)
            for word in set(WORD.findall(fold(text))):
                if word in self.where:
                    self.where[word].append(n)
                else:
                    self.where[word] = [n]
            if "\u0345" in text or "\u0307" in text:  # Marks that become or split a letter when case is ignored.
                self.odd.append(n)
        return n

    def maybe(self, phrase, since=0):
        """Every text from number since on that could hold the phrase, and few that do not."""
        words = WORD.findall(fold(phrase))
        if not words:
            return range(since, len(self.texts))
        rarest = min((self.where.get(w, ()) for w in words), key=len)
        out = rarest[bisect_left(rarest, since):]
        return sorted({*out, *self.odd[bisect_left(self.odd, since):]}) if self.odd else out

    def find(self, phrase):
        """Numbers of the texts that name this, as a word of its own."""
        phrase = phrase.strip()
        return self.look(phrase, (phrase,), lambda text: match(text, phrase))

    def look(self, key, phrases, test):
        """The same for any test that only passes when one of the phrases is in the text. key stands for the test."""
        done, hits = self.known.get(key, (0, []))
        if done < len(self.texts):
            fresh = self.maybe(phrases[0], done) if len(phrases) == 1 else sorted({n for p in phrases for n in self.maybe(p, done)})
            hits = hits + [n for n in fresh if test(self.texts[n])]
            self.known[key] = (len(self.texts), hits)
        return hits

    def keep(self, what, n, work):
        """The result of work(text), remembered."""
        if (what, n) not in self.kept:
            self.kept[what, n] = work(self.texts[n])
        return self.kept[what, n]
