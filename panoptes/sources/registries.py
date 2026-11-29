"""National company registers: who runs and owns a company, where it is registered, when it was founded.

Many countries publish their company register for free - and the register names the people behind each company:
board members, managers, beneficial owners, often with a birth year and month. For a person that is some of the
most solid information there is (an official record, not a profile anyone could make up).

is-registry   Iceland (Skatturinn fyrirtaekjaskra): legal address, board, beneficial owners with birth month and
              ownership share, annual accounts on file.
no-registry   Norway (Bronnoysund): address, founding date, employees, website, and every role with birth date.
dk-registry   Denmark (CVR): address, phone, email, founding date, owners.
fi-registry   Finland (PRH / YTJ): business ID, addresses, website, founding date.
fr-registry   France (recherche-entreprises): a company's executives with birth month - and, given a person's name,
              every French company that person runs.

A register is only asked about a company that looks like it is registered there - its legal suffix ('ehf', 'AS',
'ApS', 'Oy', 'SARL'...) or the subject's known country - so a namesake company abroad isn't mistaken for it.
When a person named in the register is the subject (by a name already established), that is reported as the
subject's own role, with the birth date the register shows.
"""
from __future__ import annotations

import html as htmlmod
import re

import httpx

from panoptes.models import Entity, Finding
from panoptes.sources.base import Context, Source
from panoptes.sources.company import _f, norm_org

CODE_HEADERS = {"User-Agent": "Mozilla/5.0 (Panoptes OSINT)"}     # grep.app turns away some client headers
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; panoptes-osint)", "Accept": "application/json, text/html"}

# legal-form suffixes that say which country's register holds a company
SUFFIX_COUNTRY = {
    "IS": r"ehf|hf|slf|ses|sf",
    "NO": r"as|asa|ans|da|enk|nuf",
    "DK": r"aps|a/s|ivs|i/s|k/s|p/s",
    "FI": r"oy|oyj|ky|tmi",
    "FR": r"sas|sasu|sarl|eurl|sa|sci|snc",
}


def registered_in(company: str) -> str | None:
    """'GUSK ehf' -> 'IS', 'Equinor ASA' -> 'NO'; None when the name carries no country's legal form."""
    low = company.lower().strip().rstrip(".")
    for cc, pat in SUFFIX_COUNTRY.items():
        if re.search(rf"(?:^|\s)(?:{pat})\.?$", low):
            return cc
    return None


def bare(company: str) -> str:
    """The name without its legal form: 'Novo Nordisk A/S' -> 'Novo Nordisk' (registers search names, not forms)."""
    pat = "|".join(SUFFIX_COUNTRY.values())
    return re.sub(rf"[\s,]+(?:{pat})\.?$", "", company.strip(), flags=re.I).strip() or company


def same_company(a: str, b: str) -> bool:
    """The same registered name, legal form aside - registers are exact, and 'GusKat' isn't 'GuSk'."""
    na, nb = norm_org(bare(a)), norm_org(bare(b))
    return bool(na) and na == nb


def _subject_names(ctx: Context) -> list[str]:
    return list(ctx.knowledge.trusted_values("name")) if ctx.knowledge else []


def _is_subject(ctx: Context, person: str) -> str | None:
    from panoptes.sources.social_direct import same_person_name
    return next((n for n in _subject_names(ctx) if same_person_name(person, n)), None)


class _Registry(Source):
    kinds = ("company",)
    stage = "enrich"          # after the primary sources, so the subject's name and country are usually known

    def applies(self, entity: Entity, ctx: Context) -> bool:
        if entity.kind != "company":
            return True
        cc = registered_in(entity.value)
        if cc:
            return cc == self.country
        known = ctx.knowledge.country_code() if ctx.knowledge else None
        return bool(known) and known.upper() == self.country

    def people(self, ctx: Context, entity: Entity, company: str, url: str, people: list[dict]) -> list[Finding]:
        """Each person the register names; the subject's own role stands out as a strong finding."""
        out = []
        for p in people[:25]:
            name, role = p.get("name"), p.get("role") or "role"
            if not name:
                continue
            extra = {k: v for k, v in p.items() if k not in ("name", "role")}
            me = _is_subject(ctx, name)
            if me:
                out.append(_f(self.name, entity, "relationship", f"{role.capitalize()} of {company} (company register)",
                              f"{name} - {role}, {company}", url, 0.92, person=name, company=company,
                              corroborated_by=[f"name '{me}' is listed in the company register"], **extra))
                if p.get("born"):
                    out.append(_f(self.name, entity, "profile", "Born (company register)", p["born"], url, 0.9,
                                  person=name, note=f"from the register entry for {company}"))
            else:
                out.append(_f(self.name, entity, "person", f"{role.capitalize()} ({company})", name, url, 0.8,
                              company=company, **extra))
        return out


class IcelandRegistrySource(_Registry):
    name = "is-registry"
    country = "IS"
    description = ("Iceland's company register (Skatturinn): legal address, board, beneficial owners with birth "
                   "month and ownership share")
    BASE = "https://www.skatturinn.is/fyrirtaekjaskra"

    async def search(self, entity: Entity, ctx: Context):
        if not self.applies(entity, ctx):
            return
        q = re.sub(r"\s+(ehf|hf|slf|ses|sf)\.?$", "", entity.value.strip(), flags=re.I)
        try:
            r = await ctx.get(f"{self.BASE}/leit", params={"nafn": q}, headers=HEADERS, timeout=25,
                              follow_redirects=True)
        except httpx.HTTPError:
            return
        page = _text(r)
        rows = re.findall(r'href="[^"]*/kennitala/(\d{10})"[^>]*>\s*\d{10}\s*</a>\s*</td>\s*<td[^>]*>(.*?)</td>'
                          r'(?:\s*<td[^>]*>(.*?)</td>)?', page, re.S)
        if not rows and "/kennitala/" in str(r.url):        # one match: the register goes straight to it
            rows = [(str(r.url).rstrip("/").split("/")[-1], entity.value, "")]
        for kt, shown, _addr in rows[:3]:
            shown = _clean(shown)
            if not same_company(shown, entity.value):
                continue
            url = f"{self.BASE}/leit/kennitala/{kt}"
            try:
                d = await ctx.get(url, headers=HEADERS, timeout=25, follow_redirects=True)
            except httpx.HTTPError:
                continue
            info = parse_is_company(_text(d))
            yield _f(self.name, entity, "company", "Icelandic company (register)", f"{shown} (kt. {kt})", url, 0.93,
                     id=kt, legal_address=info.get("legal_address"), postal_address=info.get("postal_address"),
                     form=info.get("form"), accounts_filed=info.get("accounts"))
            for f in self.people(ctx, entity, shown, url, info["people"]):
                yield f


def _text(r: httpx.Response) -> str:
    try:
        return r.content.decode("utf-8")
    except UnicodeDecodeError:
        return r.content.decode("latin-1")


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", htmlmod.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def _lines(page: str) -> list[str]:
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", page, flags=re.S)
    t = re.sub(r"<br\s*/?>", "\n", t)
    t = htmlmod.unescape(re.sub(r"<[^>]+>", "\n", t))
    return [re.sub(r"\s+", " ", x).strip() for x in t.splitlines() if x.strip()]


def parse_is_company(page: str) -> dict:
    """Fields of a Skatturinn company page: addresses, form, board ('Name - role') and beneficial owners."""
    lines = _lines(page)
    out: dict = {"people": []}
    try:
        i = lines.index("Póstfang")
    except ValueError:
        return out
    labels = []
    j = i
    while j < len(lines) and lines[j] in ("Póstfang", "Lögheimili", "Sveitarfélag", "Rekstrarform"):
        labels.append(lines[j])
        j += 1
    vals, k = [], j
    while k < len(lines) and len(vals) < 2 * len(labels) and lines[k] not in ("Forráðamaður", "Forráðamenn"):
        vals.append(lines[k])
        k += 1
    # addresses come as two lines each (street, postcode + town); form is one line, prefixed by its code
    joined, n = [], 0
    while n < len(vals):
        if n + 1 < len(vals) and re.match(r"^\d{3,4}\b", vals[n + 1]):
            joined.append(f"{vals[n]}, {vals[n + 1]}")
            n += 2
        else:
            joined.append(vals[n])
            n += 1
    if joined:
        out["postal_address"] = joined[0]
    if len(joined) > 1:
        out["legal_address"] = joined[1]
    form = next((v for v in joined if "(" in v and v.endswith(")")), None)
    out["form"] = form
    for line in lines[k:k + 12]:
        m = re.match(r"^(.+?)\s+-\s+(stjórnarmaður|stjórnarformaður|framkvæmdastjóri|varamaður|prókúruhafi|"
                     r"forráðamaður|meðstjórnandi|endurskoðandi)\b", line, re.I)
        if m:
            out["people"].append({"name": m.group(1), "role": ROLE_IS.get(m.group(2).lower(), m.group(2))})
    out["accounts"] = sum(1 for x in lines if x == "Ársreikningur") or None
    if "Raunverulegir eigendur" in lines:
        o = len(lines) - 1 - lines[::-1].index("Raunverulegir eigendur") if lines.count("Raunverulegir eigendur") \
            else 0
        # the owners block is the one followed by its column headings
        for idx, x in enumerate(lines):
            if x == "Raunverulegir eigendur" and idx + 2 < len(lines) and "Fæðingarár" in " ".join(lines[idx:idx + 4]):
                o = idx
                break
        block = lines[o + 1:o + 40]
        heads = ("Fæðingarár/mán", "Búsetuland", "Ríkisfang", "Eignarhlutur", "Tegund eignahalds")
        names, n = [], 0
        while n < len(block) and block[n] not in heads:
            names.append(block[n])
            n += 1
        while n < len(block) and block[n] in heads:
            n += 1
        rest = block[n:]
        for idx, name in enumerate(names[:5]):
            vals = rest[idx * 5: idx * 5 + 5]
            if not vals:
                break
            born = _is_month(vals[0]) if vals else None
            entry = {"name": name, "role": "beneficial owner", "born": born,
                     "residence": vals[1].strip(". ") if len(vals) > 1 else None,
                     "share": vals[3] if len(vals) > 3 else None}
            prior = next((p for p in out["people"] if p["name"] == name), None)
            if prior:
                prior.update({k: v for k, v in entry.items() if k not in ("name", "role") and v})
                prior["role"] = f"{prior['role']} and beneficial owner"
            else:
                out["people"].append(entry)
    return out


ROLE_IS = {"stjórnarmaður": "board member", "stjórnarformaður": "chair of the board", "framkvæmdastjóri": "managing director",
           "varamaður": "alternate board member", "prókúruhafi": "authorised signatory", "meðstjórnandi": "board member",
           "forráðamaður": "officer", "endurskoðandi": "auditor"}
MONTHS_IS = {"jan": 1, "feb": 2, "mar": 3, "apr": 4, "maí": 5, "mai": 5, "jún": 6, "jun": 6, "júl": 7, "jul": 7,
             "ágú": 8, "agu": 8, "sep": 9, "okt": 10, "nóv": 11, "nov": 11, "des": 12}


def _is_month(s: str) -> str | None:
    m = re.match(r"(\d{4})-([^\W\d_]+)", s.strip())
    if not m:
        return None
    mon = MONTHS_IS.get(m.group(2).lower()[:3])
    return f"{m.group(1)}-{mon:02d}" if mon else m.group(1)


class NorwayRegistrySource(_Registry):
    name = "no-registry"
    country = "NO"
    description = "Norway's company register (Brønnøysund): address, founding date, website, every role with birth date"
    API = "https://data.brreg.no/enhetsregisteret/api"

    async def search(self, entity: Entity, ctx: Context):
        if not self.applies(entity, ctx):
            return
        try:
            d = await ctx.get_json(f"{self.API}/enheter", params={"navn": bare(entity.value), "size": 5}, headers=HEADERS,
                                   timeout=20)
        except (httpx.HTTPError, ValueError):
            return
        for e in (d.get("_embedded") or {}).get("enheter", []):
            if not same_company(e.get("navn", ""), entity.value):
                continue
            org = e.get("organisasjonsnummer")
            url = f"https://virksomhet.brreg.no/nb/oppslag/enheter/{org}"
            a = e.get("forretningsadresse") or e.get("postadresse") or {}
            addr = ", ".join(x for x in [" ".join(a.get("adresse") or []), f"{a.get('postnummer', '')} "
                                         f"{a.get('poststed', '')}".strip()] if x)
            yield _f(self.name, entity, "company", "Norwegian company (register)", f"{e.get('navn')} (org. {org})",
                     url, 0.93, id=org, address=addr or None, founded=e.get("stiftelsesdato"),
                     employees=e.get("antallAnsatte"), website=e.get("hjemmeside"),
                     form=(e.get("organisasjonsform") or {}).get("beskrivelse"),
                     industry=(e.get("naeringskode1") or {}).get("beskrivelse"),
                     bankrupt=e.get("konkurs") or None,
                     pivots=[Entity("domain", _host(e["hjemmeside"]))] if e.get("hjemmeside") else [])
            people = []
            try:
                roles = await ctx.get_json(f"{self.API}/enheter/{org}/roller", headers=HEADERS, timeout=20)
            except (httpx.HTTPError, ValueError):
                roles = {}
            for g in roles.get("rollegrupper", []):
                for ro in g.get("roller", []):
                    p = ro.get("person") or {}
                    n = p.get("navn") or {}
                    if not n or ro.get("avregistrert") or p.get("erDoed"):
                        continue
                    full = " ".join(x for x in (n.get("fornavn"), n.get("mellomnavn"), n.get("etternavn")) if x)
                    kind = ro.get("type") or {}
                    role = ROLE_NO.get(kind.get("kode"), (kind.get("beskrivelse") or "role").lower())
                    people.append({"name": full, "role": role,
                                   "born": p.get("fodselsdato")})
            for f in self.people(ctx, entity, e.get("navn"), url, people):
                yield f
            break


ROLE_NO = {"DAGL": "managing director", "LEDE": "chair of the board", "NEST": "deputy chair", "MEDL": "board member",
           "VARA": "alternate board member", "REVI": "auditor", "REGN": "accountant", "KONT": "contact person",
           "INNH": "owner", "DTPR": "partner", "DTSO": "partner", "KOMP": "general partner", "FFØR": "business manager",
           "OBS": "observer", "PROK": "authorised signatory", "SIGN": "signatory"}


def _host(url: str) -> str:
    return re.sub(r"^(https?://)?(www\.)?", "", url.strip().lower()).split("/")[0]


class DenmarkRegistrySource(_Registry):
    name = "dk-registry"
    country = "DK"
    description = "Denmark's company register (CVR): address, phone, email, founding date, owners"

    async def search(self, entity: Entity, ctx: Context):
        if not self.applies(entity, ctx):
            return
        try:
            r = await ctx.get("https://cvrapi.dk/api", params={"search": bare(entity.value), "country": "dk"},
                              headers=HEADERS, timeout=20)
            c = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return
        if not c.get("vat") or not same_company(c.get("name", ""), entity.value):
            return
        url = f"https://datacvr.virk.dk/enhed/virksomhed/{c['vat']}"
        addr = ", ".join(x for x in (c.get("address"), f"{c.get('zipcode') or ''} {c.get('city') or ''}".strip()) if x)
        pivots = [Entity("phone", f"+45 {c['phone']}")] if c.get("phone") else []
        pivots += [Entity("email", c["email"])] if c.get("email") else []
        yield _f(self.name, entity, "company", "Danish company (CVR)", f"{c['name']} (CVR {c['vat']})", url, 0.92,
                 id=c["vat"], address=addr or None, phone=c.get("phone"), email=c.get("email"),
                 founded=c.get("startdate"), closed=c.get("enddate"), employees=c.get("employees"),
                 form=c.get("companydesc"), industry=c.get("industrydesc"), pivots=pivots)
        people = [{"name": o.get("name"), "role": "owner"} for o in c.get("owners") or [] if o.get("name")]
        for f in self.people(ctx, entity, c["name"], url, people):
            yield f


class FinlandRegistrySource(_Registry):
    name = "fi-registry"
    country = "FI"
    description = "Finland's company register (PRH/YTJ): business ID, addresses, website, founding date"

    async def search(self, entity: Entity, ctx: Context):
        if not self.applies(entity, ctx):
            return
        try:
            d = await ctx.get_json("https://avoindata.prh.fi/opendata-ytj-api/v3/companies",
                                   params={"name": bare(entity.value)}, headers=HEADERS, timeout=25)
        except (httpx.HTTPError, ValueError):
            return
        for c in (d.get("companies") or [])[:100]:
            names = [n.get("name", "") for n in c.get("names") or [] if not n.get("endDate")]
            shown = next((n for n in names if same_company(n, entity.value)), None)
            if not shown:
                continue
            bid = (c.get("businessId") or {}).get("value")
            url = f"https://tietopalvelu.ytj.fi/yritys/{bid}"
            addr = None
            for a in c.get("addresses") or []:
                street = " ".join(str(x) for x in (a.get("street"), a.get("buildingNumber")) if x)
                town = next((p.get("city") for p in a.get("postOffices") or [] if p.get("city")), "")
                addr = ", ".join(x for x in (street, f"{a.get('postCode') or ''} {town}".strip()) if x) or addr
                if addr:
                    break
            site = (c.get("website") or {}).get("url")
            yield _f(self.name, entity, "company", "Finnish company (register)", f"{shown} ({bid})", url, 0.92,
                     id=bid, address=addr, website=site, founded=(c.get("businessId") or {}).get("registrationDate"),
                     pivots=[Entity("domain", _host(site))] if site else [])
            break


class FranceRegistrySource(_Registry):
    name = "fr-registry"
    country = "FR"
    kinds = ("company", "name")
    description = ("France's company register (recherche-entreprises): executives with birth month, and every "
                   "French company a person runs")
    API = "https://recherche-entreprises.api.gouv.fr/search"

    def applies(self, entity: Entity, ctx: Context) -> bool:
        if entity.kind == "name":
            known = ctx.knowledge.country_code() if ctx.knowledge else None
            return known is None or known.upper() == "FR"
        return super().applies(entity, ctx)

    async def search(self, entity: Entity, ctx: Context):
        if not self.applies(entity, ctx):
            return
        if entity.kind == "name":
            async for f in self._person(entity, ctx):
                yield f
            return
        try:
            d = await ctx.get_json(self.API, params={"q": bare(entity.value), "per_page": 5}, headers=HEADERS, timeout=20)
        except (httpx.HTTPError, ValueError):
            return
        for c in d.get("results") or []:
            if not same_company(c.get("nom_complet", ""), entity.value):
                continue
            url = f"https://annuaire-entreprises.data.gouv.fr/entreprise/{c['siren']}"
            yield _f(self.name, entity, "company", "French company (register)", f"{c['nom_complet']} (SIREN {c['siren']})",
                     url, 0.92, id=c["siren"], address=(c.get("siege") or {}).get("adresse"),
                     founded=c.get("date_creation"), closed=c.get("date_fermeture"),
                     active=c.get("etat_administratif") == "A")
            people = [{"name": _fr_name(p), "role": (p.get("qualite") or "executive").lower(),
                       "born": p.get("date_de_naissance")}
                      for p in c.get("dirigeants") or [] if p.get("type_dirigeant") == "personne physique"]
            for f in self.people(ctx, entity, c["nom_complet"], url, people):
                yield f
            break

    async def _person(self, entity: Entity, ctx: Context):
        parts = entity.value.split()
        if len(parts) < 2:
            return
        try:
            d = await ctx.get_json(self.API, params={"nom_personne": parts[-1], "prenoms_personne": parts[0],
                                                     "per_page": 10}, headers=HEADERS, timeout=20)
        except (httpx.HTTPError, ValueError):
            return
        from panoptes.sources.social_direct import same_person_name
        hits = []
        for c in d.get("results") or []:
            for p in c.get("dirigeants") or []:
                if p.get("type_dirigeant") == "personne physique" and same_person_name(_fr_name(p), entity.value):
                    hits.append((c, p))
                    break
        people = {(_fr_name(p), p.get("date_de_naissance")) for _, p in hits}
        conf = 0.7 if len(people) == 1 else 0.5      # several different people of that name: leads only
        for c, p in hits[:8]:
            url = f"https://annuaire-entreprises.data.gouv.fr/entreprise/{c['siren']}"
            yield _f(self.name, entity, "relationship", f"Executive of a French company ({p.get('qualite') or 'role'})",
                     f"{_fr_name(p)} - {c['nom_complet']}", url, conf, born=p.get("date_de_naissance"),
                     company=c["nom_complet"], address=(c.get("siege") or {}).get("adresse"),
                     note=None if conf >= 0.7 else f"{len(people)} different people of this name run French companies",
                     pivots=[Entity("company", c["nom_complet"])] if conf >= 0.7 and hits.index((c, p)) < 3 else [])


def _fr_name(p: dict) -> str:
    first = (p.get("prenoms") or "").split()[:1]
    last = re.sub(r"\s*\(.*?\)", "", p.get("nom") or "")
    return " ".join(x.title() for x in first + [last] if x)


class CodeSearchSource(Source):
    name = "code-search"
    kinds = ("email", "username")
    description = "Public source code (grep.app, ~1M repositories): where an address or handle appears in code"

    async def search(self, entity: Entity, ctx: Context):
        v = entity.value.strip()
        if entity.kind == "username" and (len(v) < 6 or not re.fullmatch(r"[\w.\-]+", v)):
            return                                   # short handles match half the internet
        try:
            d = await ctx.get_json("https://grep.app/api/search", params={"q": v}, headers=CODE_HEADERS, timeout=20)
        except (httpx.HTTPError, ValueError):
            return
        hits = (d.get("hits") or {}).get("hits") or []
        total = (d.get("hits") or {}).get("total") or len(hits)
        if not hits:
            return
        names: dict[str, int] = {}
        for h in hits[:10]:
            snippet = _clean(re.sub(r'<div class="lineno">\d+</div>', " ", (h.get("content") or {}).get("snippet", "")))
            repo = h.get("repo") or ""
            url = f"https://github.com/{repo}/blob/{h.get('branch') or 'HEAD'}/{h.get('path', '')}"
            line = next((x for x in snippet.split("  ") if v.lower() in x.lower()), snippet)[:240]
            yield Finding(category="web", title=f"In public code: {repo}", value=line.strip() or url, url=url,
                          source=self.name, target=entity, confidence=0.7 if entity.kind == "email" else 0.4,
                          data={"repository": repo, "path": h.get("path"), "matches_overall": total})
            if entity.kind == "email":
                for m in re.finditer(r"([A-ZÀ-Þ][\w'\-]+(?:\s+[A-ZÀ-Þ][\w'\-]+){1,3})\s*[<(\[]\s*" + re.escape(v),
                                     snippet, re.I):
                    names[m.group(1).strip()] = names.get(m.group(1).strip(), 0) + 1
        for n, count in sorted(names.items(), key=lambda x: -x[1])[:2]:
            from panoptes.knowledge import looks_like_name
            if looks_like_name(n):
                yield Finding(category="profile", title="Name next to the address in code", value=n,
                              source=self.name, target=entity, confidence=0.75 if count > 1 else 0.65,
                              data={"times": count}, pivots=[Entity("name", n)])
