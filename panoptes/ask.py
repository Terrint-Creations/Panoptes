"""Questions about a case, answered from its findings: "where do they live?", "where did they work in 2019?",
"what accounts do they have?". No AI and nothing new is looked up: the answer is the findings that fit the question,
most certain first, each with how sure it is and where it came from. A question it doesn't understand is answered
with the findings whose words it shares."""
from __future__ import annotations

import re
from dataclasses import dataclass

# question words -> (sections, words in a finding's label) that answer it
TOPICS: list[tuple[str, tuple[str, ...], tuple[str, ...]]] = [
    (r"\b(live|lives|living|based|from|location|located|city|town|country|address|home|where)\b",
     ("places",), ("location", "country", "city", "address", "place", "lives", "hometown", "region")),
    (r"\b(work|works|worked|working|job|employer|company|occupation|profession|career|do for a living)\b",
     ("work",), ("employer", "occupation", "company", "work", "job", "title", "organisation", "organization",
                 "position", "role")),
    (r"\b(school|study|studies|studied|university|college|education|degree|student|graduat\w*)\b",
     ("education",), ("school", "university", "college", "education", "degree", "affiliation", "student", "alma", "thesis")),
    (r"\b(licen[cs]\w*|certificat\w*|certified|qualifi\w*|badges?)\b", ("education",), ("licence", "license", "certificate", "qualification")),
    (r"\b(criminal|crimes?|arrest\w*|convict\w*|court|prison|jail|sentenced|charged|police|sanction\w*)\b", ("legal",),
     ("arrest", "prison", "jail", "court", "convicted", "charged", "sanction", "disqualified", "disciplined")),
    (r"\b(born|birth|birthday|age|old|year of birth)\b", (), ("born", "birth", "age", "birthday")),
    (r"\b(e-?mail|mail address)\b", (), ("email", "e-mail")),
    (r"\b(phone|number|mobile|cell|call)\b", (), ("phone", "mobile", "telephone")),
    (r"\b(accounts?|profiles?|handles?|usernames?|social|online|sites?)\b",
     ("social", "gaming", "dev", "accounts"), ()),
    (r"\b(hobb\w*|interests?|sports?|plays?|play|pursuits?|games?|chess|rating|competitions?|clubs?|teams?)\b",
     ("activity", "gaming"), ("hobby", "interest", "sport", "rating", "title", "team", "club", "chess", "cube",
                              "competition", "pursuit", "games")),
    (r"\b(friends?|family|relatives?|associates?|connections?|knows?|partner|wife|husband|spouse|married|marital|children|child|parents?|mother|father|colleagues?)\b",
     ("family", "associates"), ("associate", "relative", "family", "friend", "follow", "partner", "colleague", "co-author")),
    (r"\b(travel\w*|trips?|journeys?|visited|abroad|been to)\b", ("travel",), ("journey",)),
    (r"\b(breach\w*|leak\w*|passwords?|exposed|exposure|hacked)\b", ("exposure",), ("breach", "leak", "paste")),
    (r"\b(photos?|pictures?|faces?|images?|avatars?|looks? like)\b", ("media",), ("photo", "avatar", "image")),
    (r"\b(name|called|who|real name|full name)\b", ("identity",), ("name",)),
]
STOP = {"what", "where", "when", "who", "which", "does", "did", "do", "is", "are", "was", "were", "the", "a", "an",
        "they", "them", "their", "he", "she", "his", "her", "in", "of", "at", "for", "to", "and", "or", "have", "has",
        "any", "there", "this", "that", "person", "subject", "about", "know", "we", "you", "i", "me", "show", "tell"}


@dataclass
class Answer:
    question: str
    topics: list[str]
    items: list                 # profile.ProfileItem, best first
    year: str | None = None

    def text(self, limit: int = 8) -> str:
        if not self.items:
            return f"Nothing in this case answers \"{self.question}\"" + (f" for {self.year}" if self.year else "") + "."
        out = [f"{len(self.items)} finding(s) answer \"{self.question}\"" + (f" for {self.year}" if self.year else "")
               + ", most certain first:"]
        for it in self.items[:limit]:
            src = ", ".join(sorted(it.sources)[:2])
            out.append(f"  {it.value}  [{it.status} {it.confidence:.0%}] {it.label} - {src}"
                       + (f" - {it.url}" if it.url and it.url != it.value else ""))
        if len(self.items) > limit:
            out.append(f"  …and {len(self.items) - limit} more")
        return "\n".join(out)


def ask(profile, question: str) -> Answer:
    q = question.lower().strip()
    year = (re.search(r"\b(19|20)\d\d\b", q) or [None])[0]
    # words like 'where', 'who' and 'from' only decide the topic when nothing more specific was asked:
    # 'where did they work?' is about work, 'who are their friends?' about associates
    weak = {"where", "who", "from", "name", "called", "old", "home", "online", "sites", "site", "call", "number"}
    found = [(secs, labels, pat, {m.group(0) for m in re.finditer(pat, q)}) for pat, secs, labels in TOPICS]
    found = [f for f in found if f[3]]
    if any(f[3] - weak for f in found):
        found = [f for f in found if f[3] - weak]
    wanted = [(secs, labels, pat) for secs, labels, pat, _ in found]
    items = [it for s in profile.sections for it in s.items if it.status != "rejected"]
    hits = []
    for it in items:
        label = it.label.lower()
        if any(it.section in secs or any(re.search(rf"\b{w}", label) for w in labels) for secs, labels, _ in wanted):
            hits.append(it)
    if not wanted:            # not a question it knows: findings that share its words
        words = [w for w in re.findall(r"[\w'-]{3,}", q) if w not in STOP]
        hits = [it for it in items if any(w in f"{it.label} {it.value}".lower() for w in words)]
    if year:
        dated = [it for it in hits if year in f"{it.date or ''} {it.value} {it.note}"
                 or any(year in str(f.data) for f in it.findings[:5])]
        hits = dated
    order = {"given": 0, "confirmed": 1, "likely": 2, "possible": 3, "unverified": 4}
    hits.sort(key=lambda it: (order.get(it.status, 5), -it.confidence))
    seen, out = set(), []
    for it in hits:
        k = (it.label.lower(), it.value.lower())
        if k not in seen:
            seen.add(k)
            out.append(it)
    return Answer(question, [pat for _, _, pat in wanted], out, year)
