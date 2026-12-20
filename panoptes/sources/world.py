"""Open national registers outside Europe and the United States, by name: who holds a licence, runs a company or a charity, stood for
election or was banned from a trade. Iceland, the Nordic countries and the rest of Europe have their own modules.

Registers on CKAN portals (Israel, Australia, Singapore, British Columbia, Ireland) are one line each in REGISTERS; the others have a reader
of their own. A name match is a lead, and a register is left alone when the subject is known to live elsewhere."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from panoptes.models import Entity, Finding
from panoptes.names import is_quoted, not_the_quoted, other_middle
from panoptes.sources.base import API_HEADERS, Context, elsewhere, patient_get
from panoptes.sources.community import _text
from panoptes.sources.company import norm_org
from panoptes.sources.works import _fold, _Named, same_person

COUNTRIES = {"IL": "Israel", "AU": "Australia", "NZ": "New Zealand", "SG": "Singapore", "TW": "Taiwan", "IN": "India", "JP": "Japan", "BR": "Brazil",
             "CA": "Canada", "IE": "Ireland", "US": "United States", "HK": "Hong Kong"}
CKAN = {"IL": "https://data.gov.il/api/3/action/datastore_search", "AU": "https://data.gov.au/data/api/3/action/datastore_search",
        "SG": "https://data.gov.sg/api/action/datastore_search", "CA": "https://catalogue.data.gov.bc.ca/api/3/action/datastore_search",
        "IE": "https://data.gov.ie/api/3/action/datastore_search", "AU-QLD": "https://www.data.qld.gov.au/api/3/action/datastore_search",
        "CA-ON": "https://data.ontario.ca/api/3/action/datastore_search",
        "AU-NSW": "https://data.nsw.gov.au/data/api/3/action/datastore_search"}
PAGE = {"AU-NSW": "https://data.nsw.gov.au/data/dataset?q=", "IL": "https://data.gov.il/dataset?q=", "AU": "https://data.gov.au/search?q=", "SG": "https://data.gov.sg/datasets/", "IE": "https://data.gov.ie/dataset?q=",
        "CA": "https://catalogue.data.gov.bc.ca/dataset?q=", "AU-QLD": "https://www.data.qld.gov.au/dataset?q=", "CA-ON": "https://data.ontario.ca/dataset?q="}


@dataclass(frozen=True)
class Register:
    cc: str                                     # the portal: a country, or a country and a state
    id: str
    title: str
    name: tuple[str, ...]                       # given name first, or one column with the whole name
    what: tuple[str, ...] = ()
    place: tuple[str, ...] = ()
    date: str = ""
    extra: tuple[tuple[str, str], ...] = ()
    note: str = ""
    old: bool = False                           # an archive: hardly ever the person searched for, often an ancestor


REGISTERS = (
    Register("IL", "7e86def9-0899-45f4-8942-d6fe38482b1a", "Accountant, Israel", ("שם פרטי", "שם משפחה"), ("סטטוס",), ("ישוב",), "תאריך קבלת רישיון",
             (("licence", "מספר רישיון"),)),
    Register("IL", "a0f56034-88db-4132-8803-854bcdb01ca1", "Estate agent, Israel", ("שם המתווך",), (), ("עיר מגורים",), "", (("licence", "מס רשיון"),)),
    Register("IL", "3ead5fae-3513-46f8-a458-959ea3e035ae", "Notary, Israel", ("שם",), ("שפות",), ("ישוב",), "", (("licence", "מספר תיק רשיון"),)),
    Register("IL", "14339de6-278c-49ed-a6c1-307044aaee3f", "Veterinary surgeon, Israel", ("שם_פרטי", "שם_משפחה"), ("מומחיות_1",), (), "תאריך_רשיון",
             (("licence", "מספר_רשיון"),)),
    Register("IL", "6bf142d3-3fcc-45e9-8637-abcf3fc52c1a", "Environmental certificate, Israel", ("first_name", "family_name"), (), (), "received_date",
             (("licence", "certified_number"),)),
    Register("IL", "7a0727d5-17cf-4457-a5e2-ff6e07234347", "Diamond dealer, Israel", ("diamond_dealer_name",), ("license_type", "status")),
    Register("AU", "91d80440-5787-46fc-99de-0c1d93e6cc9f", "Financial adviser, Australia", ("ADV_NAME",), ("ADV_ROLE_STATUS", "LICENCE_NAME"),
             ("ADV_ADD_LOCAL", "ADV_ADD_STATE"), "ADV_START_DT", (("until", "ADV_END_DT"), ("first_advice", "ADV_FIRST_PROVIDED_ADVICE"))),
    Register("AU", "5515dfcc-5266-44df-950d-7e359a83d514", "Financial services representative, Australia", ("AFS_REP_NAME",), ("AFS_REP_STATUS", "AFS_REP_APPOINTED_BY"),
             ("AFS_REP_ADD_LOCAL", "AFS_REP_ADD_STATE", "AFS_REP_ADD_PCODE"), "AFS_REP_START_DT", (("until", "AFS_REP_END_DT"),)),
    Register("AU", "c0129755-efab-4850-b73d-810c71a4bfd6", "Credit representative, Australia", ("CRED_REP_NAME",), (),
             ("CRED_REP_LOCALITY", "CRED_REP_STATE", "CRED_REP_PCODE"), "CRED_REP_START_DT", (("until", "CRED_REP_END_DT"),)),
    Register("AU", "741da9e3-7e0c-458e-830c-c518698e1788", "Banned or disqualified, Australia", ("BD_PER_NAME",), ("BD_PER_TYPE", "BD_PER_COMMENTS"),
             ("BD_PER_ADD_LOCAL", "BD_PER_ADD_STATE", "BD_PER_ADD_COUNTRY"), "BD_PER_START_DT", (("until", "BD_PER_END_DT"),),
             "a ban from a trade or from running companies, not a criminal conviction"),
    Register("AU", "13b12e77-8fda-42ca-aa43-23715036836b", "Pension fund auditor, Australia", ("SMSF_NAME",), ("SMSF_STATUS", "SMSF_CAPACITY_FIRM_NAME"),
             ("SMSF_LOCALITY", "SMSF_STATE", "SMSF_POST_CODE"), "SMSF_REG_DT"),
    Register("AU", "5035eaaf-3485-425f-a387-29ea30d2dfa2", "Auditor, Australia", ("REG_AUD_NAME",), (), ("REG_AUD_ADD_LOCAL", "REG_AUD_ADD_STATE"), "REG_AUD_START_DT"),
    Register("SG", "d_07c63be0f37e6e59c07a4ddc2fd87fcb", "Estate agent, Singapore", ("salesperson_name",), ("estate_agent_name",), (), "registration_start_date",
             (("licence", "registration_no"), ("until", "registration_end_date"))),
    Register("CA", "692a112f-628d-40e9-9070-10b532e48d14", "Public employee, British Columbia", ("Name",), ("Position Title",), (), "", (("pay_cad", "Amount"),)),
    Register("CA-ON", "23172a73-7b85-49bd-9064-d600d2b21d37", "Public employee, Ontario", ("First Name", "Last Name"), ("Job Title", "Employer"), (), "Calendar Year",
             (("pay_cad", "Salary Paid"), ("sector", "Sector"))),
    Register("CA-ON", "5ae5fd45-b482-4f65-be9f-f5f0e113db26", "Public employee, Ontario", ("First Name", "Last Name"), ("Job Title", "Employer"), (), "Calendar Year",
             (("pay_cad", "Salary Paid"), ("sector", "Sector"))),
    Register("AU-QLD", "25608781-b28c-44f8-8545-0ab18d84082f", "Building licence, Queensland", ("Licensee Name",), ("Licence Class Type", "Licence Grade"),
             ("Licensee Business Address",), "", (("licence", "Licence Number"),)),
    Register("AU-QLD", "6b17df01-f939-4639-99b1-16bc4ed468a6", "Building licence suspended, Queensland", ("Licensee Name",), ("Licence Class Type",), (), "Status Date",
             (("licence", "Licence Number"),)),
    Register("AU-QLD", "cf1a4b7a-f9e0-448f-83d1-6379e1ce71a2", "Building licence cancelled, Queensland", ("Licensee Name",), ("Licence Class Type",), (), "Status Date",
             (("licence", "Licence Number"),)),
    Register("AU-QLD", "aa0c1fd9-297a-44e1-b032-adc563d3b646", "Died in Brisbane Hospital, 1933-1963", ("Given names", "Last name"), ("Notes",), (), "Date of death",
             (("age", "Age"),), old=True),
    Register("AU-QLD", "d11e06e9-6fb3-40e4-9a56-d3dcc6c11b68", "Claimed a pension, Queensland 1908-1909", ("Given Names", "LAST NAME"), ("Notes",), (), "Date",
             (("age", "Age"),), old=True),
    Register("AU-QLD", "92549282-330f-49ea-bf20-4ecef54e7ec2", "Arrived in Queensland, 1882-1938", ("Given names", "Last name"), ("Ship", "Notes"), (), "Date of arrival",
             old=True),
    Register("IE", "624c9044-c4f2-4c85-a4e4-e166d915b789", "Liquor licence, Ireland", ("Licensee Name",), ("Description", "Trading Name"),
             ("Address 1", "Address 2", "Address 3", "County"), "", (("licence", "Licence Ref"),)),
    Register("AU-QLD", "89c60504-76f5-4a71-98e6-9179c87b1a91", "Teacher, Queensland archives", ("Given names", "LAST Name"), ("Notes",), (), "Start Year",
             (("until", "End Year"),), old=True),
    Register("AU-QLD", "a4be3485-fade-4b7a-b55c-77351449c979", "Pharmacy apprentice, Queensland archives", ("Given names", "Last name"), ("Type", "Notes"), ("Locality",), "Date",
             old=True),
    Register("AU-QLD", "a4d24e21-3105-403c-91b5-6d6f9ee6c4bb", "Nursing examination, Queensland archives", ("Given names", "Last name"), ("Type", "Notes"), ("District",), "Date",
             (("age", "Age"),), old=True),
    Register("AU-QLD", "f79328f8-faa0-4465-8e9d-b9a65f3ab386", "Convict transported to Moreton Bay, Queensland archives", ("Given Names", "LAST Name"), ("Ship", "Notes"),
             ("Native place",), "Date of Conviction", (("age", "Age"),), old=True),
    Register("AU-QLD", "1a61e5ab-ddb7-4c04-9175-92732b493cb6", "Prisoner, Brisbane Gaol 1850-1901", ("Given names", "Last name"), ("Notes",), (), "Year", old=True),
    Register("AU-QLD", "00927ffb-3ff7-4732-b209-744750541d38", "Prisoner, St Helena 1863-1936", ("Given name/s", "Last name"), ("Notes",), (), "Start Year",
             (("until", "End Year"),), old=True),
    Register("AU-QLD", "a97205f7-d4a1-4984-80ac-5acc52d0ec89", "Prisoner, Toowoomba 1864-1906", ("Given names", "Last name"), ("Notes",), ("Locality",), "Date", old=True),
    Register("AU-QLD", "53744cbe-72e0-4d0c-b50d-942076367b5a", "Gold miner's right, Queensland 1874-1880", ("Given names", "Last name"), ("Notes",), (), "Date", old=True),
    Register("AU-QLD", "21643f9d-14ec-42dd-8629-8ecdf766cc4f", "Leased farmland, Queensland 1885-1908", ("Given Names", "LAST Name"), ("Notes",), ("District",), "Start Year",
             (("until", "End Year"),), old=True),
    Register("AU-QLD", "c4f3efcb-5912-4436-a84a-d5734925a533", "Arrived in Queensland, 1909-1932", ("Given Names", "LAST Name"), ("Ship", "Notes"), (), "Date", old=True),
    Register("AU-QLD", "4ec2d8c1-da1d-496e-b244-ff34973f4834", "Arrived in Queensland, 1922-1940", ("Given names", "Last name"), ("Ship", "Notes"), (), "Date arrived",
             (("age", "Age"),), old=True),
    Register("AU-NSW", "3d905957-13aa-4fd8-abda-91860169fb5b", "Liquor licence, New South Wales", ("Licensee",), ("Licence name", "Licence type", "Status"),
             ("Address", "Suburb"), "", (("licence", "Licence number"), ("premises_licensed_since", "Start date")), note="as listed in June 2024"),
    Register("CA-ON", "e010f610-c3d6-4f88-849b-6f8c11e98d9c", "Marriage officiant, Ontario", ("First Name", "Last Name"), ("Affiliation",), ("Municipality",)),
    Register("IE", "2f287e1d-dd51-40ed-b586-c08aae3f28b3", "Fuel trader licence, Ireland", ("Licensee Name",), ("Trading Name",),
             ("Address 1", "Address 2", "Address 3", "County"), "", (("licence", "Licence Ref"),)),
    Register("IE", "2b097a5a-6d48-4dd0-9071-d66d6b69f619", "Marked fuel trader licence, Ireland", ("Licensee Name",), ("Trading Name",),
             ("Address 1", "Address 2", "Address 3", "County"), "", (("licence", "Licence Ref"),)),
    Register("IE", "f63ac246-8039-40cc-896a-7423991aa9f7", "Bookmaker licence, Ireland", ("Licensee Name",), ("Trading Name", "Place of Business"), ("County",), "",
             (("licence", "Licence Ref"),)),
)


def when(value) -> str:
    """'26/12/1990', '2011-01-01' or a timestamp -> an ISO date."""
    v = str(value or "").strip()
    if m := re.match(r"(\d{1,2})/(\d{1,2})/(\d{4})", v):
        return f"{m[3]}-{int(m[2]):02}-{int(m[1]):02}"
    return v[:10].replace("/", "-") if re.match(r"\d{4}([-/])\d\d\1\d\d", v) else v if re.fullmatch(r"(1[6-9]|20)\d\d", v) else ""


def shown_name(reg: Register, row: dict) -> str:
    """The name on the row, given name first when the register says which is which."""
    raw = " ".join(" ".join(str(row.get(c) or "").split()) for c in reg.name).strip()
    if "," in raw:
        family, _, given = raw.partition(",")
        raw = f"{given.strip()} {family.strip()}"
    return " ".join(w.title() if w.isupper() and len(w) > 2 or raw.isupper() else w for w in raw.split())


def fits(shown: str, searched: str) -> bool:
    """The same person's name. Half the world writes the family name first, so the order is free when every word agrees; a name in brackets
    ('TAN GEOK HOON (MONICA)') is one more name they go by."""
    bare = re.sub(r"\s*\(.*?\)", "", shown)
    if is_quoted(searched) and not_the_quoted(bare):
        return False
    if same_person(bare, searched) and not other_middle(searched, bare):
        return True
    a, b = _fold(shown).replace("(", " ").replace(")", " ").split(), _fold(searched).split()
    if len(a) < 2 or len(b) < 2 or min(map(len, b)) < 2:
        return False
    return sorted(_fold(bare).split()) == sorted(b) or len(b) >= 3 and set(b) <= set(a) and len(a) - len(b) <= 2


def _line(*parts) -> str:
    out: list[str] = []
    for p in parts:
        v = " ".join(str(p or "").split())
        if v and v not in ("NA", "null", "None") and v not in out and not re.fullmatch(r"0\d{6,}", v):      # a bare licence number says nothing here
            out.append(v)
    return " · ".join(out)


def _place(row: dict, columns) -> str:
    seen = list(dict.fromkeys(v for c in columns if (v := " ".join(str(row.get(c) or "").split())) and v not in ("NA", "null")))
    return ", ".join(v.title() if v.isupper() and len(v) > 3 else v for v in seen)


class WorldRegistersSource(_Named):
    name = "world-registers"
    kinds = ("name",)
    description = ("National registers by name: accountants, notaries, vets and estate agents in Israel; financial advisers, auditors and banned persons in Australia; "
                   "charity officers in New Zealand; estate agents in Singapore; company directors in Taiwan; election candidates with their declared cases in India; "
                   "parliament in Japan and Brazil; public pay in British Columbia and Ontario, and Ontario's marriage officiants; building licences and archive indexes (prisons, ships, gold fields, farms) in Queensland; liquor licences in New South Wales; liquor, fuel and betting licences in Ireland; lobbyists in Washington")

    async def search(self, entity: Entity, ctx: Context):
        if len(_fold(entity.value).split()) < 2 and not re.search(r"[\u3040-\u9fff\uac00-\ud7af]{2}", entity.value):
            return
        jobs = [self._safe(getattr(self, n), entity, ctx) for n in dir(self) if n.startswith("_on_") and not elsewhere(ctx, n[4:6].upper())]
        jobs += [self._register(r, entity, ctx) for r in REGISTERS if not elsewhere(ctx, r.cc[:2])]
        for i, fut in enumerate(asyncio.as_completed(jobs)):
            for f in await fut:
                yield f
            ctx.progress(self.name, entity, i + 1, len(jobs))

    async def _register(self, reg: Register, e: Entity, ctx: Context) -> list[Finding]:
        hebrew = bool(re.search(r"[\u0590-\u05ff]", e.value))
        latin = not re.search(r"[^\W\d_\u0041-\u024f\u1e00-\u1eff]", e.value)
        if not (hebrew if reg.cc == "IL" else latin):   # Israel's registers are in Hebrew only, the others in Latin letters
            return []
        try:
            r = await patient_get(ctx, CKAN[reg.cc], params={"resource_id": reg.id, "q": " ".join(re.findall(r"[^\W\d_]+", e.value)), "limit": 60},
                                  headers=API_HEADERS, timeout=45)
            r.raise_for_status()
            rows = (r.json().get("result") or {}).get("records") or []
        except (httpx.HTTPError, ValueError, AttributeError) as exc:
            ctx.log(f"{self.name}: {reg.title}: no answer ({type(exc).__name__})", "warning")
            return []
        people: dict[tuple, dict] = {}
        for row in rows:
            who = shown_name(reg, row)
            if fits(who, e.value):
                people.setdefault((who, _place(row, reg.place), _line(*(row.get(c) for c in reg.what))), row)
        out = []
        for (who, town, _), row in people.items():
            date = when(row.get(reg.date))
            url = PAGE[reg.cc] + (reg.id if reg.cc == "SG" else quote(reg.title.split(",")[0]))
            extra = {k: when(row.get(c)) if k == "until" else row.get(c) for k, c in reg.extra}
            country = COUNTRIES[reg.cc[:2]]
            conf = 0.25 if reg.old else 0.45 if len(people) <= 4 else 0.35
            note = f"name match; {reg.note}" if reg.note else "name match"
            if reg.old:
                extra["archive"] = True          # knowledge.py marks it once a birth year rules the record out
            out.append(self._f(e, "record", reg.title, _line(who, *(row.get(c) for c in reg.what), town, date)[:400], url, conf,
                               person=who, location=f"{town}, {country}" if town else None, country=country, date=date,
                               note=note, **extra))
            if re.search(r"\d+\S* +[^\W\d]{3}", town):
                out.append(self._f(e, "address", f"Address ({reg.title[0].lower()}{reg.title[1:]})", f"{town}, {country}", url, round(conf - 0.04, 3), person=who,
                                   location=f"{town}, {country}", country=country))
        return out

    async def _on_nz_charities(self, e, ctx):
        """Officers of every charity in New Zealand, past and present, with the charity's address, phone and email."""
        parts = [p.replace("'", "''") for p in e.value.split()]
        if not e.value.isascii():
            return []
        r = await patient_get(ctx, "http://www.odata.charities.govt.nz/Officers", headers=API_HEADERS, timeout=45, params={
            "$filter": f"LastName eq '{parts[-1]}' and startswith(FirstName,'{parts[0]}')", "$expand": "Organisations", "$format": "json", "$top": "40"})
        d = r.json().get("d") or []
        out = []
        for row in d if isinstance(d, list) else d.get("results") or []:
            who = " ".join(" ".join(str(row.get(k) or "") for k in ("FirstName", "MiddleName", "LastName")).split())
            org = row.get("Organisations") or {}
            if not fits(who, e.value) or not org.get("Name"):
                continue
            url = f"https://register.charities.govt.nz/Charity/{org.get('CharityRegistrationNumber')}"
            where = _place(org, ("StreetAddressLine1", "StreetAddressLine2", "StreetAddressSuburb", "StreetAddressCity", "StreetAddressPostcode"))
            role, status = str(row.get("PositioninOrganisation") or "Officer").strip(), str(row.get("OfficerStatus") or "").lower()
            out.append(self._f(e, "record", "Officer of a charity, New Zealand",
                               _line(who, f"{role}{' (past)' if status == 'past' else ''}", org["Name"], where, when(row.get("PositionAppointmentDate"))), url, 0.45,
                               person=who, company=org["Name"], role=role, location=f"{where}, New Zealand" if where else None, country="New Zealand",
                               date=when(row.get("PositionAppointmentDate")), until=when(row.get("LastDateAsAnOfficer")),
                               company_phone=org.get("Telephone1"), company_email=org.get("CharityEmailAddress")))
        return out

    async def _on_tw_companies(self, e, ctx):
        """Companies in Taiwan that name this person as representative, director or manager."""
        if not re.fullmatch(r"[\u4e00-\u9fff]{2,5}", e.value.replace(" ", "")):
            return []
        who = e.value.replace(" ", "")
        d = await self._json(ctx, "https://company.g0v.ronny.tw/api/name", params={"q": who})
        out = []
        for row in (d.get("data") or [])[:30]:
            company = row.get("公司名稱") or row.get("商業名稱")
            company = company[0] if isinstance(company, list) else company
            if not company:
                continue
            roles = [b.get("職稱") for b in row.get("董監事名單") or [] if str(b.get("姓名") or "").replace(" ", "") == who]
            if str(row.get("代表人姓名") or "") == who:
                roles.insert(0, "代表人")
            out.append(self._f(e, "record", "Company, Taiwan", _line(who, "、".join(dict.fromkeys(x for x in roles if x)), company, row.get("公司所在地"), _tw_date(row)),
                               f"https://company.g0v.ronny.tw/id/{row.get('統一編號')}", 0.45, person=who, company=company, role="、".join(dict.fromkeys(x for x in roles if x)),
                               location=row.get("公司所在地"), country="Taiwan", date=_tw_date(row), company_number=row.get("統一編號")))
        return out

    async def _on_in_candidates(self, e, ctx):
        """Everyone who stood for election in India swears an affidavit on education, wealth and criminal cases."""
        if not e.value.isascii():
            return []
        r = await patient_get(ctx, "https://www.myneta.info/search_myneta.php", params={"q": e.value}, headers=API_HEADERS, timeout=40)
        out = []
        for m in re.finditer(r"<a href=[\"']?(?P<link>[^\s>\"']*candidate\.php\?candidate_id=\d+)[\"']?\s*>(?P<who>.*?)</a>(?P<rest>.*?)(?=candidate\.php|</table>\s*</div>|$)",
                             r.text, re.S | re.I):
            who = _text(re.sub(r"</?b>", "", m["who"]))
            who = who.title() if who.isupper() else who
            cells = [_text(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", m["rest"], re.S)]
            if not fits(who, e.value) or len(cells) < 3:
                continue
            party, seat, election = cells[:3]
            link = "https://www.myneta.info/" + m["link"].removeprefix("https://www.myneta.info").lstrip("/")
            cases = cells[3].upper().startswith("Y") if len(cells) > 3 else False
            out.append(self._f(e, "record", "Election candidate, India", _line(who, party, seat.title(), election, "declared pending criminal cases" if cases else ""), link,
                               0.45, person=who, party=party, location=f"{seat.title()}, India", country="India", election=election,
                               criminal_cases="declared in the affidavit" if cases else None,
                               date=(re.search(r"(19|20)\d\d", election) or [""])[0],
                               note="name match; declared cases are pending charges, not convictions" if cases else "name match"))
        return out[:25]

    async def _on_jp_parliament(self, e, ctx):
        """Who spoke in the Japanese parliament: members, ministers, officials and expert witnesses since 1947."""
        who = e.value.replace(" ", "")
        if not re.fullmatch(r"[\u3040-\u30ff\u4e00-\u9fff々]{3,8}", who):
            return []
        d = await self._json(ctx, "https://kokkai.ndl.go.jp/api/speech", params={"speaker": who, "maximumRecords": 10, "recordPacking": "json"})
        rows = [x for x in d.get("speechRecord") or [] if str(x.get("speaker") or "").replace(" ", "") == who]
        out, seen = [], set()
        for x in rows:
            key = (x.get("speakerGroup"), x.get("speakerPosition"))
            if key in seen:
                continue
            seen.add(key)
            out.append(self._f(e, "record", "Spoke in parliament, Japan", _line(who, x.get("speakerYomi"), x.get("speakerPosition"), x.get("speakerGroup"),
                                                                                x.get("nameOfMeeting"), x.get("date")), x.get("speechURL"), 0.5, person=who,
                               reading=x.get("speakerYomi"), role=x.get("speakerPosition"), party=x.get("speakerGroup"), country="Japan", date=x.get("date"),
                               speeches=d.get("numberOfRecords")))
        return out

    async def _on_br_parliament(self, e, ctx):
        """Members of Brazil's chamber of deputies, with birth, schooling and the social accounts they list."""
        d = await self._json(ctx, "https://dadosabertos.camara.leg.br/api/v2/deputados", params={"nome": e.value.split()[-1]})
        out = []
        for row in d.get("dados") or []:
            if not fits(row.get("nome") or "", e.value):
                continue
            x = (await self._json(ctx, row["uri"])).get("dados") or {}
            url = f"https://www.camara.leg.br/deputados/{row['id']}"
            born = _line(x.get("dataNascimento"))
            home = ", ".join(v for v in (x.get("municipioNascimento"), x.get("ufNascimento"), "Brazil") if v)
            out.append(self._f(e, "record", "Member of parliament, Brazil", _line(row["nome"], str(x.get("nomeCivil") or "").title(), row.get("siglaPartido"), row.get("siglaUf"), x.get("escolaridade")),
                               url, 0.6, person=str(x.get("nomeCivil") or row["nome"]).title(), born=born, party=row.get("siglaPartido"), country="Brazil", birthplace=home,
                               education=x.get("escolaridade")))
            if row.get("email"):
                out.append(self._f(e, "email", "Email (Brazilian parliament)", row["email"], url, 0.6, [Entity("email", row["email"])]))
            for link in x.get("redeSocial") or []:
                out.append(self._f(e, "account", "Account listed by parliament", link, link, 0.6))
            break
        return out

    async def _on_us_lobbyists(self, e, ctx):
        """Registered federal lobbyists and the firm they work for, with its address and phone."""
        if not e.value.isascii():
            return []
        d = await self._json(ctx, "https://lda.gov/api/v1/lobbyists/", params={"lobbyist_name": e.value, "page_size": 25})
        out = []
        for row in d.get("results") or []:
            who = " ".join(x for x in (row.get("first_name"), row.get("middle_name"), row.get("last_name")) if x).title()
            firm = row.get("registrant") or {}
            if not fits(who, e.value) or not firm.get("name"):
                continue
            where = _place(firm, ("address_1", "address_2", "city", "state", "zip"))
            out.append(self._f(e, "record", "Registered lobbyist, United States", _line(who, firm["name"], where), f"https://lda.gov/search/registrant/?registrant={quote(firm['name'])}",
                               0.45, person=who, company=firm["name"], role="lobbyist", location=where, country="United States", company_phone=firm.get("contact_telephone"),
                               company_contact=firm.get("contact_name")))
        return out


def _tw_date(row: dict) -> str:
    d = row.get("核准設立日期") or {}
    return f"{d['year']}-{int(d['month']):02}-{int(d['day']):02}" if isinstance(d, dict) and d.get("year") else ""


class WorldCompaniesSource(_Named):
    name = "world-companies"
    kinds = ("company",)
    description = "Companies in Israel, Australia, Hong Kong and Taiwan from their registers: number, address, status, founding date and, in Taiwan, the directors"

    async def search(self, entity: Entity, ctx: Context):
        jobs = [self._safe(getattr(self, n), entity, ctx) for n in dir(self) if n.startswith("_on_") and not elsewhere(ctx, n[4:6].upper())]
        for fut in asyncio.as_completed(jobs):
            for f in await fut:
                yield f

    @staticmethod
    def _same(a: str, b: str) -> bool:
        if not (a.isascii() and b.isascii()) and re.search(r"[^\u0000-\u024f]", a + b):
            def clean(x):
                return re.sub(r"(股份)?有限公司|בע[~\"״']?מ|[\W_]+", "", x)
            return bool(clean(a)) and clean(a) == clean(b)
        return bool(norm_org(a)) and norm_org(a) == norm_org(b)

    def _company(self, e, cc, name, url, number, where, status, founded, **more):
        country = COUNTRIES[cc]
        return self._f(e, "record", f"Company register, {country}", _line(name, number, status, where, founded), url, 0.6, company=name, company_number=number,
                       location=f"{where}, {country}" if where else None, country=country, founded=founded, status=status, note="same company name", **more)

    async def _on_il(self, e, ctx):
        r = await patient_get(ctx, CKAN["IL"], params={"resource_id": "f004176c-b85f-4542-8901-7b3176f9a054", "q": re.sub(r"[^\w ]+", " ", e.value), "limit": 40},
                              headers=API_HEADERS, timeout=45)
        out = []
        for row in (r.json().get("result") or {}).get("records") or []:
            he, en = (str(row.get(k) or "").replace("~", '"').strip() for k in ("שם חברה", "שם באנגלית"))
            if not (en and self._same(en, e.value) or he and self._same(he, e.value)):
                continue
            where = ", ".join(x for x in (" ".join(str(row.get(k) or "").strip() for k in ("שם רחוב", "מספר בית")).strip(), str(row.get("שם עיר") or "").strip()) if x)
            number = str(row.get("מספר חברה") or "")
            out.append(self._company(e, "IL", " ".join((en or he).split()), f"https://ica.justice.gov.il/GenericCorporarionInfo/SearchCorporation?unit=8&corporationNumber={number}",
                                     number, where, row.get("סטטוס חברה"), when(row.get("תאריך התאגדות")), local_name=he if en else None, purpose=row.get("מטרת החברה")))
        return out[:6]

    async def _on_au(self, e, ctx):
        if not e.value.isascii():
            return []
        r = await patient_get(ctx, CKAN["AU"], params={"resource_id": "5c3914e6-413e-4a2c-b890-bf8efe3eabf2", "q": re.sub(r"[^\w ]+", " ", e.value), "limit": 40},
                              headers=API_HEADERS, timeout=45)
        out = {}
        for row in (r.json().get("result") or {}).get("records") or []:
            name, now = str(row.get("Company Name") or ""), str(row.get("Current Name") or "")
            if not any(x and self._same(re.sub(r"\b(PROPRIETARY|PTY)\b\.?", "", x, flags=re.I), re.sub(r"\b(PROPRIETARY|PTY)\b\.?", "", e.value, flags=re.I)) for x in (name, now)):
                continue
            acn = str(row.get("ACN") or "").zfill(9)
            out.setdefault(acn, self._company(e, "AU", (now or name).title(), f"https://abr.business.gov.au/Search/ResultsActive?SearchText={acn}", acn, "",
                                              {"REGD": "registered", "DRGD": "deregistered"}.get(row.get("Status"), row.get("Status")), when(row.get("Date of Registration")),
                                              abn=row.get("ABN"), former_name=name.title() if now and now != name else None))
        return list(out.values())[:6]

    async def _on_hk(self, e, ctx):
        name = re.sub(r"[,.]?\s*\b(limited|ltd)\b\.?$", "", e.value, flags=re.I).strip()
        r = await ctx.get("https://data.cr.gov.hk/cr/api/api/v1/api_builder/json/local/search", headers=API_HEADERS, timeout=30,
                                 params={"query[0][key1]": "Comp_name", "query[0][key2]": "begins_with", "query[0][key3]": name.upper()})
        if r.status_code == 400:            # its answer when nothing matches
            return []
        r.raise_for_status()
        out = []
        for row in r.json():
            en, zh = ("" if row.get(k) in (None, "NULL") else str(row[k]).strip() for k in ("English_Company_Name", "Chinese_Company_Name"))
            if not (en and self._same(en, e.value) or zh and self._same(zh, e.value)):
                continue
            where = re.sub(r",\s*,+", ",", str(row.get("Address_of_Registered_Office") or "")).title()
            where = re.sub(r"(?<=\d)(St|Nd|Rd|Th)\b", lambda m: m[0].lower(), where)
            founded = "-".join(reversed(str(row.get("Date_of_Incorporation") or "").split("-")))
            out.append(self._company(e, "HK", en.title() or zh, "https://www.icris.cr.gov.hk/csci/", row.get("Brn"), re.sub(r",?\s*Hong Kong$", "", where), None, founded,
                                     local_name=zh if en else None, company_type=row.get("Company_Type")))
        return out[:6]

    async def _on_tw(self, e, ctx):
        if not re.search(r"[\u4e00-\u9fff]{2}", e.value):
            return []
        d = await self._json(ctx, "https://company.g0v.ronny.tw/api/search", params={"q": e.value})
        out = []
        for row in d.get("data") or []:
            name = row.get("公司名稱")
            name = name[0] if isinstance(name, list) else name
            if not name or not self._same(name, e.value):
                continue
            url = f"https://company.g0v.ronny.tw/id/{row.get('統一編號')}"
            out.append(self._company(e, "TW", name, url, row.get("統一編號"), row.get("公司所在地") or "", row.get("登記現況"), _tw_date(row),
                                     english_name=row.get("章程所訂外文公司名稱")))
            heads = {str(b.get("姓名") or "").strip(): b.get("職稱") for b in row.get("董監事名單") or []}
            if row.get("代表人姓名"):
                heads.setdefault(row["代表人姓名"], "代表人")
            for who, role in list(heads.items())[:15]:
                if re.fullmatch(r"[\u4e00-\u9fff]{2,5}", who) and not re.search("缺|懸|待補", who):       # a vacant seat
                    out.append(self._f(e, "relationship", "Director (Taiwan register)", who, url, 0.6, [Entity("name", who)], role=role, company=name, country="Taiwan"))
        return out
