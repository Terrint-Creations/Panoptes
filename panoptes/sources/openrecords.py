"""Records US states and cities publish as open data, searched by a person's name.

Business registers (New York, Colorado, Oregon, Connecticut) name the people behind each company, Washington State's
health licences show a birth year, Chicago names business owners, and Chicago and New York City publish who works for
them. All are found by name, so each is a lead that has to fit what else is known: the town, employer and year are kept
on every record for that comparison."""
from __future__ import annotations

import asyncio

import httpx

from panoptes.models import Entity, Finding
from panoptes.sources.base import API_HEADERS, Context, Source
from panoptes.sources.company import _f
from panoptes.sources.records import _not_us
from panoptes.sources.works import same_person


def _sql(text: str) -> str:
    return text.upper().replace("'", "''").replace("%", "").replace("_", "")


def _place(town, state) -> str:
    return ", ".join(x for x in (str(town or "").title(), str(state or "").upper()) if x)


def _full(*parts) -> str:
    return " ".join(str(x) for x in parts if x)


class USOpenRecordsSource(Source):
    country = "US"
    name = "us-open-records"
    kinds = ("name",)
    description = ("US state and city open data by name: company officers and agents (New York, Colorado, Oregon, "
                   "Connecticut), health licences with birth year (Washington State), Chicago business owners, and "
                   "Chicago and New York City employees")

    async def search(self, entity: Entity, ctx: Context):
        parts = entity.value.split()
        if len(parts) < 2 or _not_us(ctx):
            return
        readers = [getattr(self, m) for m in dir(self) if m.startswith("_on_")]
        for fut in asyncio.as_completed([self._safe(r, parts[0], parts[-1], entity, ctx) for r in readers]):
            for f in await fut:
                yield f

    async def _safe(self, reader, first, last, e, ctx) -> list[Finding]:
        try:
            return await reader(_sql(first), _sql(last), e, ctx)
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            ctx.log(f"{self.name}/{reader.__name__[4:]}: {exc.__class__.__name__}", "debug")
            return []

    async def _rows(self, ctx, site: str, dataset: str, where: str, limit: int = 15) -> list[dict]:
        r = await ctx.get(f"https://{site}/resource/{dataset}.json", params={"$where": where, "$limit": limit},
                          headers=API_HEADERS, timeout=30)
        return r.json() if r.status_code == 200 else []

    def _hit(self, e, title, shown, what, url, place="", **data) -> list[Finding]:
        """One record, if it is under the searched name."""
        if not same_person(shown, e.value):
            return []
        return [_f(self.name, e, "record", title, f"{shown.title()} - {what}", url, 0.45, person=shown.title(),
                   location=place, note="name match", **data)]

    def _company(self, e, state, shown, role, company, url, place, **data) -> list[Finding]:
        return self._hit(e, f"{role.capitalize()} of a {state} company (register)", shown, company, url, place,
                         company=company, role=role, **data)

    async def _on_new_york(self, first, last, e, ctx):
        rows = await self._rows(ctx, "data.ny.gov", "n9v6-gdp6", f"upper(chairman_name) like '{first}%{last}'")
        return [f for r in rows for f in self._company(
            e, "New York", r.get("chairman_name", ""), "chief executive", r["current_entity_name"],
            "https://apps.dos.ny.gov/publicInquiry/", _place(r.get("chairman_city"), r.get("chairman_state")),
            id=r.get("dos_id"), founded=(r.get("initial_dos_filing_date") or "")[:10])]

    async def _on_colorado(self, first, last, e, ctx):
        rows = await self._rows(ctx, "data.colorado.gov", "4ykn-tg5h",
                                f"upper(agentfirstname)='{first}' AND upper(agentlastname)='{last}'")
        return [f for r in rows for f in self._company(
            e, "Colorado", _full(r.get("agentfirstname"), r.get("agentmiddlename"), r.get("agentlastname")),
            "registered agent", r["entityname"], "https://www.coloradosos.gov/biz/BusinessEntityCriteriaExt.do",
            _place(r.get("agentprincipalcity"), r.get("agentprincipalstate")), id=r.get("entityid"),
            status=r.get("entitystatus"), founded=(r.get("entityformdate") or "")[:10])]

    async def _on_oregon(self, first, last, e, ctx):
        rows = await self._rows(ctx, "data.oregon.gov", "tckn-sxa6",
                                f"upper(first_name)='{first}' AND upper(last_name)='{last}'")
        return [f for r in rows for f in self._company(
            e, "Oregon", _full(r.get("first_name"), r.get("middle_name"), r.get("last_name")),
            str(r.get("associated_name_type") or "officer").lower(), r["business_name"],
            (r.get("business_details") or {}).get("url") or "https://sos.oregon.gov/business/",
            _place(r.get("city"), r.get("state")), id=r.get("registry_number"),
            founded=(r.get("registry_date") or "")[:10])]

    async def _on_connecticut(self, first, last, e, ctx):
        rows = await self._rows(ctx, "data.ct.gov", "ka36-64k6",
                                f"upper(firstname)='{first}' AND upper(lastname)='{last}'")
        ids = ",".join("'" + "".join(c for c in r["business_id"] if c.isalnum()) + "'" for r in rows if r.get("business_id"))
        companies = {b["id"]: b for b in await self._rows(ctx, "data.ct.gov", "n7gp-d28j", f"id in({ids})", 20)} if ids else {}
        out = []
        for r in rows:
            b = companies.get(r.get("business_id")) or {}
            if b.get("name"):
                out += self._company(
                    e, "Connecticut", r.get("name__c") or _full(r.get("firstname"), r.get("lastname")),
                    str(r.get("designation") or "principal").lower(), b["name"],
                    "https://service.ct.gov/business/s/onlinebusinesssearch",
                    _place(r.get("business_city") or r.get("residence_city"), r.get("business_state") or r.get("residence_state")),
                    id=b.get("accountnumber"), status=b.get("status"))
        return out

    async def _on_washington(self, first, last, e, ctx):
        rows = await self._rows(ctx, "data.wa.gov", "qxh8-f4bd",
                                f"upper(firstname)='{first}' AND upper(lastname)='{last}'")
        return [f for r in rows for f in self._hit(
            e, "Health licence, Washington State", _full(r.get("firstname"), r.get("middlename"), r.get("lastname")),
            r.get("credentialtype", "licence"), "https://fortress.wa.gov/doh/providercredentialsearch/",
            "Washington, United States", id=r.get("credentialnumber"), status=r.get("status"), born=r.get("birthyear"),
            since=r.get("firstissuedate"))]

    async def _on_chicago_owners(self, first, last, e, ctx):
        rows = await self._rows(ctx, "data.cityofchicago.org", "ezma-pppn",
                                f"upper(owner_first_name)='{first}' AND upper(owner_last_name)='{last}'")
        out, seen = [], set()
        for r in rows:
            company = r.get("legal_name") or r.get("doing_business_as_name")
            if company and company not in seen:
                seen.add(company)
                out += self._company(
                    e, "Chicago", _full(r.get("owner_first_name"), r.get("owner_middle_initial"), r.get("owner_last_name")),
                    str(r.get("owner_title") or "owner").lower(), company, "https://data.cityofchicago.org/d/ezma-pppn",
                    "Chicago, IL", id=r.get("account_number"))
        return out

    async def _on_chicago_staff(self, first, last, e, ctx):
        rows = await self._rows(ctx, "data.cityofchicago.org", "xzkq-xp2w", f"upper(name) like '{last}, {first}%'")
        return [f for r in rows for f in self._hit(
            e, "Works for the City of Chicago", " ".join(x.strip() for x in reversed(r["name"].split(",", 1))),
            f"{r.get('job_titles', '').title()}, {r.get('department', '').title()}",
            "https://data.cityofchicago.org/d/xzkq-xp2w", "Chicago, IL", employer=r.get("department"),
            role=r.get("job_titles"))]

    async def _on_nyc_staff(self, first, last, e, ctx):
        rows = await self._rows(ctx, "data.cityofnewyork.us", "k397-673e",
                                f"upper(first_name)='{first}' AND upper(last_name)='{last}'", 40)
        jobs: dict[tuple, dict] = {}                # one row per year: keep the latest of each job
        for r in sorted(rows, key=lambda r: str(r.get("fiscal_year")), reverse=True):
            jobs.setdefault((r.get("agency_name"), r.get("agency_start_date")), r)
        return [f for r in list(jobs.values())[:12] for f in self._hit(
            e, "Works for New York City", _full(r.get("first_name"), r.get("mid_init"), r.get("last_name")),
            f"{str(r.get('title_description') or '').title()}, {str(r.get('agency_name') or '').title()}",
            "https://data.cityofnewyork.us/d/k397-673e", "New York, NY", employer=r.get("agency_name"),
            role=r.get("title_description"), since=(r.get("agency_start_date") or "")[:10], year=r.get("fiscal_year"))]
