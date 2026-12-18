"""How a person's name is written where they live.

Icelandic declines names: 'Helgi Páll Árnason' is written about as 'Helga Páli Árnasyni', and an article that names
somebody only that way is never found under the first form. Long names are also shortened: the middle name is dropped or
becomes an initial."""
from __future__ import annotations

import re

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


def icelandic(name: str, country: str | None = None) -> bool:
    from panoptes.sources.synthesis import _name_origin
    return country == "IS" or (not country and (_name_origin(name) or ("", 0))[0] == "IS")


def shortened(name: str) -> list[str]:
    """'Helgi Páll Árnason' is also listed as 'Helgi P. Árnason' and 'Helgi Árnason'."""
    parts = name.split()
    if len(parts) < 3:
        return []
    return [f"{parts[0]} {' '.join(p[0] + '.' for p in parts[1:-1])} {parts[-1]}", f"{parts[0]} {parts[-1]}"]


def written_forms(name: str, country: str | None = None) -> list[tuple[str, str]]:
    """(label, form) for each other way the name is written, the most telling first."""
    out = [("Web mention (declined)", x) for x in (declined(name) if icelandic(name, country) else [])]
    out += [("Web mention (middle name as initial)", x) for x in shortened(name)[:1]]
    return out


def named_in(text: str, name: str, country: str | None = None) -> bool:
    """Is the person named in the text, in any of those forms?"""
    flat = " ".join(re.sub(r"[^\w.' -]+", " ", text.lower()).split())
    return any(re.search(rf"(?<!\w){re.escape(f.lower())}(?!\w)", flat) for _, f in written_forms(name, country))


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
    for end in ("dóttir", "son", "bur"):
        if low.endswith(end) and len(low) > len(end) + 2:
            return low[:-len(end)]
    return None


def kinship(subject: str, other: str) -> str | None:
    """What two names alone say about two people at one address. Icelandic patronymics carry the parent's first name:
    'Jakob Guðmundsson' may be the father of 'Katrín Jakobsdóttir', 'Anna Katrínardóttir' her daughter, and two people
    with the same patronymic are possibly siblings. Elsewhere a shared surname is a possible relative. Names alone
    prove nothing: every answer is a 'possibly'."""
    s, o = subject.split(), other.split()
    if len(s) < 2 or len(o) < 2 or [w.lower() for w in s] == [w.lower() for w in o]:
        return None
    sp, op = patronym(s[-1]), patronym(o[-1])
    if sp and sp in _genitives(o[0]):
        return "possibly a parent (the patronymic names them)"
    if op and op in _genitives(s[0]):
        return "possibly a child (their patronymic names the subject)"
    if sp and op and sp == op:
        return "possibly a sibling (same parent's name)"
    if not sp and s[-1].lower() == o[-1].lower():
        return "possibly a relative (same surname)"
    return None
