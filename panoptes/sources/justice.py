"""Licences to practise, and what courts, prisons and watchdogs publish about named people.

Every title says which of these it is, because they are not the same: an arrest or a charge is not a conviction, a disciplinary decision is not
a crime, and a person on a list may only share the name. Dates of birth are kept wherever the register has them, since they settle that quickest."""
from __future__ import annotations

import asyncio
import csv
import re
import time
from datetime import datetime, timezone
from xml.etree import ElementTree as ET

import httpx

from panoptes.config import CACHE_DIR
from panoptes.models import Entity, Finding
from panoptes.names import other_middle, untitled
from panoptes.sources.base import API_HEADERS, Context, elsewhere, patient_get
from panoptes.sources.community import _text
from panoptes.sources.company import norm_org
from panoptes.sources.homes import NY, NYC, HomesSource, Table
from panoptes.sources.records import _not_us
from panoptes.sources.works import _Named, same_one

TX = "data.texas.gov"
LICENCES = (
    Table(TX, "7358-krk7", "Trade licence, Texas", ("business_name",), "last", what=("license_type",), place=("business_county",), extra={"licence": "license_number", "valid_until": "license_expiration_date_mmddccyy"}),
    Table(TX, "yqzs-yaft", "Horse racing licence, Texas", ("first_name", "middle_name", "last_name"), upper=True, what=("license_type", "status"), date="first_licensed",
          extra={"nickname": "nick_name"}),
    Table(TX, "pkr9-9isv", "Home inspector's licence, Texas", ("first_name", "middle_name", "last_name"), upper=True, what=("license_type", "status"), place=("county",),
          date="original_license_date", extra={"licence": "license_number"}),
    Table(NY, "cxfs-ya8e", "Lift mechanic's licence, New York State", ("first_name", "last_name"), upper=True, what=("license_type", "license_status"), date="issued_date"),
    Table(NY, "95bk-87hc", "Asbestos work certificate, New York State", ("first_name", "last_name"), upper=True, what=("endorsement_type", "certificate_status"), date="issued_date"),
    Table(NY, "bu6a-ty84", "Crane operator's certificate, New York State", ("first_name", "last_name"), upper=True, what=("class", "certificate_status"), date="issued_date"),
    Table(NY, "65tz-hymq", "Blaster's certificate, New York State", ("first_name", "last_name"), upper=True, what=("class", "certificate_status"), date="issued_date"),
    Table(NY, "h6jr-vxqt", "Mould removal licence, New York State", ("first_name", "last_name"), upper=True, what=("license_type", "license_status"), date="issued_date"),
    Table(NY, "civu-giic", "Building inspector's certificate, New York State", ("first_name", "middle_name", "last_name"), upper=True, what=("certification_type",), date="issued_on"),
    Table(NY, "c7db-kwpj", "Pesticide licence, New York State", ("first_name", "middle_name", "last_name"), upper=True, what=("applicator_type", "category_description"),
          extra={"valid_until": "expiration_date"}),
    Table(NY, "q9d5-zxbn", "Outdoor guide's licence, New York State", ("name", "last_name"), upper=True, what=("activity_type_desc", "business_name"), place=("city", "state", "zip"),
          phone="phone", extra={"valid_until": "expiration_date"}),
    Table(NY, "r9fr-48vu", "Home inspector's licence, New York State", ("first_name", "middle_initial", "last_name"), upper=True, what=("hi_business_name",),
          address=("business_street", "business_city", "business_state", "business_zip_code"), date="original_issue_date"),
    Table(NYC, "vx8i-nprf", "Passed a civil service exam, New York City", ("first_name", "mi", "last_name"), upper=True, what=("list_title_desc", "list_agency_desc"),
          date="established_date", extra={"score": "adj_fa"}),
    Table(NYC, "qu8g-sxqf", "Passed a civil service exam, New York City", ("first_name", "mi", "last_name"), upper=True, what=("list_title_desc", "list_agency_desc"),
          date="established_date", extra={"score": "adj_fa"}),
    Table(NYC, "t8hj-ruu2", "Building trade licence, New York City", ("first_name", "last_name"), upper=True, what=("license_type", "license_status", "business_name"),
          address=("business_house_number", "business_street_name", "license_business_city", "business_state", "business_zip_code"), phone="business_phone_number",
          email="business_email", extra={"licence": "license_number"}),
    Table(NYC, "pmsy-ewrc", "Police officer, New York City", ("name",), "last", upper=True, what=("rank", "command"), date="appointment_date",
          extra={"shield": "shield"}),
    Table(NYC, "2fir-qns4", "Police officer, New York City (complaints board)", ("officer_first_name", "officer_last_name"), upper=True,
          what=("current_rank", "current_command"), date="last_reported_active_date", extra={"complaints": "total_complaints", "complaints_upheld": "total_substantiated_complaints"}),
    Table("data.oregon.gov", "vhbr-cuaq", "Trade licence, Oregon", ("full_name",), upper=True, what=("lictype", "lic_status"), address=("addr1", "city", "state", "zipcode"),
          extra={"licence": "licnbr", "valid_until": "expiration_date"}),
    Table("data.wa.gov", "mcr6-ujqw", "Apprenticeship, Washington State", ("first_name", "last_name"), upper=True, what=("occupation_name", "current_status", "program_name"),
          place=("city", "state", "zip_code"), date="registration_date", extra={"employer": "employer_name"}),
    Table("data.ct.gov", "eqtn-rppv", "Estate agent's licence, Connecticut", ("name",), upper=True, what=("credential", "status", "supervising_broker"),
          address=("address", "city", "state", "zip"), latest="recordrefreshedon", date="issuedate"),
    Table("data.delaware.gov", "ngcw-h7p4", "Fire and ambulance certificate, Delaware", ("first_name", "mi", "last_name"), upper=True, what=("emt_status", "emr_status"),
          extra={"licence": "license_number", "valid_until": "emr_expiry"}),
    Table("data.lacity.org", "j4zm-9kqu", "Registered lobbyist, Los Angeles", ("lobbyist_first_name", "lobbyist_last_name"), upper=True, what=("lobbying_firm",),
          place=("lobbyist_city", "lobbyist_state"), latest="date_registered", date="date_registered"),
    Table("data.colorado.gov", "aqta-5njj", "State lobbyist, Colorado", ("lobbyistfirstname", "lobbyistmiddlename", "lobbyistlastname"), upper=True, what=("stateagency", "status"),
          address=("lobbyistaddress", "lobbyistcity", "lobbyiststate", "lobbyistzip"), phone="lobbyistphone", extra={"valid_until": "registrationenddate"}),
)
ENGINEERS = Table("www.data.act.gov.au", "piuu-cqvu", "Engineer's licence, Canberra", ("name",), upper=True, what=("license_class", "status"), date="periodstart")

JUSTICE = (
    # ---- an arrest or a booking isn't a conviction
    Table("data.kingcounty.gov", "j56h-zgnm", "Booked into jail, King County (Seattle)", ("first_name", "middle_name", "last_name"), upper=True, what=("charge", "release_reason"),
          latest="booking_date_time", date="booking_date_time", extra={"court": "court"}, note="a booking, not a conviction"),
    Table("sharefulton.fultoncountyga.gov", "3vfv-9mmr", "Held in jail, Fulton County (Atlanta)", ("name",), "last", upper=True, latest="bookingdate", date="bookingdate",
          extra={"booking": "bookingnbr"}, note="held now: many there have not been tried"),
    Table("data.montgomerycountymd.gov", "xhwt-7h2h", "Arrested, Montgomery County (Maryland)", ("first_name", "middle_name", "last_name"), upper=True, what=("offense",),
          address=("street", "city", "state"), latest="arrest_date", date="arrest_date", extra={"age": "age"}, note="an arrest, not a conviction"),
    Table("data.providenceri.gov", "vank-fyx9", "Arrested or cited, Providence", ("first_name", "last_name"), upper=True, what=("statute_desc",),
          address=("from_address", "from_city", "from_state"), latest="arrest_date", date="arrest_date", extra={"born": "year_of_birth"}, note="an arrest, not a conviction"),
    Table(TX, "ypvi-69jj", "Died in custody, Texas (prison or police)", ("first_name", "middle_name", "last_name"), upper=True, what=("agency_name",), place=("county",),
          date="death_date_and_time"),
    # ---- decisions of licensing boards
    Table("health.data.ny.gov", "ebmi-8ctw", "Doctor disciplined, New York State", ("first_name", "middle_name", "last_name"), upper=True, what=("licensetype", "webaction"),
          date="effectivedate", extra={"born": "yearofbirth", "why": "webnotes", "licence": "licensenum"}, note="a decision of the licensing board, not a conviction"),
    Table("data.delaware.gov", "dz6p-akeq", "Licence holder disciplined, Delaware", ("combined_name",), "last", upper=True, what=("profession_id", "license_type", "item_text"),
          date="disp_start", extra={"licence": "license_id_l"}, note="a decision of the licensing board, not a conviction"),
    Table("data.wa.gov", "r5ki-dmfz", "Police officer, disciplinary case in Washington State", ("officer_first_name", "officer_name"), upper=True,
          what=("employer", "case_determination", "status"), date="date_received", extra={"opened_because": "reason_for_opening_case", "case": "case"}, note="a case that was opened; the outcome is given"),
    Table(NYC, "ndq3-kuef", "Building licence holder disciplined, New York City", ("name",), "last", upper=True, what=("license_type", "disposition", "company"), date="date",
          note="a decision of the licensing board, not a conviction"),
)
# every person in a Texas prison, published anew each month under a new number
TEXAS_PRISONS = Table(TX, "wwzw-5pne", "In prison, Texas", ("name",), "last", what=("tdcj_offense",), place=("county",), date="sentence_date",
                      extra={"facility": "current_facility", "age": "age", "sentence_years": "sentence_years", "offence_date": "offense_date", "release_expected": "projected_release",
                             "case": "case_number", "prisoner_number": "tdcj_number"}, note="sentenced to prison in Texas")


class LicencesSource(HomesSource):
    name = "professional-licences"
    country = ""
    description = ("Licences, certificates and exams by name in American and Australian open data: a million Texan trade licences, builders, estate agents, "
                   "apprentices, crane drivers, guides and inspectors, civil service exams, New York police officers and lobbyists")

    def tables(self, ctx: Context) -> list[Table]:
        return ([] if _not_us(ctx) else list(LICENCES)) + ([] if elsewhere(ctx, "AU") else [ENGINEERS])


class CourtRecordsSource(HomesSource):
    name = "us-court-and-prison"
    description = ("American arrests, jail and prison by name (Seattle, Atlanta, Maryland, Providence, everybody in prison in Texas with offence and sentence), deaths in "
                   "custody, disciplined doctors, police officers and licence holders, and press releases of the Justice Department")

    def tables(self, ctx: Context) -> list[Table]:
        return [] if _not_us(ctx) else [*JUSTICE, TEXAS_PRISONS]

    async def _table(self, t, words, e, ctx):
        if t is not TEXAS_PRISONS:
            return await super()._table(t, words, e, ctx)
        from dataclasses import replace
        got = await super()._table(replace(t, id=await self._newest(ctx)), words, e, ctx)
        for f in got:
            # year 5555 and beyond is how the prisons write 'life'
            if str(f.data.get("sentence_years") or "").startswith("5555"):
                f.data["sentence_years"] = "life"
            if str(f.data.get("release_expected") or "")[:1] in "5679":
                f.data["release_expected"] = "never (life)"
            else:
                f.data["release_expected"] = str(f.data.get("release_expected") or "")[:10]
        return got

    async def _newest(self, ctx: Context) -> str:
        async with ctx.lock("texas-prisons"):
            if "texas-prisons" not in ctx.shared:
                ctx.shared["texas-prisons"] = TEXAS_PRISONS.id
                try:
                    r = await ctx.get(f"https://{TX}/api/catalog/v1", headers=API_HEADERS, timeout=20, params={
                        "q": "High Value Dataset incarcerated population offense parole", "only": "datasets", "limit": 60, "domains": TX, "search_context": TX})
                    sets = [x["resource"] for x in r.json().get("results") or [] if "tdcj_number" in (x["resource"].get("columns_field_name") or [])]
                    if sets:
                        ctx.shared["texas-prisons"] = max(sets, key=lambda x: x.get("createdAt") or "")["id"]
                except (httpx.HTTPError, ValueError, KeyError):
                    pass
        return ctx.shared["texas-prisons"]

    async def search(self, entity: Entity, ctx: Context):
        press = asyncio.ensure_future(self._press(entity, ctx))
        try:
            async for f in super().search(entity, ctx):
                yield f
            for f in await press:
                yield f
        finally:
            press.cancel()

    async def _press(self, e: Entity, ctx: Context) -> list[Finding]:
        """Announcements of the Justice Department that have the name in their title or text."""
        name = untitled(e.value)
        if _not_us(ctx) or len(name.split()) < 2:
            return []
        try:
            r = await patient_get(ctx, "https://www.justice.gov/api/v1/press_releases.json", headers=API_HEADERS, timeout=40, params={
                "parameters[title]": name.split()[-1], "pagesize": 50, "sort": "date", "direction": "DESC"})
            rows = r.json().get("results") or [] if r.status_code == 200 else []
        except (httpx.HTTPError, ValueError, AttributeError):
            return []
        out, first, last = [], re.escape(name.split()[0]), re.escape(name.split()[-1])
        for x in rows:
            title, body = _text(x.get("title") or ""), _text(x.get("body") or "")
            m = re.search(rf"\b{first}(?: [A-Z][\w.\-]*\.?){{0,2}} {last}\b", f"{title} . {body}", re.I)
            if not m or other_middle(e.value, m[0].title()):
                continue
            when = datetime.fromtimestamp(int(x["date"]), timezone.utc).strftime("%Y-%m-%d") if str(x.get("date") or "").isdigit() else ""
            at = body.lower().find(m[0].lower())
            out.append(Finding(category="record", title=f"US Justice Department announcement ({stage_of(title, body)})", value=f"{title} · {when}".strip(" ·"), url=x.get("url"), source=self.name,
                               target=e, confidence=0.42, data={"person": m[0], "date": when, "snippet": body[max(0, at - 80):at + 240] if at >= 0 else "",
                                                                "note": "the name stands in this announcement, which can be about several people: the accused, a co-defendant, a lawyer, an official or a victim"}))
        return out[:10]


STAGES = ((r"\b(sentenced|gets? \d+|years in prison)\b", "about a sentence"), (r"\b(convicted|found guilty|guilty verdict|conviction)\b", "about a conviction"),
          (r"\b(pleads?|pleaded|pled) guilty|guilty plea\b", "about a guilty plea"), (r"\b(acquitted|not guilty|charges dismissed)\b", "about an acquittal"),
          (r"\b(charged|charges|indict\w*|arraigned|complaint)\b", "about charges, not a conviction"), (r"\barrest\w*\b", "about an arrest, not a conviction"))


def stage_of(title: str, body: str = "") -> str:
    """How far a case had come when it was announced, by the title and then by the opening of the text."""
    for text in (title, body[:600]):
        for rx, word in STAGES:
            if re.search(rx, text, re.I):
                return word
    return "names them"


# ----------------------------------------------------------------------------- lists that are read whole

WEEK = 7 * 86400
LEIE_WHY = {"1128a1": "convicted of a crime against a health programme", "1128a2": "convicted of patient abuse or neglect", "1128a3": "convicted of health care fraud",
            "1128a4": "convicted of a drug felony", "1128b1": "misdemeanour conviction for health care fraud", "1128b2": "convicted of obstructing an investigation",
            "1128b3": "misdemeanour drug conviction", "1128b4": "licence revoked or suspended", "1128b5": "suspended by another health programme",
            "1128b6": "excessive or substandard care", "1128b7": "fraud or kickbacks", "1128b8": "company controlled by somebody excluded", "1128b14": "default on a student loan"}


class WatchListsSource(_Named):
    name = "watch-lists"
    kinds = ("name", "company")
    description = ("Sanctions and exclusion lists by name, without a key: the US Treasury and the UN Security Council, people barred from American health programmes "
                   "(many after a conviction), and company directors disqualified in Britain")

    async def _file(self, ctx: Context, name: str, url: str):
        """A public list, kept for a week. An old copy is better than none."""
        path = CACHE_DIR / "lists" / name
        async with ctx.lock(f"list:{name}"):
            if path.exists() and time.time() - path.stat().st_mtime < WEEK:
                return path
            try:
                ctx.log(f"{self.name}: fetching the list {name}", "debug")
                r = await ctx.get(url, headers=API_HEADERS, timeout=120)
                if r.status_code == 200 and len(r.content) > 10000:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    part = path.with_suffix(".part")
                    part.write_bytes(r.content)
                    part.replace(path)
            except (httpx.HTTPError, OSError):
                pass
        return path if path.exists() else None

    @staticmethod
    def _fits(shown: str, e: Entity) -> bool:
        return same_one(shown, e.value) if e.kind == "name" else norm_org(shown) == norm_org(e.value)

    def _quick(self, e: Entity):
        """A cheap test before the careful one: the lists have up to 80,000 lines."""
        from panoptes.names import plain
        last = plain(untitled(e.value) if e.kind == "name" else e.value).lower().split()[-1 if e.kind == "name" else 0]
        return lambda line: last in plain(line).lower()

    async def _on_treasury(self, e, ctx):
        main, more = await asyncio.gather(self._file(ctx, "ofac-sdn.csv", "https://www.treasury.gov/ofac/downloads/sdn.csv"),
                                          self._file(ctx, "ofac-alt.csv", "https://www.treasury.gov/ofac/downloads/alt.csv"))
        return await asyncio.to_thread(self._treasury, main, more, e) if main else []

    def _treasury(self, main, more, e):
        near, hits = self._quick(e), {}
        if more:
            with open(more, encoding="utf-8", errors="replace", newline="") as f:
                for row in csv.reader(x for x in f if near(x)):
                    if len(row) > 3 and self._fits(turned(row[3]), e):
                        hits[row[0].strip()] = turned(row[3])
        out = []
        with open(main, encoding="utf-8", errors="replace", newline="") as f:
            for row in csv.reader(f):
                if len(row) < 12 or not (row[0].strip() in hits or near(row[1]) and self._fits(turned(row[1]), e)):
                    continue
                row = ["" if x.strip() == "-0-" else x.strip() for x in row]
                who, notes = turned(row[1]) if row[2] == "individual" else row[1], row[11]
                born = re.search(r"DOB (?:circa )?([^;]+)", notes)
                out.append(self._f(e, "threat", "US Treasury sanctions list (name match)", " · ".join(x for x in (who, row[4], row[3]) if x),
                                   f"https://sanctionssearch.ofac.treas.gov/Details.aspx?id={row[0]}", 0.45, person=who, listed_as=hits.get(row[0]), programme=row[3],
                                   born=born[1].strip() if born else None, details=notes[:400], severity="high", note="name match: compare the date of birth"))
        return out[:10]

    async def _on_un(self, e, ctx):
        path = await self._file(ctx, "un-sanctions.xml", "https://scsanctions.un.org/resources/xml/en/consolidated.xml")
        return await asyncio.to_thread(self._un, path, e) if path else []

    def _un(self, path, e):
        out = []
        for x in ET.parse(path).getroot().iter("INDIVIDUAL" if e.kind == "name" else "ENTITY"):
            who = " ".join(v.strip() for k in ("FIRST_NAME", "SECOND_NAME", "THIRD_NAME", "FOURTH_NAME") if (v := x.findtext(k)))
            names = [who, *(a.text or "" for a in x.iter("ALIAS_NAME"))]
            if not any(n and self._fits(n, e) for n in names):
                continue
            born = next((" ".join(v for v in (d.findtext("DATE"), d.findtext("YEAR")) if v) for d in x.iter("INDIVIDUAL_DATE_OF_BIRTH")), "")
            out.append(self._f(e, "threat", "UN sanctions list (name match)", " · ".join(v for v in (who.title(), x.findtext("UN_LIST_TYPE"), x.findtext("REFERENCE_NUMBER")) if v),
                               "https://main.un.org/securitycouncil/en/content/un-sc-consolidated-list", 0.45, person=who.title(), born=born, date=x.findtext("LISTED_ON"),
                               country="; ".join(v.text or "" for n in x.iter("NATIONALITY") for v in n.iter("VALUE")), details=(x.findtext("COMMENTS1") or "")[:400],
                               severity="high", note="name match: compare the date of birth"))
        return out[:10]

    async def _on_health_exclusions(self, e, ctx):
        if _not_us(ctx):
            return []
        path = await self._file(ctx, "health-exclusions.csv", "https://oig.hhs.gov/exclusions/downloadables/UPDATED.csv")
        return await asyncio.to_thread(self._excluded, path, e) if path else []

    def _excluded(self, path, e):
        near, out = self._quick(e), []
        with open(path, encoding="utf-8", errors="replace", newline="") as f:
            for r in csv.DictReader(f):
                shown = " ".join(x for x in (r["FIRSTNAME"], r["MIDNAME"], r["LASTNAME"]) if x).title() if e.kind == "name" else r["BUSNAME"]
                if not shown or not near(shown) or not self._fits(shown, e):
                    continue

                def day(v):
                    return f"{v[:4]}-{v[4:6]}-{v[6:8]}" if re.fullmatch(r"[12]\d{7}", v or "") else None
                town = ", ".join(x for x in ((r["CITY"] or "").title(), r["STATE"]) if x)
                why = LEIE_WHY.get((r["EXCLTYPE"] or "").strip().lower(), f"section {r['EXCLTYPE']}")
                out.append(self._f(e, "record", "Excluded from US health programmes", " · ".join(x for x in (shown, why, town, day(r["EXCLDATE"])) if x),
                                   "https://exclusions.oig.hhs.gov/", 0.42, person=shown, why=why, born=day(r["DOB"]), date=day(r["EXCLDATE"]), location=town,
                                   occupation=(r["SPECIALTY"] or r["GENERAL"] or "").capitalize(), address=f"{r['ADDRESS'].title()}, {town} {r['ZIP']}" if r["ADDRESS"] else None,
                                   note="name match: compare the date of birth"))
        return out[:12]

    async def _on_disqualified(self, e, ctx):
        """Directors a British court or the government barred from running companies."""
        if elsewhere(ctx, "GB"):
            return []
        base = "https://find-and-update.company-information.service.gov.uk"
        r = await patient_get(ctx, f"{base}/search/disqualified-officers", params={"q": untitled(e.value)}, headers=API_HEADERS, timeout=25)
        if "json" not in r.headers.get("content-type", ""):
            return []
        out = []
        for x in r.json().get("items") or []:
            who = (x.get("title") or "").title()
            if who and self._fits(who, e):
                out.append(self._f(e, "record", "Disqualified company director (UK)", " · ".join(v for v in (who, x.get("description"), x.get("address_snippet")) if v),
                                   base + ((x.get("links") or {}).get("self") or ""), 0.45, person=who, born=(x.get("date_of_birth") or "")[:10], address=x.get("address_snippet"),
                                   note="name match: compare the date of birth. A ban from running companies, not a conviction"))
        return out[:12]


def turned(name: str) -> str:
    """'TESTMAN, Jane Ann' as 'Jane Ann Testman'."""
    last, comma, first = (name or "").partition(",")
    return " ".join((f"{first} {last}" if comma else name).split()).title() if comma else " ".join((name or "").split())
