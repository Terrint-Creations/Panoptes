"""Boats and ships: a vessel by its name or number, and the vessels behind a person's or company's name.

Iceland's ship register names every owner, down to the share of a sailing boat, but answers only for a ship; an index of
it on this computer (panoptes/bulk.py) turns the question round. Norway's fishing register is searched by owner as it is."""
from __future__ import annotations

import asyncio
import re

from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, elsewhere, patient_get
from panoptes.sources.vehicles import _Registers, graphql

ICE_PAGE = "https://island.is/skipaskra"
NO_PAGE = "https://www.fiskeridir.no/statistikk-tall-og-analyse/data-og-statistikk-om-fartoy"
SDIR = "https://sdir-p-apim-common.azure-api.net/los-vesselsearch-internal/v1/vessel-list-nis-nor"
SDIR_PAGE = "https://skipssok.sdir.no/"
WD_API = "https://www.wikidata.org/w/api.php"
SHIP_WORDS = {"skemmtibátur": "pleasure boat", "seglskip": "sailing boat", "fiskiskip": "fishing vessel", "prammi": "barge",
              "farþegaskip": "passenger ship", "farþegabátur": "passenger boat", "önnur skip": "other", "björgunarskip": "rescue ship",
              "skuttogari": "stern trawler", "dráttarskip": "tug", "vinnuskip": "work boat", "ótilgreint": "unspecified",
              "flutningaskip": "cargo ship", "opinn bátur": "open boat", "mótorbátur": "motor boat"}
STATUS = {"afmáð": "struck from the register", "á aðalskipaskrá": "registered"}


def ship_type(v: str | None) -> str:
    """'Skemmtibátur -> SEGLSKIP' -> 'sailing boat': the narrowest word, in English where known."""
    last = re.sub(r"^[A-Z] - ", "", (v or "").split("->")[-1].strip())
    low = last.lower()
    return SHIP_WORDS.get(low) or (f"{low} ({SHIP_WORDS[k]})" if (k := next((k for k in SHIP_WORDS if k in low), None)) else low)


def own_ship(number) -> str:
    return f"IS:{number}"


class _Boats(_Registers):
    def _icelandic(self, e: Entity, s: dict, title: str, conf: float, **data) -> Finding:
        owners = [o["name"] + (f" ({o['sharePercentage']:g}%)" if o.get("sharePercentage") not in (None, 100) else "")
                  for o in s.get("owners") or [] if o.get("name")]
        status = STATUS.get((s.get("regStatus") or "").lower(), s.get("regStatus"))
        bits = [s.get("shipName"), ship_type(s.get("shipType")), f"{s['length']:g} m" if s.get("length") else "",
                s.get("manufactionYear") or "", s.get("region"), status]
        return self._v(e, title, " · ".join(str(b) for b in bits if b), ICE_PAGE, conf,
                       [Entity("ship", own_ship(s["regno"]))] if e.kind != "ship" else [], registration=s["regno"],
                       owners=owners, gross_tonnage=s.get("grossTonnage"), builder=s.get("manufacturer"), status=status,
                       country="Iceland", **data)

    def _norwegian(self, e: Entity, v: dict, title: str, conf: float, **data) -> Finding:
        owners = [", ".join(x for x in (o.get("name"), f"{o.get('postalCode') or ''} {o.get('city') or ''}".strip()) if x)
                  for o in v.get("owners") or [] if o.get("name")]
        bits = [v.get("name"), "fishing vessel", v.get("registrationMark"), f"{v['length']:g} m" if v.get("length") else "",
                f"built {v['buildYear']}" if v.get("buildYear") else ""]
        return self._v(e, title, " · ".join(str(b) for b in bits if b), NO_PAGE, conf, owners=owners,
                       registration=v.get("registrationMark"), call_sign=v.get("radioCallSign"), country="Norway",
                       registered=v.get("registrationDate"), engine_hp=v.get("enginePower"), **data)

    async def _fiskeridir(self, ctx: Context, text: str) -> list[dict]:
        return await self._rows(ctx, "https://api.fiskeridir.no/vessel-api/api/v1/vessels", query=text, size=50)


class ShipRegisterSource(_Boats):
    name = "ship-registers"
    kinds = ("ship",)
    description = ("A boat or ship by name, number or call sign: type, size, builder, home region, status and every owner "
                   "(Iceland's and Norway's ship registers, Norway's fishing vessels)")

    async def search(self, entity: Entity, ctx: Context):
        country, _, rest = entity.value.partition(":")
        text = rest if rest and len(country) == 2 else entity.value
        only = country.upper() if rest and len(country) == 2 else None
        jobs = {"Iceland's ship register": self._iceland(entity, ctx, text), "Norway's ship register": self._nor(entity, ctx, text),
                "Norway's fishing vessels": self._fishing(entity, ctx, text)}
        keep = {"IS": 1, "NO": 2}.get(only)
        for label in list(jobs):
            if keep and (("Iceland" in label) != (keep == 1)):
                jobs.pop(label).close()
        async for f in self._all(jobs, entity, ctx):
            yield f

    def _owner(self, e: Entity, name: str, url: str, conf: float, title: str, **data) -> Finding:
        company = bool(re.search(r"\b(hf|ehf|slf|sf|ses|ohf|as|asa|da|ans|ba|sa|ltd|inc|llc|bank\w*)\b\.?", name, re.I))
        return self._v(e, title, name, url, conf, [Entity("company" if company else "name", name)],
                       cat="company" if company else "person", **data)

    async def _iceland(self, e, ctx, text):
        d = await graphql(ctx, "query($i: ShipRegistryShipSearchInput!) { shipRegistryShipSearch(input: $i) { ships { shipName "
                               "shipType regno region regStatus grossTonnage length manufacturer manufactionYear owners { name "
                               "sharePercentage } } } }", {"i": {"qs": text}})
        out = []
        ships = (d.get("shipRegistryShipSearch") or {}).get("ships") or []
        for s in ships[:30]:
            conf = 0.9 if len(ships) == 1 else 0.6
            out.append(self._icelandic(e, s, "Ship (Iceland)", conf))
            out += [self._owner(e, o["name"], ICE_PAGE, conf, f"Owner of {s.get('shipName')} (Iceland)", share=o.get("sharePercentage"),
                                registration=s["regno"]) for o in s.get("owners") or [] if o.get("name")]
        return out

    async def _nor(self, e, ctx, text):
        rows = [v for v in await self._rows(ctx, SDIR, searchText=text, language="en")
                if text.lower() in {str(v.get(k) or "").lower() for k in ("name", "callSign", "imo")}]
        out = []
        for v in rows[:20]:
            people = [((r.get("legalEntity") or {}), r.get("roleType") or "") for r in v.get("roles") or []]
            owners = [p.get("name") for p, role in people if p.get("name")]
            conf = 0.9 if len(rows) == 1 else 0.6
            out.append(self._v(e, "Ship (Norway)", " · ".join(str(x) for x in (
                v.get("name"), v.get("callSign"), f"IMO {v['imo']}" if v.get("imo") else "", v.get("register"), v.get("status"),
                v.get("shipyard")) if x), SDIR_PAGE, conf, owners=owners, country="Norway"))
            for p, role in people:
                a = p.get("businessAddress") or {}
                if p.get("name"):
                    out.append(self._owner(e, p["name"], SDIR_PAGE, conf, f"{role or 'Owner'} of {v.get('name')} (Norway)",
                                           address=", ".join(str(a[k]) for k in ("streetName", "zipCode", "city", "country") if a.get(k))))
        return out

    async def _fishing(self, e, ctx, text):
        out = []
        for v in await self._fiskeridir(ctx, text):
            if text.lower() in {str(v.get(k) or "").lower() for k in ("name", "radioCallSign", "registrationMark")}:
                out.append(self._norwegian(e, v, "Fishing vessel (Norway)", 0.7))
                out += [self._owner(e, o["name"], NO_PAGE, 0.7, f"Owner of {v.get('name')} (Norway)",
                                    address=f"{o.get('postalCode') or ''} {o.get('city') or ''}".strip())
                        for o in v.get("owners") or [] if o.get("name")]
        return out


class OwnedBoatsSource(_Boats):
    name = "owned-boats"
    kinds = ("name", "company")
    stage = "enrich"
    description = ("Boats and ships in the name of a person or company: every owner in Iceland's ship register, pleasure boats "
                   "included (the register is read onto this computer once, a few minutes), owners of Norwegian fishing "
                   "vessels, New York charter captains, and ships, aircraft and cars known to belong to notable people")

    async def search(self, entity: Entity, ctx: Context):
        if len(entity.value) < 4 or (entity.kind == "name" and len(entity.value.split()) < 2):
            return
        jobs = {"Wikidata": self._notable(entity, ctx)}
        if not elsewhere(ctx, "IS"):
            jobs["Iceland's ship register"] = self._iceland(entity, ctx)
        if not elsewhere(ctx, "NO"):
            jobs["Norway's fishing vessels"] = self._norway(entity, ctx)
        if not elsewhere(ctx, "US"):
            jobs["New York charter boats"] = self._charter(entity, ctx)
        async for f in self._all(jobs, entity, ctx):
            yield f

    async def _iceland(self, e, ctx):
        from panoptes.bulk import ShipIndex, fill_ships
        from panoptes.names import icelandic, listed_forms, other_middle
        from panoptes.sources.works import same_one
        cc = ctx.knowledge.country_code() if ctx.knowledge else None
        index = ShipIndex()
        try:
            covered, due = index.coverage(), bool(index.due())
        finally:
            index.close()
        if due and (cc == "IS" or (e.kind == "name" and icelandic(e.value, cc))):
            if covered < 0.98:
                ctx.log("owned-boats: reading Iceland's ship register onto this computer, so boats can be found by owner (once, a "
                        "few minutes)", "info")
            async with ctx.lock("ship register"):
                covered = await fill_ships(ctx, progress=lambda i, n: (ctx.touch(), ctx.progress(self.name, e, i, n)))
        index = ShipIndex()
        try:
            out, seen = [], set()
            forms = listed_forms(e.value) if e.kind == "name" else [(e.value, "")]
            for form, missing in forms:
                words = form.split()
                for s, owner in index.owned_by(f"{words[0]} {words[-1]}" if e.kind == "name" else form):
                    if s["regno"] in seen or (
                            e.kind == "name" and (not same_one(owner, form) or other_middle(e.value, owner))):
                        continue
                    seen.add(s["regno"])
                    whole = not missing and (e.kind != "name" or len(owner.split()) == len(e.value.split()) > 2)
                    out.append(self._icelandic(e, s, "Boat or ship owned (Iceland)" + (f", {missing}" if missing else ""),
                                               0.8 if e.kind == "company" else 0.35 if missing else 0.7 if whole else 0.55, owner=owner,
                                               note=f"name match{', ' + missing if missing else ''}" if e.kind == "name" else None))
            if covered < 0.98 and covered > 0:
                ctx.log(f"owned-boats: {covered:.0%} of Iceland's ship register read so far; the next search continues", "info")
            return out
        finally:
            index.close()

    async def _norway(self, e, ctx):
        from panoptes.sources.works import _fold
        want = set(_fold(e.value).split())
        ends = {_fold(e.value).split()[0], _fold(e.value).split()[-1]}
        out = []
        for v in await self._fiskeridir(ctx, e.value):
            owner = next((o["name"] for o in v.get("owners") or [] if o.get("name") and (
                (have := set(_fold(o["name"]).split())) and (ends <= have and (have <= want or want <= have) if e.kind == "name"
                                                             else want <= have))), None)
            if owner:                       # the register writes both 'OLA NORDMANN' and 'NORDMANN OLA'
                out.append(self._norwegian(e, v, "Fishing vessel owned (Norway)", 0.5 if e.kind == "name" else 0.75, owner=owner.title(),
                                           note="name match" if e.kind == "name" else None))
        return out

    async def _charter(self, e, ctx):
        from panoptes.sources.works import same_one
        words = [re.sub(r"[^A-Z\-]", "", w) for w in e.value.upper().split()]
        like = f"{words[0]}%{words[-1]}" if e.kind == "name" else " ".join(words) + "%"
        rows = await self._rows(ctx, "https://data.ny.gov/resource/mxx4-xx35.json", **{"$where": f"upper(name) like '{like}'", "$limit": 20})
        return [self._v(e, "Charter boat captain (New York)", " · ".join(x for x in (
            (d.get("vessel_name") or "").title(), d.get("vessel_registration_number"), f"{(d.get('city') or '').title()}, {d.get('state') or ''}") if x),
            "https://data.ny.gov/d/mxx4-xx35", 0.45, owner=d["name"].title(), country="United States", note="name match")
            for d in rows if e.kind == "company" or same_one(d.get("name") or "", e.value)]

    async def _notable(self, e, ctx):
        """Wikidata knows who owns or captains the ships, aircraft and cars that have an article of their own."""
        async def api(**p):
            async with ctx.lock("wikidata"):
                r = await patient_get(ctx, WD_API, params={**p, "format": "json"}, headers=API_HEADERS, timeout=25)
            r.raise_for_status()
            return r.json()
        from panoptes.sources.works import same_one
        found = (await api(action="wbsearchentities", search=e.value, language="en", type="item", limit=5)).get("search") or []
        ids = [c["id"] for c in found if (same_one(c.get("label") or "", e.value) if e.kind == "name"
                                          else (c.get("label") or "").lower() == e.value.lower())][:3]
        out = []
        for qid in ids:
            for prop, rel in (("P127", "owner"), ("P5635", "captain")):
                hits = ((await api(action="query", list="search", srsearch=f"haswbstatement:{prop}={qid}", srlimit=30))
                        .get("query") or {}).get("search") or []
                if not hits:
                    continue
                things = (await api(action="wbgetentities", ids="|".join(h["title"] for h in hits), props="labels|descriptions",
                                    languages="en|mul|is|de|fr|nb")).get("entities") or {}
                for tid, t in things.items():
                    def say(k):
                        return next(((t.get(k) or {})[x]["value"] for x in ("en", "mul", "is", "de", "fr", "nb") if x in (t.get(k) or {})), "")
                    if re.search(r"yacht|ship\b|boat|vessel|aircraft|jet\b|airplane|helicopter|\bcar\b|automobile|schooner|submarine|trawler",
                                 f"{say('descriptions')} {say('labels')}", re.I):
                        out.append(self._v(e, f"Known {rel} of", f"{say('labels')} · {say('descriptions')}",
                                           f"https://www.wikidata.org/wiki/{tid}", 0.6 if len(ids) == 1 else 0.45, note="name match"))
        await asyncio.sleep(0)
        return out
