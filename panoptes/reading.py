"""What a page says about a named person, in its own sentences: jobs now and before, offices held, memberships, schools, journeys, and who
their family is.

Only plain statements count ('Jane Doe, head of sales at Testco'). A sentence that denies, guesses, quotes a rumour or tells a story is
left alone, and so is everything that could as well be about the person named beside them. Statements about family come out of here as
claims; `family.py` decides which of them are certain enough to show."""
from __future__ import annotations

import re
from dataclasses import dataclass

UP = "".join(c for c in map(chr, range(0x41, 0x530)) if c.isupper())
WORD = r"[\w&'’.-]"
# a company, school or club: capitalised words, with the small ones names have between them
ORG = (rf"(?:the\s+)?(?:[{UP}]{WORD}*|\d{{1,3}}[{UP}]{WORD}*)(?:\s+(?:(?:of|for|and|the|de|du|des|di|da|do|for|og|í|á|við|und|für|der|van|of the|för|och|&)\s+)?"
       rf"[{UP}]{WORD}*){{0,6}}")
PERSON = rf"(?:[{UP}][\w'’-]+|[{UP}]\.)(?:\s+(?:[{UP}][\w'’-]+|[{UP}]\.|de|da|di|van|von|der|den|la|le|bin|al|af|av)){{1,4}}"

JOB = (r"(?:\w*(?:manager|engineer|developer|teacher|professor|lecturer|researcher|scientist|analyst|consultant|accountant|lawyer|attorney|solicitor|"
       r"barrister|nurse|doctor|physician|surgeon|dentist|pharmacist|architect|designer|editor|journalist|reporter|writer|photographer|producer|"
       r"programmer|technician|electrician|carpenter|plumber|mechanic|driver|pilot|chef|cook|baker|clerk|assistant|administrator|coordinator|officer|"
       r"supervisor|specialist|adviser|advisor|agent|broker|salesman|saleswoman|salesperson|representative|receptionist|librarian|postdoc|intern|trainee|"
       r"apprentice|curator|coach|trainer|instructor|economist|chemist|biologist|physicist|geologist|mathematician|statistician|veterinarian|farmer|"
       r"fisherman|captain|firefighter|police officer|detective|"
       r"stjóri|fræðingur|kennari|prófessor|lektor|dósent|læknir|lögmaður|forritari|hönnuður|arkitekt|blaðamaður|fréttamaður|ritstjóri|þjálfari|"
       r"smiður|virki|hjúkrunarfræðingur|ráðgjafi|fulltrúi|sérfræðingur|starfsmaður|"
       r"leiter|leiterin|lehrer|lehrerin|ingenieur|ingenieurin|entwickler|entwicklerin|direktør|direktör|lærer|lärare|ingeniør|ingenjör|rådgiver|"
       r"directeur|directrice|ingénieur|ingénieure|professeur|professeure|profesor|profesora|ingeniero|ingeniera|director|directora|gerente)"
       r"|ceo|cto|cfo|coo|president|vice[- ]president|head|chief|partner|co-?founder|founder|owner|principal|chair(?:man|woman|person)?)")
OFFICE = (r"(?:prime minister|deputy prime minister|minister(?: of| for)?(?: [\w ]{3,40}?)?|mayor|deputy mayor|governor|senator|congress(?:man|woman)|"
          r"member of parliament|mp|mep|councill?or|ambassador|consul|judge|sheriff|alderman|borgarstjóri|bæjarstjóri|sveitarstjóri|ráðherra|"
          r"\w+ráðherra|alþingismaður|þingmaður|borgarfulltrúi|bæjarfulltrúi|sendiherra|forseti|bürgermeister|bürgermeisterin|borgmester|borgmästare|"
          r"ordfører|maire|alcalde|alcaldesa)")
MEMBER = (r"(?:board member|member of the board|member|founding member|honorary member|fellow|trustee|treasurer|secretary|vice[- ]chair\w*|chair(?:man|woman|person)?|"
          r"volunteer|captain|stjórnarmaður|stjórnarformaður|formaður|varaformaður|gjaldkeri|ritari|félagi|meðlimur|mitglied|vorsitzender|vorsitzende|medlem|"
          r"ordförande|membre|miembro)")
AT = r"(?:at|of|for|with|in|hjá|í|á|við|bei|beim|von|der|des|ved|på|hos|för|for|av|de|du|chez|en|del)"
PAST = r"(?:former|formerly|previously|ex-|retired|late|fyrrverandi|fyrrum|fv\.?|ehemaliger?|früherer?|tidligere|tidigare|före detta|ancien(?:ne)?|ex)"

# sentences that don't state a fact about the world
NOT_SAID = re.compile(r"\b(not|never|denie[sd]|denying|rumou?r\w*|alleged\w*|reportedly|supposedly|claim(?:s|ed)?|if|would|might|maybe|perhaps|hoax|fake|"
                      r"ekki|aldrei|meint\w*|sagður|nicht|angeblich|ikke|inte|pas|jamais|no es)\b", re.I)
STORY = re.compile(r"\b(plays?|played|playing|starring|stars as|portray\w*|character|fictional|novel|episode|film|movie|drama|sitcom|soap opera|season \d|"
                   r"series|role of|leikur|hlutverk\w*|skáldsag\w*|persóna\w*|cast)\b", re.I)


# a partner in a firm, a game or a band
BUSINESS = re.compile(r"\b(business|law|firm|found\w*|co-?found\w*|compan\w+|studio|start-?up|doubles|dance|dancing|tennis|team|won|wins|played?|match|tournament|"
                      r"design\w*|architect\w*|agency|opened|invest\w*|crime|training|writing|research)\b", re.I)
CLERGY = re.compile(r"\b(reverend|rev|pastor|father|vicar|priest|judge|minister|officiant|celebrant|registrar|imam|rabbi|séra|prestur)\.?\s*$", re.I)
ORG_WORD = re.compile(r"\b(group|ltd|limited|inc|llc|plc|corp\w*|compan\w+|co|gmbh|ag|ab|as|asa|aps|oyj?|bv|ehf|hf|bank\w*|universit\w+|college|school|hospital|institute|"
                      r"foundation|association|society|club|council|ministry|department|agency|authority|partners|labs?|studios?|holdings?|systems|technolog\w+|services|"
                      r"solutions|media|news|times|museum|theatre|theater|orchestra|party|union|federation|committee|commission|board|airlines?|airways|\w*háskól\w+|"
                      r"\w*skól\w+|\w*banki\w*|félag\w*|\w*félag\w*|stofnun|\w*stofa)\b", re.I)


@dataclass(frozen=True)
class Said:
    kind: str                # job, office, member, trip, family, marital
    value: str               # the organisation, the place, the relative or the status
    role: str = ""           # the job title, or how the relative is related ('spouse', 'parent', 'child', 'sibling')
    past: bool = False
    quote: str = ""
    minor: bool = False      # a child said to be under eighteen
    how: str = ""            # for a trip: 'visited', 'lived', 'studied' or 'competed'


def _sentences(text: str) -> list[str]:
    """Sentences, with lines kept apart: a heading and the line under it are two statements."""
    out = []
    for line in re.split(r"\n+|\s[•|·]\s", text):
        line = " ".join(line.split())
        # not after an initial or a title: 'J. Doe', 'Dr. Doe', 'St. Mary'
        out += re.split(rf"(?<=[.!?])(?<!\b[{UP}]\.)(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bMrs\.)(?<!\bSt\.)(?<!\bfv\.)(?<!\bJr\.)\s+(?=[{UP}\"“„])", line)
    return [s for s in out if s]


def _org(said: str) -> str | None:
    said = re.sub(r"[\s,.;:'’-]+$", "", re.sub(r"\s+", " ", said))
    said = re.split(r"\s+(?:who|which|where|when|said|says|told|and\s+(?:his|her|their)|sem|segir)\b", said)[0].strip()
    said = re.sub(r"^the\s+", "", said)
    return said if len(said) > 1 and not re.fullmatch(r"(The|He|She|They|It|A|An|I|We|January|February|March|April|May|June|July|August|September|October|"
                                                      r"November|December|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)", said) else None


def _person(said: str) -> str | None:
    from panoptes.knowledge import looks_like_name
    said = re.sub(r"['’]s$", "", re.sub(r"[\s,.;:]+$", "", said))
    return said if looks_like_name(said) and len(said.split()) <= 5 else None


def _a_place(said: str) -> bool:
    from panoptes.knowledge import country_of
    return bool(country_of(said))


def _role(said: str) -> str:
    said = re.sub(r"^(?:(?:newly\s+)?(?:appointed|named|elected|hired|made|new|acting|interim)\s+)+(?:as\s+)?", "", " ".join(said.split()), flags=re.I)
    return re.sub(r"^(?:an?|the|its|their|our)\s+", "", " ".join(said.split()), flags=re.I).strip(" ,")


def read(text: str, forms: list[str]) -> list[Said]:
    """Everything the text states about the person written in any of `forms`."""
    forms = sorted({" ".join(f.split()) for f in forms if f and len(f.split()) > 1}, key=len, reverse=True)
    if not forms:
        return []
    n = r"(?<!\w)(?:" + "|".join(re.escape(f) for f in forms) + r")(?!\w)"
    out: list[Said] = []
    for s in _sentences(text):
        if len(s) > 1200 or not re.search(n, s) or STORY.search(s):
            continue
        out += _work(s, n) + _trips(s, n) + _family(s, n)
    return list(dict.fromkeys(out))


def school_over(text: str, forms: list[str]) -> str | None:
    """The school a list puts somebody under: 'Sample School / Jane Doe / Other School / Anna Roe'. Which way round the list goes is read from
    its ends: one that opens with a school and closes with a pupil has the school above. A list that can be read both ways says nothing."""
    from panoptes.knowledge import looks_like_name
    from panoptes.sources.websearch import SCHOOL_WORD, school_name
    lines = [x for line in text.split("\n") for x in re.split(r"(?<=[^\W\d_]{3})\.\s+(?=[^\W\d_])", " ".join(line.split())) if x.strip(" .")]
    lines = [x.strip(" .") for x in lines]
    n = re.compile(r"(?<!\w)(?:" + "|".join(re.escape(f) for f in sorted(set(forms), key=len, reverse=True) if f) + r")(?!\w)")

    def kind(line: str) -> str:
        if len(line) <= 70 and re.search(rf"(?<!\w){SCHOOL_WORD}(?!\w)", line.rstrip(" :"), re.I) and not re.search(r"[,;!?]", line) and len(line.split()) <= 7:
            return "school"
        who = [x for x in re.split(r"\s*(?:[,;&]|\bog\b|\band\b|\bund\b)\s*", line) if x]
        if who and len(who) <= 12 and all(len(x.split()) <= 6 and looks_like_name(x) and x.split()[-1][:1].isupper() for x in who) and line[-1:] != ":":
            return "people"
        # a class, a team or an unusual name between the others: says nothing, and doesn't end the list
        return "other" if len(line) <= 60 and not line.endswith((":", "?", "!")) else ""
    for at, line in enumerate(lines):
        if not n.search(line) or kind(line) != "people":
            continue
        def end(step: int) -> int:
            i, last, gap = at, at, 0
            while 0 <= i + step < len(lines) and (k := kind(lines[i + step])) and gap < 3:
                i += step
                last, gap = (i, 0) if k != "other" else (last, gap + 1)
            return last
        a, b = end(-1), end(1)
        run = [kind(x) for x in lines[a:b + 1]]
        if run.count("school") < 3 or run[0] == run[-1]:
            continue
        step = -1 if run[0] == "school" else 1
        i = at
        while a <= i <= b and kind(lines[i]) != "school":
            i += step
        if a <= i <= b:
            return school_name(lines[i].rstrip(" :"))
    return None


def _clean(s: str, m: re.Match, width: int = 60) -> bool:
    """Nothing in the statement, or just before it, takes it back."""
    return not NOT_SAID.search(s[max(0, m.start() - width):m.end() + 12])


def _work(s: str, n: str) -> list[Said]:
    out, q = [], s[:300]
    # between the name and the job stands a comma, an age or a verb: 'Jane Doe thanked the head of sales' is about somebody else
    link = r"(?=\s*(?:,|\(|(?:is|was|works|worked|serves|served|has been|became|er|var|starfar|starfaði|ist|war|est|är)\b))(?:\s*\(\d{1,3}\))?\s*,?\s*(?:who\s+|sem\s+)?(?:(?P<verb>is|was|works|worked|serves|served|has been|became|er|var|starfar|starfaði|ist|war|est|är|var)\s+)?(?:as\s+|sem\s+|als\s+|som\s+)?"
    past = rf"(?P<past>{PAST}\s*)?"
    for kind, word in (("office", OFFICE), ("member", MEMBER), ("job", rf"(?:[\w/&-]+\s+){{0,5}}?{JOB}")):
        # 'Jane Doe, (former) head of sales at Testco'
        for m in re.finditer(rf"{n}{link}(?:an?\s+|the\s+)?{past}(?P<role>(?i:{word})(?:\s+(?:of|for)\s+[a-z][\w ]{{2,30}}?)?)\s+{AT}\s+(?P<org>{ORG})", s):
            org = _org(m["org"])
            # 'Professor of Physics at the University of Testland': the subject taught is not the employer
            further = re.match(rf"\s+(?:at|in|hjá|við|an der|am)\s+(?P<org>{ORG})", s[m.end("org"):]) if org else None
            role = m["role"]
            if further and _org(further["org"]):
                role, org = f"{role} of {org}", _org(further["org"])
            if org and _clean(s, m) and not re.search(n, m["org"]):
                gone = bool(m["past"]) or (m["verb"] or "") in ("was", "worked", "served", "var", "starfaði", "war")
                out.append(Said(kind, org, _role(role), gone, q))
                # 'treasurer of the Chess Club and head of IT at Testco'
                more = re.match(rf"\s*(?:,|,?\s+and|\s+og|\s+und)\s+(?:an?\s+|the\s+)?(?P<role>(?i:(?:[\w/&-]+\s+){{0,4}}?{JOB}|{MEMBER})(?:\s+(?:of|for)\s+[A-Za-z]\w*)?)"
                                rf"\s+(?:at|of|hjá|bei)\s+(?P<org>{ORG})", s[m.end():])
                if more and _org(more["org"]):
                    out.append(Said("member" if re.fullmatch(MEMBER, more["role"], re.I) else "job", _org(more["org"]), _role(more["role"]), gone, q))
        # 'Testco CEO Jane Doe', 'mayor Jane Doe'
        for m in re.finditer(rf"(?:(?P<org>{ORG})(?:['’]s)?\s+)?{past}(?P<role>(?i:(?:ceo|cto|cfo|president|director|spokes(?:man|woman|person)|chair(?:man|woman)?|mayor|senator|"
                             rf"governor|minister|professor|coach|captain|forstjóri|framkvæmdastjóri|borgarstjóri)))\s+{n}", s) if kind == "office" else ():
            role, org = m["role"], _org(m["org"] or "") if m["org"] else None
            what = "office" if re.fullmatch(OFFICE, role, re.I) else "job"
            before = re.match(rf"(?:{PAST})\s+(?=\S)", org or "", re.I)
            org = org[before.end():] if before else org
            if (org or what == "office") and _clean(s, m):
                out.append(Said(what, org or role, role if org else "", bool(m["past"] or before), q))
    # 'Jane Doe works at Testco', 'joined Testco in 2019', 'worked for Testco'
    for m in re.finditer(rf"{n}\s*,?\s*(?:who\s+)?(?:(?:has|had)\s+)?(?:previously\s+|formerly\s+|once\s+|now\s+|currently\s+|also\s+)?(?P<verb>works|worked|is employed|was employed|has worked|joined|left|founded|co-founded|runs|owns|vinnur|vann|stofnaði|"
                         rf"arbeitet|arbeitete)\s+(?:(?:at|for|with|by|hjá|bei|für)\s+)?(?P<org>{ORG})", s):
        org, verb = _org(m["org"]), m["verb"]
        # 'joined Anna Roe on stage', 'left Testville', 'runs Boston Marathon': these verbs say more than employment
        loose = verb in ("joined", "left", "runs", "owns") and not ORG_WORD.search(org or "")
        if org and loose and (verb in ("runs", "left") or len(org.split()) > 1 or _a_place(org)):
            continue
        if org and _clean(s, m):
            out.append(Said("job", org, {"founded": "founder", "co-founded": "co-founder", "stofnaði": "founder", "runs": "runs it", "owns": "owner"}.get(verb, ""),
                            verb in ("worked", "was employed", "left", "vann", "arbeitete"), q))
    for m in re.finditer(rf"(?P<org>{ORG})\s+(?:has\s+|have\s+)?(?:appointed|appoints|hired|hires|named|names|promoted|promotes)\s+{n}\s+(?:as\s+|to\s+)?(?:its\s+|the\s+|an?\s+)?"
                         rf"(?:new\s+)?(?P<role>(?i:(?:[\w/&-]+\s+){{0,5}}?{JOB}))(?=\s*(?:[,.;)]|$|(?:in|on|from|of|at|for|after|and|last|this)\b))", s):
        if (org := _org(m["org"])) and _clean(s, m) and not _a_place(org):
            out.append(Said("job", org, _role(m["role"]), False, q))
    keep = []
    for x in out:                               # 'minister of X in Y' read as an office and as a job is the office
        if not any(y is not x and y.value == x.value and y.kind == "office" and x.kind != "office" for y in out):
            keep.append(x)
    return keep


def _trips(s: str, n: str) -> list[Said]:
    out = []
    for m in re.finditer(rf"{n}\s*,?\s*(?:who\s+)?(?:has\s+)?(?:recently\s+|just\s+)?(?:travell?ed|flew|went|moved|emigrated|returned|fór|flaug|flutti|ferðaðist|reiste)\s+"
                         rf"(?:(?:back|home|together|alone)\s+)?(?:to|through|around|til|nach|um)\s+(?P<place>{ORG})", s):
        place = _org(m["place"])
        if place and _a_place(place) and _clean(s, m):
            when = re.search(r"\b(?:19|20)\d\d\b", s)
            out.append(Said("trip", place, when[0] if when else "", False, s[:300]))
    # 'Jane Testman visited Japan', 'spent a semester in Spain', 'grew up in Canada', 'competed in Lund, Sweden'
    for how, verbs in STAYS.items():
        for m in re.finditer(rf"{n}\s*,?\s*(?:who\s+)?(?:has\s+|had\s+|also\s+|then\s+|later\s+)*(?:{verbs})\s+(?P<place>{ORG})(?:,\s+(?P<land>{ORG}))?", s):
            if not _clean(s, m):
                continue
            when = re.search(r"\b(?:19|20)\d\d\b", s)
            for place in _places(m["place"], m["land"]):
                if not any(x.value == place for x in out):
                    out.append(Said("trip", place, when[0] if when else "", how == "lived" and bool(re.search(r"\b(?:grew up|lived|used to)", m[0])),
                                    s[:300], how=how))
    return out


def _places(first: str, rest: str | None) -> list[str]:
    """'Lund, Sweden' is one place; 'Japan, Korea and China' are three."""
    from panoptes.knowledge import COUNTRIES
    items = [p for x in re.split(r",\s*|\s+(?:and|og|und|och|&)\s+", ", ".join(x for x in (first, rest) if x)) if (p := _org(x))]
    if not items or not _a_place(items[0]):
        return []
    if len(items) == 2 and items[1].lower() in COUNTRIES and items[0].lower() not in COUNTRIES:
        return [f"{items[0]}, {items[1]}"]
    if items[0].lower() in COUNTRIES:
        return [x for x in items if _a_place(x)]
    return items[:1]


SPAN = r"(?:a|an|the|one|two|three|four|five|six|several|many|\d+)\s+(?:\w+\s+)?(?:days?|weeks?|months?|years?|semesters?|terms?|summers?|winters?|holidays?)"
STAYS = {
    "visited": rf"visited|toured|(?:holidayed|vacationed|backpacked)\s+(?:in|through|around)|spent\s+{SPAN}\s+(?:in|travell?ing)|was\s+on\s+(?:holiday|vacation)\s+in|"
               r"heimsótti|var\s+í\s+fríi\s+á|besuchte|besökte|besøkte|visitó|a\s+visité",
    "lived": r"(?:has\s+)?lived\s+(?:abroad\s+)?in|grew\s+up\s+in|resided\s+in|used\s+to\s+live\s+in|was\s+(?:born\s+and\s+)?raised\s+in|relocated\s+to|"
             r"bjó\s+(?:í|á)|ólst\s+upp\s+(?:í|á)|wohnte\s+in|bodde\s+i",
    "studied": r"studied\s+(?:abroad\s+)?in|was\s+an?\s+exchange\s+student\s+in|did\s+an?\s+exchange\s+(?:year|semester)\s+in|"
               r"spent\s+(?:a|an|one|the)\s+(?:exchange\s+)?(?:year|semester|term)\s+(?:studying\s+)?in|var\s+skiptinemi\s+(?:í|á)|nam\s+(?:í|á)|studierte\s+in",
    "competed": r"competed\s+in|raced\s+in|took\s+part\s+in\s+(?:a|the)\s+\w+(?:\s+\w+)?\s+in|keppti\s+(?:í|á)",
}


SPOUSE = r"wife|husband|spouse|eiginkona|eiginmaður|maki|ehefrau|ehemann|hustru|ektemann|épouse|époux|esposa|esposo"
PARTNER = r"partner|girlfriend|boyfriend|fiancée?|sambýliskona|sambýlismaður|unnusta|unnusti|kærasta|kærasti|samboer|sambo|lebensgefährtin|lebensgefährte"
AND = r"\s*(?:,|and|og|und|&)\s*"


def _family(s: str, n: str) -> list[Said]:
    """Statements that say outright how two named people are related. 'his wife' counts only when the subject is named right before it."""
    out, q, p = [], s[:300], rf"(?P<who>{PERSON})"

    def add(m, relation, who, past=False, minor=False):
        if _clean(s, m, 80):
            name = _person(who)
            if relation == "partner" and BUSINESS.search(s) or name and _a_place(" ".join(name.split()[:2])):
                return
            if name and not re.search(n, name):
                out.append(Said("family", name, relation, past, q, minor))
    gone = r"(?P<ex>ex-|former |late |fyrrverandi )?"
    # spouse and partner
    for m in re.finditer(rf"{n}\s*,?\s*(?:who\s+)?(?:is|was|er|var|has been|ist)\s+(?:married to|kvæntur|giftur|gift|verheiratet mit)\s+{p}", s):
        add(m, "spouse", m["who"], bool(re.search(r"\b(was|var)\b", m[0][:m.start("who") - m.start()])))
    for m in re.finditer(rf"{n}\s+(?:married|kvæntist|giftist|heiratete)\s+{p}(?!\s+(?:to|and|og|with)\s+[{UP}])", s):
        if CLERGY.search(s[:m.start()]) or re.match(rf"[\w'’ -]*\s+(?:to|and)\s+[{UP}]", s[m.end():m.end() + 40]):
            continue                                  # who held the wedding, not who was wed
        add(m, "spouse", m["who"])
    for word, relation in ((SPOUSE, "spouse"), (PARTNER, "partner")):
        # 'and partner Bob Roe' may be a law firm: with 'her partner' it is at least hers
        for m in re.finditer(rf"{n}\s*,?\s*(?:and|og|und|with|ásamt|mit)\s+(?:his|her|their|seine|ihr)\s+{gone}(?i:{word})\s*,?\s*{p}", s):
            add(m, relation, m["who"], bool(m["ex"]))
        for m in re.finditer(rf"{n}['’]s?\s+{gone}(?i:{word})\s*,?\s*{p}", s):
            add(m, relation, m["who"], bool(m["ex"]))
        for m in re.finditer(rf"{p}\s*,?\s*(?:is\s+|was\s+)?(?:the\s+)?{gone}(?i:{word})\s+of\s+{n}", s):
            add(m, relation, m["who"], bool(m["ex"]))
        for m in re.finditer(rf"{n}\s*,?\s*(?:is\s+|was\s+)?(?:the\s+)?{gone}(?i:{word})\s+of\s+{p}", s):
            add(m, relation, m["who"], bool(m["ex"]))
    # parents: 'Jane Doe, daughter of John Doe and Mary Doe'
    for m in re.finditer(rf"{n}\s*,?\s*(?:is\s+|was\s+)?(?:the\s+)?(?:eldest\s+|youngest\s+|only\s+)?(?:son|daughter|child)\s+of\s+{p}(?:{AND}(?P<two>{PERSON}))?", s):
        add(m, "parent", m["who"])
        if m["two"]:
            add(m, "parent", m["two"])
    for m in re.finditer(rf"{n}['’]s?\s+(?:father|mother|parents)\s*,?\s*(?:are\s+|is\s+)?{p}(?:{AND}(?P<two>{PERSON}))?", s):
        add(m, "parent", m["who"])
        if m["two"] and "parents" in m[0]:
            add(m, "parent", m["two"])
    for m in re.finditer(rf"{p}\s*,?\s*(?:is\s+|was\s+)?(?:the\s+)?(?:father|mother)\s+of\s+{n}", s):
        add(m, "parent", m["who"])
    for m in re.finditer(rf"(?:Foreldrar)\s+{n}\s+(?:eru|voru)\s+{p}{AND}(?P<two>{PERSON})", s):
        add(m, "parent", m["who"])
        add(m, "parent", m["two"])
    # children: 'John Doe, son of Jane Doe'
    age = r"(?:\s*,?\s*\(?(?P<age>\d{1,2})\)?)?"
    for m in re.finditer(rf"{p}{age}\s*,?\s*(?:is\s+|was\s+)?(?:the\s+)?(?:eldest\s+|youngest\s+|only\s+)?(?:son|daughter|child)\s+of\s+{n}", s):
        add(m, "child", m["who"], minor=bool(m["age"]) and int(m["age"]) < 18)
    for m in re.finditer(rf"{n}['’]s?\s+(?P<young>(?:\w+[- ]year[- ]old|baby|infant|newborn|young|little)\s+)?(?:son|daughter)\s*,?\s*{p}{age}", s):
        add(m, "child", m["who"], minor=bool(m["young"]) or bool(m["age"]) and int(m["age"]) < 18)
    for m in re.finditer(rf"{n}['’]s?\s+(?:brother|sister)\s*,?\s*{p}", s):
        add(m, "sibling", m["who"])
    for m in re.finditer(rf"{p}\s*,?\s*(?:is\s+)?(?:the\s+)?(?:brother|sister)\s+of\s+{n}", s):
        add(m, "sibling", m["who"])
    # the status alone
    for m in re.finditer(rf"{n}\s*,?\s*(?:who\s+)?(?:is|er|ist)\s+(?P<status>married|divorced|widowed|single|engaged|giftur|gift|kvæntur|fráskilinn|fráskilin|einhleypur|einhleyp|"
                         rf"verheiratet|geschieden|ledig)(?=\s*(?:[,.;)]|$|(?:and|og|und)\s+(?:has|lives|a |á )|with\s+(?:\w+\s+)?(?:children|kids)|since\b))", s):
        if _clean(s, m, 80):
            word = {"giftur": "married", "gift": "married", "kvæntur": "married", "fráskilinn": "divorced", "fráskilin": "divorced", "einhleypur": "single",
                    "einhleyp": "single", "verheiratet": "married", "geschieden": "divorced", "ledig": "single"}.get(m["status"], m["status"])
            out.append(Said("marital", word, "", False, q))
    return out


def own_words(bio: str) -> list[Said]:
    """What somebody says of their own family in a profile they wrote: 'Married to Jane Doe. Dad of two.'"""
    out, q = [], " ".join(bio.split())[:300]
    if NOT_SAID.search(q):
        return []
    for m in re.finditer(rf"\b(?i:(?P<rel>married to|husband (?:of|to)|wife (?:of|to)|engaged to|partner (?:of|to)))\s+(?:my \w+ )?(?P<who>{PERSON}|@[\w.]{{3,30}})", q):
        who = m["who"] if m["who"].startswith("@") else _person(m["who"])
        if who:
            out.append(Said("family", who, "partner" if m["rel"].lower().startswith(("engaged", "partner")) else "spouse", False, q))
    if re.search(r"\b(?:happily |proudly )?married\b|\b(?:husband|wife)\b", q, re.I) and not re.search(r"\b(not|un|never|ex-?|was)\s*(?:married|husband|wife)", q, re.I):
        out.append(Said("marital", "married", "", False, q))
    if m := re.search(r"\b(?:father|mother|dad|mom|mum|parent)\s+(?:of|to)\s+(?P<n>\d|one|two|three|four|five|six|seven)\b", q, re.I):
        out.append(Said("children", m["n"].lower(), "", False, q))
    return out


__all__ = ["Said", "own_words", "read", "school_over"]
