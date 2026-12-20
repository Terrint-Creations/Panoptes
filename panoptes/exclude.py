"""Terms typed with a minus before them, as in a search engine: -"jt_handle" or -"Jane Ann Testman".

Once you have checked what a search found, you can run it again and leave out what turned out to be somebody
else: their username, their name, a website. Nothing that names a left-out term is searched, followed or shown,
and the search engines are asked to leave it out too."""
from __future__ import annotations

import re
import unicodedata
from contextvars import ContextVar

# -"term", -“term”, -„term“, -«term», and -term for a single word that is plainly a handle, an address or a link
MINUS = re.compile(r'(?:(?<=[\s;,])|^)-\s?(?:"([^"]+)"|“([^”“"]+)[”“"]|„([^“”"]+)[“”"]|«\s*([^»]+?)\s*»'
                   r'|(@[\w.\-]+|[\w.+\-]+@[\w\-]+\.[\w.\-]+|https?://\S+))')

# the terms of the running search, each as plain lowercase text. A context variable, so two searches at once don't mix
LEFT_OUT: ContextVar[tuple[str, ...]] = ContextVar("left_out_terms", default=())


def split(text: str) -> tuple[str, list[str]]:
    """The input without its minus terms, and the terms. 'Jane Testman -"jt_handle"' -> ('Jane Testman', ['jt_handle'])."""
    terms = []
    for m in MINUS.finditer(text or ""):
        term = " ".join(next(g for g in m.groups() if g).split()).lstrip("@")
        if term and term not in terms:
            terms.append(term)
    rest = MINUS.sub(" ", text or "")
    rest = re.sub(r"\s*;\s*(?=;|$)", "", rest)                    # a ';' left with nothing after it
    return " ".join(rest.split()).strip(" ;"), terms


def plain(text: str) -> str:
    """Lowercase, accents off, so 'Jón' and 'jon' are the same."""
    for a, b in (("þ", "th"), ("ð", "d"), ("æ", "ae"), ("ø", "o"), ("ß", "ss")):
        text = text.lower().replace(a, b)
    return " ".join("".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).split())


def leave_out(terms) -> None:
    """From here on, these terms are left out."""
    LEFT_OUT.set(tuple(dict.fromkeys(t for t in (plain(x).removeprefix("https://").removeprefix("http://").rstrip("/")
                                                  for x in terms or ()) if len(t) >= 2)))


def _pattern(term: str) -> re.Pattern:
    words = [re.escape(w) for w in term.split()]
    return re.compile(r"(?<![\w])" + r"[\s\-_.]+".join(words) + r"(?![\w])")


def named(text: str) -> str | None:
    """The left-out term this text names, if any. A whole word or handle only: -"ann" doesn't leave out 'Anna'."""
    terms = LEFT_OUT.get()
    if not terms or not text:
        return None
    t = plain(str(text))
    return next((x for x in terms if x.split()[0] in t and _pattern(x).search(t)), None)


def entity_left_out(entity) -> bool:
    return bool(named(entity.value))


TEXTS = ("page_title", "snippet", "username", "display_name", "name", "full_name", "matched_name", "person", "quote",
         "bio", "profile_url", "link", "organisation", "owner", "holder")


def finding_left_out(finding) -> str | None:
    """The term that leaves this finding out: it is about a left-out account, name or page, or the page names one.
    What was worked out about the search as a whole stays."""
    if not LEFT_OUT.get() or finding.category in ("insight", "summary"):
        return None
    d = finding.data or {}
    for text in (finding.target.value, finding.value, finding.url, finding.title, *(d.get(k) for k in TEXTS)):
        if isinstance(text, str) and (hit := named(text)):
            return hit
    return None


def with_minus(query: str) -> str:
    """A search engine query that leaves the terms out. At most a few, so the query stays short enough to be read."""
    terms = [t for t in LEFT_OUT.get() if plain(t) not in plain(query)][:4]
    return query + "".join(f' -"{t}"' for t in terms) if terms else query


def result_left_out(result: dict) -> bool:
    return any(named(result.get(k) or "") for k in ("title", "snippet", "url"))
