"""Vehicles by number plate or chassis number (VIN), and by who they are licensed to.

Only registers that are open to everyone are read. They say what the vehicle is and where it has been inspected or
ticketed; the owner of a private car isn't public in any of them. New York's taxi licences and the American roadside
inspections do name the licence holder or the haulage company."""
from __future__ import annotations

import asyncio
import json
import re
from collections import Counter

import httpx

from panoptes.models import Entity, Finding
from panoptes.plates import COUNTRIES, plate_countries, split_plate
from panoptes.sources.base import API_HEADERS, Context, Source, elsewhere, patient_get

ISLAND = "https://island.is/api/graphql"
NYC = "https://data.cityofnewyork.us/resource"
DOT = "https://data.transportation.gov/resource"
BOROUGH = {"NY": "Manhattan", "MN": "Manhattan", "BX": "Bronx", "K": "Brooklyn", "BK": "Brooklyn", "Q": "Queens",
           "QN": "Queens", "R": "Staten Island", "ST": "Staten Island"}
COMPANY_WORDS = re.compile(r"\b(inc|llc|corp|co|ltd|lp|company|services?|leasing|rental|transport\w*|limo\w*|group|cab|taxi|"
                           r"enterprises?|trans|management|holdings?|auto|fleet)\b\.?", re.I)
TLC_PAGE = "https://data.cityofnewyork.us/Transportation/For-Hire-Vehicles-FHV-Active/8wbx-tsch"
AIR_PAGE = "https://island.is/loftfaraskra"


# what the registers write, in English (anything else is shown as it stands)
ENGLISH = {
    "sort": "black", "hvid": "white", "grå": "grey", "sølv": "silver", "rød": "red", "blå": "blue", "grøn": "green", "gul": "yellow",
    "brun": "brown", "registreret": "registered", "afmeldt": "deregistered", "privat personkørsel": "private use", "personbil": "passenger car",
    "varebil": "van", "godkendt": "passed", "ikke godkendt": "failed", "betinget godkendt": "passed on condition",
    "kan godkendes efter omsyn hos (om)synsvirksomhed": "must be re-inspected", "aktiv": "active", "ophørt": "ended",
    "zwart": "black", "wit": "white", "grijs": "grey", "rood": "red", "blauw": "blue", "groen": "green", "geel": "yellow", "bruin": "brown",
    "beige": "beige", "oranje": "orange", "personenauto": "passenger car", "bedrijfsauto": "commercial vehicle", "motorfiets": "motorcycle",
    "benzine": "petrol", "elektriciteit": "electric", "benzin": "petrol", "el": "electric", "periodieke controle": "periodic inspection",
    "svartur": "black", "hvítur": "white", "grár": "grey", "rauður": "red", "blár": "blue", "grænn": "green", "gulur": "yellow",
    "brúnn": "brown", "í lagi": "in order", "afskráð": "deregistered", "ja": "yes", "nee": "no", "logisch": "logical", "onlogisch": "illogical"}


def english(v):
    return ENGLISH.get(v.strip().lower(), v) if isinstance(v, str) else v


def iso(v) -> str | None:
    """2013-08-28T00:00:00, 20110721, 11-10-2023 (day first) and 09/18/2026 (month first), all as 2013-08-28."""
    s = str(v or "")
    if m := re.match(r"\d{4}-\d\d(?:-\d\d)?", s):
        return m.group(0)
    if m := re.match(r"(\d{4})(\d\d)(\d\d)$", s):
        return "-".join(m.groups())
    if m := re.match(r"(\d\d)-(\d\d)-(\d{4})", s):
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    if m := re.match(r"(\d\d)/(\d\d)/(\d{4})", s):
        return f"{m.group(3)}-{m.group(1)}-{m.group(2)}"
    return None


def clock(v) -> str:
    """'0735P' -> '19:35', '05:54A' -> '05:54'."""
    m = re.match(r"(\d\d):?(\d\d)([AP])", str(v or ""))
    return f"{int(m.group(1)) % 12 + (12 if m.group(3) == 'P' else 0):02d}:{m.group(2)}" if m else ""


def holder(raw: str) -> tuple[str, str]:
    """('name' or 'company', readable form) of 'TESTMAN,JANE,A' / 'ACME CAB CORP'."""
    raw = " ".join((raw or "").split()).strip(", ")
    if "," not in raw or COMPANY_WORDS.search(raw):
        return "company", raw
    last, *first = [p.strip() for p in raw.split(",") if p.strip()]
    return "name", " ".join([*first, last]).title()


async def graphql(ctx: Context, query: str, variables: dict) -> dict:
    r = await ctx.post(ISLAND, json={"query": query, "variables": variables}, headers=API_HEADERS, timeout=40)
    r.raise_for_status()
    return r.json().get("data") or {}


class _Registers(Source):
    def _v(self, e: Entity, title: str, value, url: str | None = None, conf: float = 0.9, pivots=(), cat="vehicle",
           **data) -> Finding:
        return Finding(category=cat, title=title, value=str(value)[:700], url=url, source=self.name, target=e,
                       confidence=conf, pivots=list(pivots),
                       data={k: v for k, v in data.items() if v not in (None, "", [], {})})

    def _car(self, e: Entity, country: str, bits: list, url: str | None, vin: str | None = None, plate: str | None = None,
             **data) -> Finding:
        piv = [Entity("vin", vin.upper())] if vin and len(vin) == 17 and e.kind != "vin" else []
        piv += [Entity("plate", plate)] if plate and e.kind == "vin" else []
        what = " · ".join(" ".join(str(english(b)).split()) for b in bits if b not in (None, ""))
        return self._v(e, f"Vehicle ({country})", what, url, 0.95, piv, vin=vin, plate=plate, **{k: english(x) for k, x in data.items()})

    async def _rows(self, ctx: Context, url: str, **params) -> list[dict]:
        r = await patient_get(ctx, url, params=params, headers=API_HEADERS, timeout=50)
        r.raise_for_status()
        d = r.json()
        return d if isinstance(d, list) else []

    async def _all(self, jobs: dict, entity: Entity, ctx: Context):
        """Every register at once; one that fails is named, so silence isn't taken for "no such vehicle"."""
        async def one(label, job):
            try:
                return label, await job or [], None
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
                return label, [], exc
        for i, fut in enumerate(asyncio.as_completed([one(k, j) for k, j in jobs.items()])):
            label, found, exc = await fut
            ctx.progress(self.name, entity, i + 1, len(jobs))
            if exc:
                ctx.log(f"{self.name}: {label} didn't answer ({exc.__class__.__name__})", "warning")
            for f in found:
                yield f


class VehicleRegisterSource(_Registers):
    name = "vehicle-registers"
    kinds = ("plate", "vin")
    description = ("Number plates and VINs in open vehicle registers: make, model, colour, dates and VIN (Iceland, Denmark, the "
                   "Netherlands, Israel; Norway and Britain with a free key), where and when a car was inspected with its "
                   "mileage (Denmark), parking and camera tickets by street and hour, taxi licences with the holder's name "
                   "(New York), and roadside inspections of lorries with the haulage company (United States)")

    async def search(self, entity: Entity, ctx: Context):
        jobs = {}
        if entity.kind == "vin":
            v = entity.value.upper()
            jobs = {"Iceland": self._iceland(entity, ctx, v), "Israel": self._israel(entity, ctx, {"misgeret": v}),
                    "New York taxi licences": self._tlc(entity, ctx, "vehicle_vin_number", v),
                    "US roadside inspections": self._roadside(entity, ctx, {"insp_unit_vehicle_id_number": v})}
        else:
            given, state, plate = split_plate(entity.value)
            readers = {"IS": self._iceland, "DK": self._denmark, "NL": self._netherlands, "NO": self._norway,
                       "GB": self._britain}
            for cc in [given] if given else plate_countries(plate):
                if cc in readers:
                    jobs[COUNTRIES[cc]] = readers[cc](entity, ctx, plate)
                elif cc == "IL" and plate.isdigit():
                    jobs["Israel"] = self._israel(entity, ctx, {"mispar_rechev": int(plate)})
                elif cc == "US":
                    where = {"insp_unit_license": plate, **({"insp_unit_license_state": state} if state else {})}
                    jobs["New York tickets"] = self._tickets(entity, ctx, plate, state)
                    jobs["US roadside inspections"] = self._roadside(entity, ctx, where)
                    if state in (None, "NY"):
                        jobs["New York taxi licences"] = self._tlc(entity, ctx, "dmv_license_plate_number", plate)
            if not jobs:
                ctx.log(f"vehicle-registers: '{entity.value}' doesn't have the shape of a plate from a country with an open "
                        "register; if you know the country, write it first (DK:AB12345)", "warning")
                return
        async for f in self._all(jobs, entity, ctx):
            yield f

    async def _iceland(self, e, ctx, value):
        d = (await graphql(ctx, "query($i:GetPublicVehicleSearchInput!){publicVehicleSearch(input:$i){permno regno vin make "
                           "vehicleCommercialName color newRegDate firstRegDate vehicleStatus nextVehicleMainInspection co2 "
                           "mass massLaden typeNumber}}", {"i": {"search": value}})).get("publicVehicleSearch") or {}
        if not d.get("make") and not d.get("vin"):
            return []
        first = iso(d.get("firstRegDate")) or iso(d.get("newRegDate"))
        return [self._car(e, "Iceland", [f"{d.get('make') or ''} {d.get('vehicleCommercialName') or ''}", d.get("color"),
                                         f"first registered {first}" if first else None, d.get("vehicleStatus")],
                          "https://island.is/uppfletting-i-okutaekjaskra", d.get("vin"), f"IS:{d.get('regno') or d.get('permno')}",
                          permanent_number=d.get("permno"), next_inspection=iso(d.get("nextVehicleMainInspection")),
                          registered_in_iceland=iso(d.get("newRegDate")), co2=d.get("co2"), weight_kg=d.get("mass"),
                          weight_laden_kg=d.get("massLaden"), type_number=d.get("typeNumber"))]

    async def _denmark(self, e, ctx, plate):
        r = await patient_get(ctx, f"https://www.tjekbil.dk/api/v3/dmr/regnr/{plate}", headers=API_HEADERS, timeout=40)
        if r.status_code == 404:
            return []
        r.raise_for_status()
        d = r.json()
        b, x = d.get("basic") or {}, d.get("extended") or {}
        if not b.get("maerkeTypeNavn"):
            return []
        url = f"https://www.tjekbil.dk/nummerplade/{plate}/overblik"
        out = [self._car(e, "Denmark", [f"{b['maerkeTypeNavn']} {b.get('modelTypeNavn') or ''} {b.get('variantTypeNavn') or ''}",
                                        b.get("modelAar"), b.get("farveTypeNavn"), b.get("drivkraftTypeNavn"), b.get("status")],
                         url, b.get("stelNr"), f"DK:{b.get('regNr') or plate}",
                         first_registered=iso(b.get("foersteRegistreringDato")), type=b.get("koeretoejArtNavn"),
                         use=b.get("koeretoejAnvendelseNavn"), leased="yes" if b.get("bilLeaset") else None,
                         horsepower=b.get("motorHestekraefter"), engine=b.get("motorMaerkning"), doors=b.get("antalDoere"),
                         equipment=b.get("koeretoejUdstyrSamling"))]
        ins = x.get("insurance") or {}
        if ins.get("selskab"):
            past = ins.get("historik") or []
            changed = len({h.get("selskab") for h in past}) > 1
            out.append(self._v(e, "Insured with", f"{ins['selskab']} ({english(ins.get('status'))}, since {iso(ins.get('oprettet'))})",
                               url, 0.9, history=[f"{iso(h.get('oprettet'))}: {h.get('selskab')} ({english(h.get('status'))})" for h in past],
                               note="a new insurer can mean a new owner" if changed else None))
        debts = (d.get("debtData") or {}).get("laaneDokumenter") or []
        if debts:
            out.append(self._v(e, "Loan secured on the vehicle", f"{len(debts)} registered", url, 0.85,
                               details=json.dumps(debts, ensure_ascii=False)[:1500]))
        for s in (d.get("inspectionData") or {}).get("rapporter") or []:
            at = s.get("coordinates") or []
            km = f"{s['kmstand']:,} km" if isinstance(s.get("kmstand"), int) else None
            out.append(self._v(e, "Seen at an inspection (Denmark)", " · ".join(str(p) for p in (
                iso(s.get("synsdato")), s.get("adresse"), s.get("firma"), km, english(s.get("synsresultat"))) if p), url, 0.95,
                date=iso(s.get("synsdato")), odometer_km=s.get("kmstand"), type=s.get("kategori"),
                faults=[f.get("description") for f in s.get("fejl") or [] if f.get("description")],
                lat=at[0] if len(at) == 2 else None, lon=at[1] if len(at) == 2 else None))
        return out

    async def _netherlands(self, e, ctx, plate):
        base = "https://opendata.rdw.nl/resource"
        rows = await self._rows(ctx, f"{base}/m9d7-ebf2.json", kenteken=plate)
        if not rows:
            return []
        d = rows[0]
        more = await asyncio.gather(self._rows(ctx, f"{base}/8ys7-d773.json", kenteken=plate),
                                    self._rows(ctx, f"{base}/sgfe-77wx.json", kenteken=plate), return_exceptions=True)
        fuel, seen = [x if isinstance(x, list) else [] for x in more]
        url = f"https://ovi.rdw.nl/default.aspx?kenteken={plate}"
        make = d.get("merk") or ""
        first = iso(d.get("datum_eerste_toelating"))
        out = [self._car(e, "Netherlands", [
            make, (d.get("handelsbenaming") or "").removeprefix(make), (d.get("eerste_kleur") or "").capitalize(),
            d.get("voertuigsoort"), " / ".join(english(f["brandstof_omschrijving"]) for f in fuel if f.get("brandstof_omschrijving")),
            f"first registered {first}" if first else None], url, None, f"NL:{plate}",
            inspection_valid_until=iso(d.get("vervaldatum_apk")), insured=d.get("wam_verzekerd"),
            exported=d.get("export_indicator"), taxi=d.get("taxi_indicator"), list_price_eur=d.get("catalogusprijs"),
            seats=d.get("aantal_zitplaatsen"), odometer_verdict=d.get("tellerstandoordeel"),
            first_registered_in_nl=iso(d.get("datum_eerste_tenaamstelling_in_nederland")))]
        since = iso(d.get("datum_tenaamstelling"))
        if since:
            out.append(self._v(e, "With its current owner since", since, url, 0.95,
                               note="the register doesn't publish who the owner is"))
        for s in sorted(seen, key=lambda s: str(s.get("meld_datum_door_keuringsinstantie")), reverse=True):
            day = iso(s.get("meld_datum_door_keuringsinstantie"))
            out.append(self._v(e, "Inspected (Netherlands)", f"{day} · {english(s.get('soort_melding_ki_omschrijving')) or ''}", url, 0.9,
                               date=day, valid_until=iso(s.get("vervaldatum_keuring"))))
        return out

    async def _israel(self, e, ctx, where):
        r = await patient_get(ctx, "https://data.gov.il/api/3/action/datastore_search", headers=API_HEADERS, timeout=40,
                              params={"resource_id": "053cea08-09bc-40ec-8f7a-156f0677aff3", "filters": json.dumps(where)})
        r.raise_for_status()
        return [self._car(e, "Israel", [d.get("tozeret_nm"), d.get("kinuy_mishari"), d.get("shnat_yitzur"), d.get("tzeva_rechev"),
                                        d.get("sug_delek_nm")], "https://data.gov.il/dataset/private-and-commercial-vehicles",
                          d.get("misgeret"), f"IL:{d.get('mispar_rechev')}", on_the_road_since=d.get("moed_aliya_lakvish"),
                          last_test=iso(d.get("mivchan_acharon_dt")), licence_valid_until=iso(d.get("tokef_dt")),
                          ownership=d.get("baalut")) for d in (r.json().get("result") or {}).get("records") or []]

    async def _norway(self, e, ctx, plate):
        key = ctx.config.get("vegvesen_api_key")
        if not key:
            ctx.log("vehicle-registers: Norway's register needs a free key (Settings > vegvesen_api_key)")
            return []
        r = await ctx.get("https://akfell-datautlevering.atlas.vegvesen.no/enkeltoppslag/kjoretoydata", timeout=30,
                          params={"kjennemerke": plate}, headers={**API_HEADERS, "SVV-Authorization": f"Apikey {key}"})
        out = []
        for d in (r.json().get("kjoretoydataListe") or []) if r.status_code == 200 else []:
            tech = ((d.get("godkjenning") or {}).get("tekniskGodkjenning") or {}).get("tekniskeData") or {}
            gen = tech.get("generelt") or {}
            make = (gen.get("merke") or [{}])[0].get("merke")
            colour = ((tech.get("karosseriOgLasteplan") or {}).get("rFarge") or [{}])[0].get("kodeNavn")
            first = iso((d.get("forstegangsregistrering") or {}).get("registrertForstegangNorgeDato"))
            out.append(self._car(e, "Norway", [make, (gen.get("handelsbetegnelse") or [None])[0], colour,
                                               f"first registered {first}" if first else None],
                                 "https://www.vegvesen.no/kjoretoy/kjop-og-salg/kjoretoyopplysninger/sjekk-kjoretoyopplysninger/"
                                 f"?registreringsnummer={plate}", (d.get("kjoretoyId") or {}).get("understellsnummer"),
                                 f"NO:{plate}", next_inspection=iso((d.get("periodiskKjoretoyKontroll") or {}).get("kontrollfrist"))))
        return out

    async def _britain(self, e, ctx, plate):
        key = ctx.config.get("dvla_api_key")
        if not key:
            ctx.log("vehicle-registers: Britain's register needs a free key (Settings > dvla_api_key)")
            return []
        r = await ctx.post("https://driver-vehicle-licensing.api.gov.uk/vehicle-enquiry/v1/vehicles", timeout=30,
                           json={"registrationNumber": plate}, headers={**API_HEADERS, "x-api-key": key})
        d = r.json() if r.status_code == 200 else {}
        if not d.get("make"):
            return []
        return [self._car(e, "Great Britain", [d["make"], d.get("yearOfManufacture"), (d.get("colour") or "").capitalize(),
                                               d.get("fuelType")], "https://vehicleenquiry.service.gov.uk/", None, f"GB:{plate}",
                          tax=d.get("taxStatus"), tax_due=d.get("taxDueDate"), mot=d.get("motStatus"),
                          mot_expires=d.get("motExpiryDate"), first_registered=d.get("monthOfFirstRegistration"),
                          logbook_last_issued=d.get("dateOfLastV5CIssued"), engine_cc=d.get("engineCapacity"))]

    async def _tickets(self, e, ctx, plate, state):
        money, street = await asyncio.gather(
            self._rows(ctx, f"{NYC}/nc67-uf89.json", plate=plate, **{"$limit": 1000}, **({"state": state} if state else {})),
            self._rows(ctx, f"{NYC}/pvqr-7yc4.json", plate_id=plate, **{"$limit": 1000},
                       **({"registration_state": state} if state else {})))
        fines, spots = ({r.get("summons_number"): r for r in rows} for rows in (money, street))
        merged = []
        for num in fines.keys() | spots.keys():
            m, s = fines.get(num) or {}, spots.get(num) or {}
            merged.append((iso(m.get("issue_date")) or iso(s.get("issue_date")) or "",
                           clock(m.get("violation_time") or s.get("violation_time")),
                           m.get("state") or s.get("registration_state") or "?", str(num), m, s))
        merged.sort(key=lambda t: t[:4], reverse=True)
        borough = lambda m, s: BOROUGH.get(m.get("county") or s.get("violation_county") or "", "")
        url = "https://data.cityofnewyork.us/City-Government/Open-Parking-and-Camera-Violations/nc67-uf89"
        out = []
        for st in dict.fromkeys(t[2] for t in merged):           # the same plate from another state is another car
            mine = [t for t in merged if t[2] == st]
            where = Counter(b for t in mine if (b := borough(t[4], t[5])))
            hours = Counter(t[1][:2] for t in mine if t[1])
            days = [t[0] for t in mine if t[0]]
            car = next((t[5] for t in mine if t[5].get("vehicle_make")), {})
            out.append(self._v(e, f"Tickets in New York City (plate from {st})",
                               f"{len(mine)} ticket{'s' * (len(mine) != 1)}" + (f", {min(days)} to {max(days)}" if days else "")
                               + (f", mostly in {where.most_common(1)[0][0]}" if where else ""), url, 0.9,
                               by_borough=dict(where.most_common()), by_hour={f"{h}:00": n for h, n in hours.most_common(8)},
                               vehicle=" ".join(str(car[k]) for k in ("vehicle_make", "vehicle_body_type", "vehicle_color",
                                                                      "vehicle_year") if car.get(k))))
        for day, at, st, num, m, s in merged[:150]:
            place = " ".join(str(s[k]) for k in ("house_number", "street_name") if s.get(k))
            out.append(self._v(e, f"Seen in New York City (plate from {st})", " · ".join(x for x in (
                f"{day or 'fiscal year ' + str(s.get('fiscal_year') or '?')} {at}".strip(), ", ".join(x for x in (place, borough(m, s)) if x), (m.get("violation") or "").capitalize())
                if x), url, 0.9, date=day, summons=num, fine_usd=m.get("fine_amount"), unpaid_usd=m.get("amount_due"),
                agency=m.get("issuing_agency"), picture=(m.get("summons_image") or {}).get("url")))
        return out

    async def _tlc(self, e, ctx, field, value):
        out = []
        for table, what in (("8wbx-tsch", "for-hire vehicle"), ("rhe8-mgbb", "yellow cab")):
            for d in await self._rows(ctx, f"{NYC}/{table}.json", **{field: value, "$limit": 20}):
                out += licence(self, e, d, what)
        return out

    async def _roadside(self, e, ctx, where):
        units = await self._rows(ctx, f"{DOT}/wt8s-2hbx.json", **where, **{"$limit": 200, "$order": "inspection_id DESC"})
        by_id = {u["inspection_id"]: u for u in units if u.get("inspection_id")}
        rows, ids = [], list(by_id)
        for i in range(0, len(ids), 50):
            some = ",".join(f"'{x}'" for x in ids[i:i + 50])
            rows += await self._rows(ctx, f"{DOT}/fx4q-ay7w.json", **{"$where": f"inspection_id in({some})", "$limit": 100})
        out = []
        for d in sorted(rows, key=lambda d: str(d.get("insp_date")), reverse=True):
            u = by_id.get(d.get("inspection_id")) or {}
            carrier = (d.get("insp_carrier_name") or "").strip()
            base = ", ".join(str(d[k]) for k in ("insp_carrier_city", "insp_carrier_state") if d.get(k))
            vin = u.get("insp_unit_vehicle_id_number") or ""
            piv = [Entity("company", carrier.title())] if carrier else []
            piv += [Entity("vin", vin)] if len(vin) == 17 and e.kind == "plate" else []
            t = str(d.get("insp_start_time") or "").zfill(4)
            spot, st = (d.get("location_desc") or "").strip(), d.get("report_state") or ""
            out.append(self._v(e, f"Seen at a roadside inspection (plate from {u.get('insp_unit_license_state') or '?'})", " · ".join(x for x in (
                f"{iso(d.get('insp_date'))} {t[:2]}:{t[2:]}", spot if re.search(rf"\b{st}$", spot) else f"{spot} {st}".strip(),
                f"driven for {carrier}" + (f" ({base})" if base else "") if carrier else "") if x),
                "https://data.transportation.gov/d/fx4q-ay7w", 0.9, piv, date=iso(d.get("insp_date")), make=u.get("insp_unit_make"),
                plate=f"{u.get('insp_unit_license')} ({u.get('insp_unit_license_state')})", vin=vin,
                usdot_number=d.get("dot_number"), violations=d.get("viol_total"), report=d.get("report_number")))
        return out


def licence(src: _Registers, e: Entity, d: dict, what: str, conf: float = 0.9, named: bool = False) -> list[Finding]:
    """A New York taxi or for-hire licence: the vehicle, the licence holder and the base it works for."""
    kind, who = holder(d.get("name") or "")
    vin, plate = d.get("vehicle_vin_number"), d.get("dmv_license_plate_number")
    piv = [Entity("vin", vin)] if vin and len(vin) == 17 and e.kind != "vin" else []
    piv += [Entity("plate", f"US-NY:{plate}")] if plate and e.kind != "plate" else []
    year = d.get("vehicle_year") or d.get("model_year")
    out = [src._v(e, f"Licensed {what} (New York)", " · ".join(x for x in (
        f"plate {plate}", f"model year {year}" if year else "", f"licensed to {who}", d.get("base_name")) if x), TLC_PAGE, conf, piv,
        vin=vin, licence=d.get("vehicle_license_number") or d.get("license_number"), expires=iso(d.get("expiration_date")),
        base=d.get("base_name"), base_phone=d.get("base_telephone_number"), base_address=d.get("base_address"),
        note="name match" if named else None)]
    if who and not named:
        out.append(src._v(e, "Licence holder (New York)", who, TLC_PAGE, conf, [Entity(kind, who)],
                          cat="company" if kind == "company" else "person"))
    return out


class OwnedVehiclesSource(_Registers):
    name = "owned-vehicles"
    kinds = ("name", "company")
    description = ("Aircraft and vehicles in the name of a person or company: the aircraft registers of Iceland, Canada, "
                   "Australia and Sweden (owners with address), lorries and haulage businesses in the US carrier census "
                   "(address, phone, email, size of fleet), and taxi and for-hire licences and drivers (New York, Chicago)")

    async def search(self, entity: Entity, ctx: Context):
        if len(entity.value) < 4 or (entity.kind == "name" and len(entity.value.split()) < 2):
            return
        jobs = {}
        if not elsewhere(ctx, "IS"):
            jobs["Iceland's aircraft register"] = self._aircraft(entity, ctx)
        if not elsewhere(ctx, "US"):
            jobs["New York taxi licences"] = self._taxis(entity, ctx)
            jobs["US carrier census"] = self._carriers(entity, ctx)
            if entity.kind == "name":
                jobs["licensed drivers"] = self._drivers(entity, ctx)
        from panoptes.bulk import FILES
        for cc, (label, *_) in FILES.items():
            if not elsewhere(ctx, cc):
                jobs[label] = self._register(entity, ctx, cc)
        async for f in self._all(jobs, entity, ctx):
            yield f

    async def _aircraft(self, e, ctx):
        from panoptes.sources.flights import icelandic
        from panoptes.sources.works import same_one
        person = e.kind == "name"
        # the register matches the text as it stands, so a left-out middle name is only found through the last name
        asked = [e.value] + ([e.value.split()[-1]] if person else [])
        out, seen = [], set()
        for term in asked:
            for a in await icelandic(ctx, term):
                reg = a.get("identifiers")
                people = [o for o in [*(a.get("owners") or []), a.get("operator") or {}] if o.get("name")]
                owner = next((o for o in people if (same_one(o["name"], e.value) if person
                                                    else o["name"].lower().startswith(e.value.lower()))), None)
                if not owner or reg in seen:
                    continue
                seen.add(reg)
                where = ", ".join(str(owner[k]) for k in ("address", "postcode", "city") if owner.get(k))
                others = [n for n in dict.fromkeys(o["name"] for o in people) if n != owner["name"]]
                note = "name match" if person else None
                out.append(self._v(e, "Aircraft owned (Iceland)", " · ".join(str(x) for x in (
                    reg, a.get("type"), a.get("productionYear")) if x), AIR_PAGE, 0.6 if person else 0.85,
                    [Entity("aircraft", reg)], owner=owner["name"], owner_address=where, co_owners=others, note=note))
                if where and person:
                    out.append(self._v(e, "Address (aircraft register)", where, AIR_PAGE, 0.5, cat="address",
                                       owner=owner["name"], note=note))
        return out

    async def _taxis(self, e, ctx):
        from panoptes.sources.works import same_one
        person = e.kind == "name"
        words = [re.sub(r"[^A-Z\-]", "", w) for w in e.value.upper().split()]
        like = f"{words[-1]},%{words[0]}%" if person else re.sub(r"[^A-Z0-9 .&\-]", "", e.value.upper()) + "%"
        out = []
        for table, what in (("8wbx-tsch", "for-hire vehicle"), ("rhe8-mgbb", "yellow cab")):
            for d in await self._rows(ctx, f"{NYC}/{table}.json", **{"$where": f"upper(name) like '{like}'", "$limit": 100}):
                kind, who = holder(d.get("name") or "")
                if not person or (kind == "name" and same_one(who, e.value)):
                    out += licence(self, e, d, what, 0.4 if person else 0.7, named=True)
        return out

    async def _register(self, e, ctx, cc):
        """A register published whole: every aircraft whose owner has this name."""
        from panoptes.bulk import register
        from panoptes.sources.works import _fold, same_one
        person, out = e.kind == "name", []
        want = _fold(e.value)
        for a in await register(ctx, cc):
            owner = a["owner"]
            if not (same_one(owner, e.value) and not COMPANY_WORDS.search(owner) if person else _fold(owner).startswith(want)):
                continue
            place = {"CA": "Canada", "AU": "Australia", "SE": "Sweden"}[cc]
            gone = a.get("ended")
            out.append(self._v(e, f"Aircraft {'formerly ' if gone else ''}owned ({place})", " · ".join(str(x) for x in (
                a["reg"], a.get("type"), a.get("built")) if x), None, 0.5 if person else 0.75, [Entity("aircraft", a["reg"])],
                owner=owner, owner_address=a.get("address"), serial=a.get("serial"), role=a.get("role"), since=a.get("since"),
                deregistered=gone, note="name match" if person else None))
            if a.get("address") and person and not gone:
                out.append(self._v(e, f"Address (aircraft register, {place})", a["address"], None, 0.4, cat="address", owner=owner,
                                   note="name match"))
        return out[:60]

    async def _carriers(self, e, ctx):
        """Everybody who runs a commercial vehicle in the US is in the census, the one-lorry owner-driver included."""
        from panoptes.sources.works import same_one
        person = e.kind == "name"
        words = [re.sub(r"[^A-Z0-9&\-]", "", w) for w in e.value.upper().split()]
        where = (" or ".join(f"{c} like '{words[0]} {m}{words[-1]}'" for c in ("legal_name", "company_officer_1", "company_officer_2")
                             for m in ("", "% ")) if person else f"legal_name like '{' '.join(words)}%'")
        out = []
        for d in await self._rows(ctx, f"{DOT}/az4n-8mr2.json", **{"$where": where, "$limit": 40}):
            names = [d.get(k) or "" for k in ("legal_name", "company_officer_1", "company_officer_2")]
            if person and not any(same_one(n, e.value) for n in names):
                continue
            def count(k, one, many):
                n = int(d.get(k) or 0)
                return f"{n} {one if n == 1 else many}" if n else ""
            addr = ", ".join(str(d[k]).title() if k != "phy_state" else d[k] for k in ("phy_street", "phy_city", "phy_state", "phy_zip") if d.get(k))
            url = f"https://safer.fmcsa.dot.gov/query.asp?searchtype=ANY&query_type=queryCarrierSnapshot&query_param=USDOT&query_string={d.get('dot_number')}"
            note = "name match" if person else None
            conf = 0.45 if person else 0.7
            biz = d.get("dba_name") or d.get("legal_name") or ""
            out.append(self._v(e, "Commercial vehicles (US carrier census)", " · ".join(x for x in (
                biz.title(), count("truck_units", "truck", "trucks"), count("bus_units", "bus", "buses"),
                count("total_drivers", "driver", "drivers"), addr, "inactive" if d.get("status_code") == "I" else "") if x), url, conf,
                [Entity("company", biz.title())] if COMPANY_WORDS.search(biz) else [], usdot_number=d.get("dot_number"), officers=[n.title() for n in names[1:] if n],
                since=iso(d.get("add_date")), updated=iso(d.get("mcs150_date")), note=note))
            if addr:
                out.append(self._v(e, "Address (US carrier census)", addr, url, conf - 0.05, cat="address", note=note, owner=names[0].title()))
            for k in ("phone", "cell_phone"):
                n = re.sub(r"\D", "", str(d.get(k) or ""))
                if len(n) == 10:
                    ph = f"+1 {n[:3]}-{n[3:6]}-{n[6:]}"
                    out.append(self._v(e, "Phone (US carrier census)", ph, url, conf - 0.05, [Entity("phone", ph)], cat="phone", note=note, owner=names[0].title()))
            if "@" in str(d.get("email_address")):
                mail = d["email_address"].lower()
                out.append(self._v(e, "Email (US carrier census)", mail, url, conf - 0.05, [Entity("email", mail)], cat="email", note=note, owner=names[0].title()))
        return out

    async def _drivers(self, e, ctx):
        from panoptes.sources.works import same_one
        words = [re.sub(r"[^A-Z\-]", "", w) for w in e.value.upper().split()]
        out = []
        for d in await self._rows(ctx, f"{NYC}/xjfq-wh2d.json", **{"$where": f"upper(name) like '{words[-1]},{words[0]}%'", "$limit": 20}):
            who = holder(d.get("name") or "")[1]
            if same_one(who, e.value):
                out.append(self._v(e, "Licensed driver (New York taxis and cars for hire)", f"{who} · licence {d.get('license_number')}",
                                   "https://data.cityofnewyork.us/d/xjfq-wh2d", 0.4, cat="record", expires=iso(d.get("expiration_date")), note="name match"))
        for d in await self._rows(ctx, "https://data.cityofchicago.org/resource/97wa-y6ff.json",
                                  **{"$where": f"upper(name) like '{words[-1]}, {words[0]}%'", "$limit": 20}):
            who = holder(d.get("name") or "")[1]
            if same_one(who, e.value):
                out.append(self._v(e, "Licensed driver (Chicago)", f"{who} · {(d.get('driver_type') or '').lower()} · {(d.get('city') or '').title()}, {d.get('state') or ''}",
                                   "https://data.cityofchicago.org/d/97wa-y6ff", 0.4, cat="record", status=(d.get("status") or "").lower(), note="name match"))
        return out
