"""How a person's name is written where they live.

Icelandic declines names: 'Helgi Páll Árnason' is written about as 'Helga Páli Árnasyni', and an article that names
somebody only that way is never found under the first form. Long names are also shortened: the middle name is dropped or
becomes an initial."""
from __future__ import annotations

import re
from contextvars import ContextVar

# first names whose vowel or ending changes: nominative -> (accusative, dative, genitive)
IRREGULAR = {
    "páll": ("Pál", "Páli", "Páls"), "njáll": ("Njál", "Njáli", "Njáls"),
    "björn": ("Björn", "Birni", "Björns"), "örn": ("Örn", "Erni", "Arnar"), "egill": ("Egil", "Agli", "Egils"),
    "ketill": ("Ketil", "Katli", "Ketils"), "jón": ("Jón", "Jóni", "Jóns"), "magnús": ("Magnús", "Magnúsi", "Magnúsar"),
    "sigurður": ("Sigurð", "Sigurði", "Sigurðar"), "þórður": ("Þórð", "Þórði", "Þórðar"),
    "hörður": ("Hörð", "Herði", "Harðar"), "höskuldur": ("Höskuld", "Höskuldi", "Höskuldar"),
    "davíð": ("Davíð", "Davíð", "Davíðs"), "daníel": ("Daníel", "Daníel", "Daníels"),
    "þór": ("Þór", "Þór", "Þórs"), "ingi": ("Inga", "Inga", "Inga"), "freyr": ("Frey", "Frey", "Freys"),
    "týr": ("Tý", "Tý", "Týs"), "orri": ("Orra", "Orra", "Orra"), "már": ("Má", "Má", "Más"),
    "kristinn": ("Kristin", "Kristni", "Kristins"), "þorsteinn": ("Þorstein", "Þorsteini", "Þorsteins"),
    "steinn": ("Stein", "Steini", "Steins"), "sveinn": ("Svein", "Sveini", "Sveins"),
    "hannes": ("Hannes", "Hannesi", "Hannesar"), "jóhannes": ("Jóhannes", "Jóhannesi", "Jóhannesar"),
    "guðrún": ("Guðrúnu", "Guðrúnu", "Guðrúnar"), "sigrún": ("Sigrúnu", "Sigrúnu", "Sigrúnar"),
    "kristín": ("Kristínu", "Kristínu", "Kristínar"), "katrín": ("Katrínu", "Katrínu", "Katrínar"),
    "ingibjörg": ("Ingibjörgu", "Ingibjörgu", "Ingibjargar"), "björg": ("Björgu", "Björgu", "Bjargar"),
    "margrét": ("Margréti", "Margréti", "Margrétar"), "elísabet": ("Elísabetu", "Elísabetu", "Elísabetar"),
    "steinunn": ("Steinunni", "Steinunni", "Steinunnar"),
    "ösp": ("Ösp", "Ösp", "Aspar"), "björk": ("Björk", "Björk", "Bjarkar"), "rós": ("Rós", "Rós", "Rósar"),
    "dögg": ("Dögg", "Dögg", "Daggar"), "ýr": ("Ýri", "Ýri", "Ýrar"),
}


def _first(name: str, man: bool) -> tuple[str, str, str] | None:
    low = name.lower()
    if low in IRREGULAR:
        return IRREGULAR[low]
    if low.endswith("ur") and len(low) > 3:                       # Haraldur, Guðmundur
        stem = name[:-2]
        return stem, stem + "i", stem + ("s" if not low.endswith(("ður", "undur")) else "ar")
    if low.endswith("i"):                                         # Helgi, Bjarni
        return (name[:-1] + "a",) * 3
    if low.endswith("a"):                                         # Anna -> Önnu
        stem = re.sub(r"[aA](?=[^aáeéiíoóuúyýöæ]+$)", lambda m: "Ö" if m.group() == "A" else "ö", name[:-1])
        return (stem + "u",) * 3
    if low.endswith(("ar", "ir")):                                # Gunnar, Birgir
        if low.endswith("ir"):
            return name[:-1], name[:-1], name[:-1] + "s"
        return name, name + "i", name + "s"
    if man:                                                       # Kristján, Viktor, Benedikt
        return (name, name + "i", name + "s") if re.search(r"[bdfgklmnprtv]$", low) else None
    for end, (dative, genitive) in {"dís": ("i", "ar"), "unn": ("i", "ar"), "ín": ("u", "ar"), "rún": ("u", "ar"),
                                    "ný": ("ju", "jar"), "ey": ("ju", "jar")}.items():
        if low.endswith(end):
            return name + dative, name + dative, name + genitive
    return None


def declined(name: str) -> list[str]:
    """An Icelandic name in the accusative, dative and genitive; nothing when a part can't be declined with certainty."""
    parts = name.split()
    last = parts[-1].lower() if parts else ""
    if len(parts) < 2 or not last.endswith(("son", "dóttir")):
        return []
    tails = [parts[-1], parts[-1][:-2] + "yni", parts[-1] + "ar"] if last.endswith("son") else \
        [parts[-1][:-2] + "ur"] * 3
    given = [_first(p, last.endswith("son")) for p in parts[:-1]]
    if given[0] is None:
        return []
    out = []
    for case in range(3):
        words = [g[case] if g else p for g, p in zip(given, parts[:-1])] + [tails[case]]
        out.append(" ".join(words))
    return [x for x in dict.fromkeys(out) if x != name]


# fathers' and mothers' names as they stand in a patronymic, without accents: enough to know 'Bragason' from 'Thomason'
PARENTS = set("""adalsteins agusts albert alberts alfreds andres ara arna arnars arnor arnthors asgeirs asgrims asmundar atla axels
baldurs baldvins benedikts bergs birgis bjarka bjarna bjarnar bjorgvins bjorns braga brynjars brynjolfs dags davids egils einars
eiriks eliasar emils erlends erlings eyjolfs eythors finnboga finns fridriks gardars geirs gests gisla grims gudbjarts gudjons gudlaugs
gudmundar gudna gunnars gunnlaugs gylfa hafsteins hafthors hakonar halldors hallgrims haralds hauks hedins helga helgu hermanns
hilmars hinriks hjalmars hjalta hlyns hoskuldar hrafns hreins hugins ingolfs ingimars ingimundar ingva ingvars isaks isleifs ivars
jakobs jens johanns johannesar jonas jonasar jons juliusar karls kjartans kolbeins konrads kristins kristjans kristofers lars
leifs logna ludviks magnusar magnus mars matthiasar odds olafs ola omars orra oskars otta ottars palls pals palma peturs ragnars
reynis runars samuels sighvats sigfus sigmars sigmundar sigthors sigurbjorns sigurdar sigurgeirs sigurjons sigurthors sigurvins
skarphedins skula snaebjorns snorra stefans steinars steingrims steins steinthors sturlu svavars sveins sverris theodors
thorarins thorbergs thorbjorns thordar thorgeirs thorgils thorhalls thoris thorlaks thors thorsteins thorvalds trausta tomasar tryggva
unnsteins unnars valdimars valgeirs valgards valurs vals vidars vigfusar viglunds vilbergs vilhjalms vikings viktors ogmundar orlygs orvars""".split())
# first names whose spelling is Icelandic although the letters also occur elsewhere
GIVEN = set("""matthías jóhann jóhannes jónas jón páll ólafur árni ágúst kári óli rúnar lárus júlíus kristján stefán hákon hálfdán
sigrún kristín guðrún jóhanna ásta ólöf ósk sólveig bryndís vigdís ásdís þórdís hjördís ásgeir ásmundur áslaug íris ívar ísak
ísleifur ómar óttar úlfar ýmir ásgrímur pálmi ráðhildur rósa sóley hrönn björk björg björgvin björgólfur höskuldur jökull örn
örvar ösp snædís sædís ævar ægir dagný guðný signý árný sólrún hólmfríður jónína kolbrún margrét elísabet steinþór"""
            .split())


def plain(text: str) -> str:
    """Lower case without accents, the way names are typed abroad: 'Þórður Bragason' -> 'thordur bragason'."""
    import unicodedata
    low = text.lower().replace("þ", "th").replace("ð", "d").replace("æ", "ae").replace("ø", "o")
    return "".join(c for c in unicodedata.normalize("NFKD", low) if not unicodedata.combining(c))


def icelandic_patronymic(word: str) -> bool:
    """Is this word, wherever it stands in a name, an Icelandic patronymic? 'Bragason' and 'Bragasson' are,
    'Jackson' and 'Thomason' aren't."""
    stem = patronym(word)
    if not stem:
        return False
    if word.lower().endswith("ttir"):
        return True
    p = plain(stem)
    return p in PARENTS or (p.endswith("as") and p[:-1] in PARENTS)


def middle_patronymic(name: str) -> str | None:
    """'Bragason' of 'Jakob Bragason Nowak': an Icelander with a family name carries the patronymic before it."""
    return next((p for p in name.split()[1:-1] if icelandic_patronymic(p)), None)


def respelled(name: str) -> str:
    """A patronymic with one s too many, put right: 'Bragasson' -> 'Bragason' (Bragi's genitive is Braga)."""
    def one(w):
        s = patronym(w)
        return w[:-4] + w[-3:] if s and w.lower().endswith("asson") and plain(s)[:-1] in PARENTS \
            and plain(s) not in PARENTS else w
    return " ".join(one(w) for w in name.split())


def spelling(word: str) -> str:
    """A name's last or middle word, so that one letter too many or too few in '-son' makes no difference: 'Bragasson' is 'Bragason' and
    'Sigurdson' is 'Sigurðsson'. Everybody spells these wrong now and then, and it never makes somebody another person."""
    w = plain(word)
    return re.sub(r"s+on$", "son", w) if len(w) > 5 else w


def other_spelling(name: str) -> str | None:
    """The name with its patronymic spelled the other way ('Sturlasson' / 'Sturlason', 'Sigurðson' / 'Sigurðsson'), where the list of parents'
    names can't say which is right. Icelandic names only: 'Jackson' has no second spelling."""
    home = icelandic(name) or any(icelandic_patronymic(w) for w in name.split()[1:])
    out = []
    for i, w in enumerate(name.split()):
        low = w.lower()
        if i and len(w) > 6 and w == respelled(w):
            stem = plain(w[:-3])                       # 'Jonas' + 'son' as it stands, or 'Jona' + 'son'
            if low.endswith("asson") and stem not in PARENTS and stem[:-1] not in PARENTS and (home or len(w) > 7):
                w = w[:-4] + w[-3:]
            elif home and low.endswith("son") and not low.endswith("sson") and stem not in PARENTS:
                w = w[:-3] + "s" + w[-3:]
        out.append(w)
    new = " ".join(out)
    return new if new != name else None


def listed_forms(name: str) -> list[tuple[str, str]]:
    """(form, what it leaves out) for each way a register may list somebody, the fullest first. Somebody with a
    patronymic and a family name is often listed under only one of them."""
    parts, right = name.split(), respelled(name)
    out = [(name, "")] + [(x, "") for x in (right if right != name else None, other_spelling(right)) if x]
    if is_quoted(name):
        return out                               # quotes rule out other names, not the right spelling of this one
    mid = middle_patronymic(right)
    if mid:
        out.append((f"{parts[0]} {mid}", f"without the family name {parts[-1]}"))
        out.append((f"{parts[0]} {parts[-1]}", f"without the patronymic {mid}"))
    return list(dict.fromkeys(out))


def icelandic(name: str, country: str | None = None) -> bool:
    from panoptes.sources.synthesis import _name_origin
    return country == "IS" or (not country and (_name_origin(name) or ("", 0))[0] == "IS")


def shortened(name: str) -> list[str]:
    """'Helgi Páll Árnason' is also listed as 'Helgi P. Árnason' and 'Helgi Árnason'."""
    parts = name.split()
    if len(parts) < 3 or is_quoted(name):
        return []
    return [f"{parts[0]} {' '.join(p[0] + '.' for p in parts[1:-1])} {parts[-1]}", f"{parts[0]} {parts[-1]}"]


def written_forms(name: str, country: str | None = None) -> list[tuple[str, str]]:
    """(label, form) for each other way the name is written, the most telling first."""
    out = [("Web mention (declined)", x) for x in (declined(respelled(name)) if icelandic(name, country) else [])]
    if respelled(name) != name:
        out.insert(0, ("Web mention (patronymic as usually spelled)", respelled(name)))
    if other := other_spelling(respelled(name)):
        out.insert(0, ("Web mention (patronymic spelled the other way)", other))
    if (mid := middle_patronymic(respelled(name))) and not is_quoted(name):
        out += [("Web mention (without the family name)", f"{name.split()[0]} {mid}"),
                ("Web mention (without the patronymic)", f"{name.split()[0]} {name.split()[-1]}")]
    out += [("Web mention (middle name as initial)", x) for x in shortened(name)[:1]]
    return out


def named_in(text: str, name: str, country: str | None = None) -> str | None:
    """How the person is named in the text: "full", "partial" (with only one of two last names, which a namesake may
    share) or None."""
    flat = " ".join(re.sub(r"[^\w.' -]+", " ", text.lower()).split())
    found = [label for label, f in written_forms(name, country) if re.search(rf"(?<!\w){re.escape(f.lower())}(?!\w)", flat)]
    if not found:
        from panoptes import scripts
        low = text.lower()
        if any(f.lower() in low for f in scripts.latin_forms(name) + scripts.home_forms(name, country)):
            return "full"
    return None if not found else "partial" if all("(without" in x for x in found) else "full"


def _genitives(first: str) -> set[str]:
    """How a first name is written inside a patronymic: 'Jakob' -> {'Jakobs'}, 'Sigurður' -> {'Sigurðar', 'Sigurðs'}."""
    out = set()
    for man in (True, False):
        forms = _first(first, man)
        if forms:
            out.add(forms[2].lower())
            if forms[2].lower().endswith("ar"):
                out.add(forms[2].lower()[:-2] + "s")
    return out


def patronym(surname: str) -> str | None:
    """'Haraldsson' -> 'haralds', 'Jakobsdóttir' -> 'jakobs': the parent's name as the patronymic carries it."""
    low = surname.lower()
    for end in ("dóttir", "dottir", "son", "bur"):
        if low.endswith(end) and len(low) > len(end) + 2:
            return low[:-len(end)]
    return None


def other_middle(name: str, shown: str) -> bool:
    """Do both give a middle name, and not the same one? Then 'Jane Ann Testman' isn't 'Jane Ruth Testman'. One that is
    missing, extra or an initial says nothing against it."""
    from panoptes.identity import middle_swapped
    if is_quoted(name):
        return not_the_quoted(shown)
    def words(x):                # plain() writes 'Þ.' as 'th' and 'Æ.' as 'ae': still initials, of 'Þór' and 'Ægir'
        mid = plain(respelled(x)).replace(".", "").split()[1:-1]
        return [{"th": "t", "ae": "a"}.get(w, w.replace("th", "t", 1) if w.startswith("th") else w) for w in mid]
    a, b = words(name), words(shown)
    return bool(a and b) and middle_swapped(a, b)


def names_parent(patronymic: str, other: str) -> bool:
    """Does 'Bragason' name somebody called 'Bragi ...'?"""
    stem = patronym(patronymic)
    return bool(stem) and plain(stem) in {plain(x) for x in _genitives(other.split()[0])}


def kinship(subject: str, other: str) -> str | None:
    """What two names alone say about two people at one address. Icelandic patronymics carry the parent's first name:
    'Jakob Guðmundsson' may be the father of 'Katrín Jakobsdóttir', 'Anna Katrínardóttir' her daughter, and two people
    with the same patronymic are possibly siblings. Elsewhere a shared surname is a possible relative. Names alone
    prove nothing: every answer is a 'possibly'."""
    s, o = subject.split(), other.split()
    if len(s) < 2 or len(o) < 2 or [w.lower() for w in s] == [w.lower() for w in o]:
        return None
    def parent(parts):
        mid = middle_patronymic(" ".join(parts))
        return patronym(respelled(mid or parts[-1])), bool(mid)
    (sp, s_mid), (op, o_mid) = parent(s), parent(o)
    family = s[-1].lower() == o[-1].lower() and not patronym(s[-1])
    if family and sp and plain(sp) in {plain(x) for x in _genitives(o[0])}:
        return "very likely a parent (the patronymic names them and they share the family name)"
    if family and op and plain(op) in {plain(x) for x in _genitives(s[0])}:
        return "very likely a child (the patronymic names the subject and they share the family name)"
    if family and sp and op and plain(sp) == plain(op):
        return "very likely a sibling (same parent's name and family name)"
    if sp and sp in _genitives(o[0]):
        return "possibly a parent (the patronymic names them)"
    if op and op in _genitives(s[0]):
        return "possibly a child (their patronymic names the subject)"
    if sp and op and sp == op:
        return "possibly a sibling (same parent's name)"
    if family:
        return "possibly a relative (same surname)"
    return None


# ---- a name in quotation marks: that name and no other
# the quoted names of the running search, each as its words without accents. A context variable, so that two searches at once
# (the app can extend a case while another runs) don't mix.
QUOTED: ContextVar[tuple[tuple[str, ...], ...]] = ContextVar("quoted_names", default=())
QUOTES = re.compile("^\\s*(?:\"([^\"]+)\"|“([^”“\"]+)[”“\"]|„([^“”\"]+)[“”\"]|«\\s*([^»]+?)\\s*»|「([^」]+)」)\\s*$")
TITLES = {"dr", "mr", "mrs", "ms", "miss", "prof", "professor", "sir", "jr", "sr", "ii", "iii", "iv", "phd", "md", "herr", "frau", "rev"}


# written before a name, or after it. Words that are also names ('Dean', 'King', 'Major Johnson') only go when a whole name remains
BEFORE = {"dr", "mr", "mrs", "ms", "miss", "mx", "prof", "professor", "sir", "dame", "lord", "lady", "baroness", "baron", "rev", "reverend", "fr", "rabbi",
          "imam", "sheikh", "sen", "senator", "rep", "representative", "congressman", "congresswoman", "gov", "governor", "president", "minister", "hon",
          "honorable", "honourable", "ambassador", "mayor", "councillor", "cllr", "capt", "captain", "cpt", "lt", "lieutenant", "sgt", "sergeant", "col",
          "colonel", "gen", "general", "maj", "major", "adm", "admiral", "judge", "justice", "coach", "chef", "atty", "attorney", "adv", "advocate",
          "herr", "frau", "hr", "fru", "dipl", "ing", "mag", "dott", "dra", "sr", "sra", "shri", "smt", "pastor", "bishop", "us", "former", "ex",
          "сенатор", "депутат", "проф", "др"}
AFTER = {"phd", "md", "dds", "dvm", "rn", "bsn", "np", "jd", "llm", "llb", "esq", "cpa", "mba", "msc", "bsc", "cfa", "frcs", "mbe", "obe", "cbe", "kbe", "qc", "kc",
         "mp", "msp", "mep", "mla", "mph", "lcsw", "pmp", "cissp", "pe", "mbbs", "mbchb", "do", "dmd", "edd", "psyd", "jp"}


SITE_WORDS = re.compile(r"(['’]s (closet|profile|page|channel|blog|shop|store|homepage)|\s+GIFs?|\s+on (Teletype|VSCO|Behance|Dribbble|Medium)|\s+in ZEPETO)\s*$", re.I)


def untitled(name: str) -> str:
    """'Dr. Jane Testman' and 'Jane Doe, PhD' without what isn't their name. At least a first and a last name stay."""
    name = SITE_WORDS.sub("", name or "") or name
    words = (name or "").split()
    def bare(w):
        return re.sub(r"[.,()]", "", w).lower()
    cut = words[:]
    while len(cut) > 2 and bare(cut[0]) in BEFORE:
        cut = cut[1:]
    while len(cut) > 2 and bare(cut[-1]) in AFTER and (cut[-1].strip(".,()").isupper() or "." in cut[-1] or cut[-2].endswith(",") or bare(cut[-1]) == "phd"):
        cut = cut[:-1]
    return " ".join(cut).rstrip(",") if len(cut) < len(words) else name


def quoted(text: str) -> str | None:
    """The name inside quotation marks, when the whole input stands in them."""
    m = QUOTES.match(text)
    return next((" ".join(g.split()) for g in m.groups() if g), None) if m else None


def _words(name: str) -> list[str]:
    return [spelling(w) for w in re.sub(r"[^\w' ]+|_", " ", plain(name.replace("-", ""))).split() if w]


def only_these(names) -> None:
    """From here on, these names mean exactly themselves."""
    QUOTED.set(tuple(dict.fromkeys(tuple(_words(n)) for n in names if len(_words(n)) > 1)))


def is_quoted(name: str) -> bool:
    want = QUOTED.get()
    return bool(want) and tuple(_words(name)) in want


def not_the_quoted(shown: str) -> bool:
    """A name that holds a quoted one and another name with it: 'Jane Ann Testman' or 'J. Testman' when "Jane Testman" was asked."""
    from panoptes.knowledge import COUNTRIES, NOT_NAME_WORDS, looks_like_name
    shown = re.sub(r"\(.*?\)|\s[|–—-]\s.*$", " ", shown)
    have = [w for w in _words(shown) if w not in TITLES]
    if len(have) < 2:
        return False
    for want in QUOTED.get():
        first, last = want[0], want[-1]
        if have == list(want) or sorted(have) == sorted(want):
            return False
    for want in QUOTED.get():
        first, last = want[0], want[-1]
        if not {first, last} <= set(have):
            continue
        a, b = have.index(first), len(have) - 1 - have[::-1].index(last)
        between = have[a + 1:b] if a < b else []
        if a < b and between != list(want[1:-1]):
            return True
        extra = [w for w in have if w not in want]
        if extra and looks_like_name(" ".join(w for w in shown.replace(",", " ").split() if w.strip(".").lower() not in TITLES)) \
                and not any(w in NOT_NAME_WORDS or w in COUNTRIES for w in extra):
            return True
    return False


def _cased(text: str) -> str:
    """Accents off, capitals kept."""
    import unicodedata
    for a, b in (("Þ", "Th"), ("þ", "th"), ("Ð", "D"), ("ð", "d"), ("Æ", "Ae"), ("æ", "ae"), ("Ø", "O"), ("ø", "o")):
        text = text.replace(a, b)
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def names_only_others(text: str) -> bool:
    """Does a text name somebody with a name in between ('Jane Ann Testman') and nowhere the quoted person? False when it
    names neither."""
    want = QUOTED.get()
    if not want or not text:
        return False
    flat = " ".join(re.sub(r"[\"“”„'’]", "", _cased(text)).split())
    others = False
    for words in want:
        forms = [list(words)] + [_words(d) for d in declined(" ".join(w.capitalize() for w in words))]
        for f in forms:
            whole = r"[ \-_.]+".join(map(re.escape, f))
            back = rf"{re.escape(f[-1])},? {' '.join(map(re.escape, f[:-1]))}(?! [A-Z][a-zA-Z]*\b)"
            if re.search(rf"(?<!\w){whole}(?!\w)", flat, re.I) or re.search(rf"(?<!\w)(?i:{back})(?!\w)", flat):
                return False
            first, last = re.escape(f[0]), re.escape(f[-1])
            if re.search(rf"(?<!\w)(?i:{first})(?: [A-Z][\w\-]*\.?){{1,3}} (?i:{last})(?!\w)", flat) or \
                    re.search(rf"(?<!\w)(?i:{last}), (?i:{first}) [A-Z][\w\-]*", flat):
                others = True
    return others


NAMED = ("person", "display_name", "matched_name", "full_name", "owner", "holder", "name")


def about_another(finding) -> bool:
    """Is this finding about somebody whose name only contains the quoted one? What was worked out, and other people around
    the subject, are left alone."""
    if not QUOTED.get() or finding.category in ("insight", "summary") or finding.category == "relationship" and "profile" not in finding.title.lower():
        return False
    d = finding.data
    shown = [v for k in NAMED if isinstance(v := d.get(k), str)]
    if finding.category in ("profile", "person", "alias") and "name" in finding.title.lower():
        shown.append(finding.value)
    if "display title" in finding.title.lower() or finding.category == "relationship" or finding.title.startswith("Wikipedia"):
        shown.append(re.split(r"\s[|–—(-]\s?|\s@", finding.value)[0])              # 'Jane Ann Testman | @janet', 'Jane Ann Testman - painter'
    if any(not_the_quoted(x) for x in shown):
        return True
    text = " · ".join(str(x) for x in (finding.title, finding.value, d.get("page_title"), d.get("snippet")) if x)
    return names_only_others(text)
