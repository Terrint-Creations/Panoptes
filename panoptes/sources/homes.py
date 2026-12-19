"""Addresses, phones and occupations behind a name in American open data: who owns which home, who holds which licence,
who gave to which campaign, and who married whom.

Each table is one line of TABLES: where it is, how it writes a name, and which columns say what. All are found by name
alone, so everything is a lead with its place and year attached, for the rest of the search to agree or disagree with."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field

import httpx

from panoptes.models import Entity, Finding
from panoptes.names import other_middle, plain
from panoptes.sources.base import API_HEADERS, Context, Source, patient_get
from panoptes.sources.records import _not_us
from panoptes.sources.vehicles import COMPANY_WORDS, iso
from panoptes.sources.works import same_person


@dataclass
class Table:
    site: str
    id: str
    title: str
    name: tuple[str, ...]                 # the columns that make up the name: one column, or first (, middle), last
    order: str = "first"                  # how a single column writes it: 'first' (JOHN SMITH), 'last' (SMITH, JOHN)
    what: tuple[str, ...] = ()            # columns describing the record
    address: tuple[str, ...] = ()         # columns of a street address (home, or where post goes)
    place: tuple[str, ...] = ()           # town and state when no street is given
    phone: str = ""
    latest: str = ""                      # newest first by this column
    date: str = ""
    upper: bool = False                   # the table mixes cases, so it has to be folded (slower)
    extra: dict = field(default_factory=dict)
    category: str = "record"
    limit: int = 25


NY, NYC, CHI = "data.ny.gov", "data.cityofnewyork.us", "data.cityofchicago.org"
TABLES = (
    Table(NY, "7vem-aaz7", "Home or land owned, New York State", ("primary_owner_first_name", "primary_owner_mi", "primary_owner_last_name"),
          what=("property_class_description",), address=("parcel_address_number", "parcel_address_street", "parcel_address_suff",
                                                         "municipality_name", "county_name"), latest="roll_year", date="roll_year",
          extra={"market_value_usd": "full_market_value", "post_goes_to": ("mailing_address_number", "mailing_address_street", "mailing_address_suff",
                                                           "mailing_address_city", "mailing_address_state", "mailing_address_zip")}),
    Table(NY, "7vem-aaz7", "Home or land co-owned, New York State", ("additional_owner_1_first", "additional_owner_1_mi", "additional_owner_1_last_name"),
          what=("property_class_description",), address=("parcel_address_number", "parcel_address_street", "parcel_address_suff",
                                                         "municipality_name", "county_name"), latest="roll_year", date="roll_year",
          extra={"owned_with": ("primary_owner_first_name", "primary_owner_last_name"), "market_value_usd": "full_market_value"}),
    Table(NYC, "64uk-42ks", "Home or building owned, New York City", ("ownername",), "last", address=("address", "borough", "zipcode"),
          extra={"built": "yearbuilt", "assessed_usd": "assesstot"}),
    Table(NYC, "636b-3b5g", "Party to a property deed or mortgage, New York City", ("name",), "last", address=("address_1", "address_2", "city", "state", "zip"), latest="good_through_date", date="good_through_date", extra={"document": "document_id"}),
    Table("datacatalog.cookcountyil.gov", "3723-97qp", "Home owned, Cook County (Chicago)", ("owner_address_name",),
          address=("prop_address_full", "prop_address_city_name", "prop_address_state", "prop_address_zipcode_1"), latest="year", date="year",
          extra={"post_goes_to": ("mail_address_full", "mail_address_city_name", "mail_address_state", "mail_address_zipcode_1")}),
    Table("data.brla.gov", "myfc-nh6n", "Property tax payer, Baton Rouge", ("taxpayer_name",), "last", what=("assessment_type",),
          address=("taxpayer_addr_1", "taxpayer_addr_2"), latest="tax_year", date="tax_year"),
    Table("data.norfolk.gov", "g7sg-tivf", "Home owned, Norfolk (Virginia)", ("owner",), "last", what=("property_use",),
          address=("property_street_number", "property_street_name", "property_street_type", "property_city", "property_zip"), upper=True,
          date="transfer_date", extra={"bought_from": "grantor", "price_usd": "consideration"}),
    Table("data.cityoforlando.net", "ryhf-m453", "Building permit for an owner, Orlando", ("property_owner_name",), "last", what=("worktype",),
          address=("permit_address",), upper=True, date="processed_date"),
    Table(CHI, "r5kz-chrr", "Business licence in own name, Chicago", ("legal_name",), what=("license_description", "doing_business_as_name"),
          address=("address", "city", "state", "zip_code"), latest="license_start_date", date="license_start_date"),
    Table("data.oregon.gov", "g77e-6bhs", "Contractor's licence, Oregon", ("rmi_name",), what=("full_name", "endorsement_text"),
          address=("address", "city", "state", "zip_code"), phone="phone_number", date="orig_regis_date"),
    Table("data.colorado.gov", "7s5z-vewr", "Professional licence, Colorado", ("firstname", "middlename", "lastname"), upper=True,
          what=("licensetype", "licensestatusdescription"), place=("city", "state", "mailzipcode"), date="licensefirstissuedate"),
    Table("illinois-edp.data.socrata.com", "pzzh-kp68", "Professional licence, Illinois", ("first_name", "middle", "last_name"),
          what=("description", "license_status"), place=("city", "state", "zip"), date="original_issue_date"),
    Table("data.delaware.gov", "pjnv-eaih", "Professional licence, Delaware", ("first_name", "last_name"), upper=True,
          what=("license_type", "license_status"), place=("city", "state", "zip_code"), date="issue_date"),
    Table(NY, "eqw2-r5nb", "Attorney, New York", ("first_name", "middle_name", "last_name"), upper=True, what=("company_name", "status"),
          address=("street_1", "city", "state", "zip"), phone="phone_number", date="year_admitted", extra={"law_school": "law_school"}),
    Table(NY, "yg7h-zjbf", "Estate agent, New York", ("license_holder_name",), "last", what=("license_type", "business_name"),
          address=("business_address_1", "business_city", "business_state", "business_zip")),
    Table(NY, "rwbv-mz6z", "Notary public, New York", ("commission_holder_name",), what=("commissioned_county",), date="term_issue_date"),
    Table(NY, "b7jj-bh4g", "Tax preparer, New York register", ("first_name", "middle_initial", "last_name"), upper=True,
          what=("business_name_if_listed_on_registration",), place=("city", "state", "zip")),
    Table("data.texas.gov", "tgb2-j935", "Nurse's licence, Texas", ("first_name", "middle_name", "last_name"), what=("license_status",),
          place=("county_of_residence",), date="texas_license_issuance_date", extra={"nursing_school": "name_of_basic_nursing_school",
                                                                                      "graduated": "graduation_date_from_nursing_school"}),
    Table("data.texas.gov", "yjie-tuwv", "Vocational nurse's licence, Texas", ("first_name", "middle_name", "last_name"), what=("license_status",),
          place=("county_of_residence",), date="texas_license_issuance_date", extra={"nursing_school": "name_of_basic_nursing_school"}),
    Table("data.wa.gov", "kv7h-kjye", "Campaign donor, Washington State", ("contributor_name",), "last", what=("filer_name", "contributor_employer_name",
                                                                                                           "contributor_occupation"),
          address=("contributor_address", "contributor_city", "contributor_state", "contributor_zip"), latest="receipt_date", date="receipt_date"),
    Table(NY, "e9ss-239a", "Campaign donor, New York", ("flng_ent_first_name", "flng_ent_middle_name", "flng_ent_last_name"), what=("cand_comm_name",),
          address=("flng_ent_add1", "flng_ent_city", "flng_ent_state", "flng_ent_zip"), date="sched_date"),
    Table("datahub.austintexas.gov", "3kfv-biw6", "Campaign donor, Austin", ("donor",), "last", upper=True, place=("city_state_zip",),
          what=("recipient", "donor_reported_occupation", "donor_reported_employer"), date="contribution_date"),
    Table("data.oaklandca.gov", "iwe7-af4m", "Campaign donor, Oakland", ("contributor_name",), upper=True, what=("committee_name",),
          place=("city", "state", "zip_code"), date="receipt_date"),
    Table("datacatalog.cookcountyil.gov", "xu6t-uvny", "Works for Cook County", ("first_name", "last_name"), what=("job_title", "office_name"),
          latest="fiscal_year", date="original_hire_date"),
    Table("internal-data.ct.gov", "fy7b-hj53", "Married, Connecticut marriage index", ("groom_first_name", "groom_surname"),
          what=("bride_first_name", "bride_surname"), place=("city_town",), date="date", category="relationship"),
    Table("internal-data.ct.gov", "fy7b-hj53", "Married, Connecticut marriage index", ("bride_first_name", "bride_surname"),
          what=("groom_first_name", "groom_surname"), place=("city_town",), date="date", category="relationship"),
)


def clause(t: Table, words: list[str]) -> str:
    """The table's own way of writing 'Jane Ann Testman', as a filter. `words` are upper case and clean."""
    first, last = words[0], words[-1]

    def c(column):
        return f"upper({column})" if t.upper else column
    cased = (lambda w: w) if t.upper or t.id != "e9ss-239a" else str.title         # that one writes 'John', 'Smith'
    if len(t.name) > 1:
        return f"{c(t.name[0])} = '{cased(first)}' AND {c(t.name[-1])} = '{cased(last)}'"
    col = c(t.name[0])
    if t.order == "last":
        return f"({col} like '{last}, {first}%' OR {col} like '{last},{first}%' OR {col} like '{last} {first}%')"
    return f"({col} = '{first} {last}' OR {col} like '{first} % {last}')"


def written(t: Table, row: dict) -> str:
    """The name on the row, first name first."""
    if len(t.name) > 1:
        return " ".join(str(row[c]).strip() for c in t.name if row.get(c)).title()
    raw = " ".join(str(row.get(t.name[0]) or "").split())
    raw = re.sub(r"\s*(&| AND | ET ).*$", "", raw, flags=re.I)
    if t.order == "last":
        last, _, rest = raw.partition(",") if "," in raw else raw.partition(" ")
        raw = f"{rest.strip()} {last.strip()}"
    return re.sub(r",?\s+(JR|SR|III|II|IV)\b\.?", "", raw, flags=re.I).strip(" ,").title()


def joined(row: dict, columns, sep: str = ", ") -> str:
    """Columns as an address: a house number and its street stay together."""
    out = ""
    for c in columns:
        v = " ".join(str(row.get(c) or "").split())
        if not v:
            continue
        v = re.sub(r"(\d)(St|Nd|Rd|Th)\b", lambda m: m[1] + m[2].lower(), v.title()) if v.isupper() and len(v) > 2 else v
        tight = bool(out) and bool(re.search(r"(street|suff|type)$", c) and re.search(r"number$|street(_name)?$|name$|\d$", out_last))
        out += (" " if tight else sep if out else "") + v
        out_last = c
    return out


BOROUGHS = {"MN": "Manhattan", "BX": "Bronx", "BK": "Brooklyn", "QN": "Queens", "SI": "Staten Island"}


class HomesSource(Source):
    name = "homes-and-licences"
    country = "US"
    kinds = ("name",)
    stage = "enrich"
    description = ("Addresses in American open data by name: owners of homes and land (New York State and City, Cook County, Baton Rouge, "
                   "Norfolk, Orlando), professional licences with town or phone (seven states), campaign donors with address, and "
                   "Connecticut's marriages")

    async def search(self, entity: Entity, ctx: Context):
        words = [re.sub(r"[^A-Z\-]", "", w) for w in _upper(entity.value).split()]
        words = [w for w in words if w]
        if len(words) < 2 or len(words[0]) < 2 or len(words[-1]) < 2 or _not_us(ctx):
            return
        gate = asyncio.Semaphore(6)
        failed = []

        async def one(t: Table):
            async with gate:
                try:
                    return await self._table(t, words, entity, ctx)
                except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                    failed.append(t.title)
                    return []
        for i, fut in enumerate(asyncio.as_completed([one(t) for t in TABLES])):
            found = await fut
            ctx.progress(self.name, entity, i + 1, len(TABLES))
            for f in found:
                yield f
        if failed:
            ctx.log(f"{self.name}: no answer from {', '.join(sorted(set(failed)))}", "warning")

    async def _table(self, t: Table, words, e: Entity, ctx: Context) -> list[Finding]:
        params = {"$where": clause(t, words), "$limit": t.limit}
        if t.latest:
            params["$order"] = f"{t.latest} DESC"
        r = await patient_get(ctx, f"https://{t.site}/resource/{t.id}.json", params=params, headers=API_HEADERS, timeout=45)
        r.raise_for_status()
        rows = r.json()
        people: dict[tuple, dict] = {}
        for row in rows if isinstance(rows, list) else []:
            who = written(t, row)
            if not same_person(who, e.value) or COMPANY_WORDS.search(who):
                continue
            if "borough" in row:
                row["borough"] = BOROUGHS.get(row["borough"], row["borough"])
            people.setdefault((who, joined(row, t.address or t.place or t.what)), row)      # the same home every year is one
        out = []
        middle = len(e.value.split()) > 2
        for (who, _), row in people.items():
            if other_middle(e.value, who):
                continue
            conf = 0.55 if middle and len(who.split()) > 2 else 0.42 if len(people) <= 5 else 0.32
            where = joined(row, t.address)
            town = joined(row, t.place)
            when = iso(row.get(t.date)) or str(row.get(t.date) or "")[:10]
            what = " · ".join(dict.fromkeys(v for c in t.what if (v := " ".join(str(row.get(c) or "").split()).capitalize())))
            if t.category == "relationship":
                what = " ".join(str(row.get(c) or "") for c in t.what).title().strip()
                if "Unknown" in what or not what:
                    continue
            url = f"https://{t.site}/d/{t.id}"
            extra = {k: (joined(row, c) if isinstance(c, tuple) else row.get(c)) for k, c in t.extra.items()}
            data = {k: v for k, v in {"person": who, "date": when, "country": "United States", "location": town or where,
                                      "note": "name match", **extra}.items() if v}
            value = " · ".join(x for x in ((what if t.category == "relationship" else who), "" if t.category == "relationship" else what,
                                           where or town, when) if x)
            out.append(Finding(category=t.category, title=t.title, value=value[:400], url=url, source=self.name, target=e,
                               confidence=conf, data=data))
            if re.search(r"\d", where) and re.search(r"[A-Za-z]{3}", where):
                out.append(Finding(category="address", title=f"Address ({t.title[0].lower()}{t.title[1:]})",
                                   value=where, url=url, source=self.name, target=e, confidence=round(conf - 0.04, 3), data=dict(data)))
            digits = re.sub(r"\D", "", str(row.get(t.phone) or "")) if t.phone else ""
            if len(digits) == 10:
                number = f"+1 {digits[:3]}-{digits[3:6]}-{digits[6:]}"
                out.append(Finding(category="phone", title=f"Phone ({t.title})", value=number, url=url, source=self.name, target=e,
                                   confidence=round(conf - 0.04, 3), pivots=[Entity("phone", number)], data=dict(data)))
        return out


def _upper(name: str) -> str:
    return plain(name).upper()
