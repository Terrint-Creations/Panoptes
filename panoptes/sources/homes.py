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
from panoptes.names import is_quoted, not_the_quoted, other_middle, plain
from panoptes.sources.base import API_HEADERS, Context, Source, elsewhere, patient_get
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
    email: str = ""
    note: str = ""                        # what the reader has to know: an arrest isn't a conviction
    spanish: bool = False                 # two given names and two family names: 'Juan Carlos Rodríguez Gómez' answers to 'Juan Rodríguez'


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
    # ---- who works for whom, with the pay
    Table(NYC, "k397-673e", "On the payroll, New York City", ("first_name", "mid_init", "last_name"), what=("title_description", "agency_name"),
          place=("work_location_borough",), latest="fiscal_year", date="agency_start_date", extra={"year": "fiscal_year", "pay_usd": "regular_gross_paid"}),
    Table("data.nj.gov", "iqwc-r2w7", "On the payroll, New Jersey", ("first_name", "middle_initial", "last_name"), upper=True,
          what=("master_title_desc", "master_department_agency_desc"), latest="calendar_year", date="original_employment_dte", extra={"pay_usd": "master_ytd_earnings"}),
    Table("controllerdata.lacity.org", "g9h8-fvhu", "On the payroll, Los Angeles", ("first_name", "last_name"), upper=True, what=("job_title", "fms_department_title"),
          latest="pay_year", date="pay_year", extra={"pay_usd": "total_pay"}),
    Table("cos-data.seattle.gov", "2khk-5ukd", "On the payroll, Seattle", ("first_name", "last_name"), upper=True, what=("job_title", "department"),
          extra={"hourly_usd": "hourly_rate"}),
    Table("data.ct.gov", "rmqj-976w", "State pension, Connecticut", ("first_name", "middle_initial", "last_name"), upper=True, what=("retire_type_descr",),
          place=("state",), latest="balance_year", date="balance_year"),
    Table(NYC, "2fir-qns4", "Police officer, New York City", ("officer_first_name", "officer_last_name"), upper=True, what=("current_rank", "current_command"),
          date="last_reported_active_date", extra={"complaints": "total_complaints", "complaints_upheld": "total_substantiated_complaints"}),
    # ---- licences and businesses
    Table("data.oregon.gov", "tckn-sxa6", "Business, Oregon", ("first_name", "middle_name", "last_name"), upper=True, what=("business_name", "associated_name_type"),
          address=("address", "city", "state", "zip"), date="registry_date"),
    Table("data.ct.gov", "ka36-64k6", "Business owner or officer, Connecticut", ("firstname", "middlename", "lastname"), upper=True, what=("designation",),
          address=("residence_street_address_1", "residence_city", "residence_state", "residence_zip_code"),
          extra={"business_address": ("business_street_address_1", "business_city", "business_state")}),
    Table("data.ct.gov", "qh2m-n44y", "Business agent, Connecticut", ("firstname", "middlename", "lastname"), upper=True, phone="agent_phone",
          address=("residence_street_address_1", "residence_city", "residence_state", "residence_zip_code"), email="email",
          extra={"business_address": ("business_street_address_1", "business_city", "business_state")}),
    Table(CHI, "ezma-pppn", "Business owner, Chicago", ("owner_first_name", "owner_middle_initial", "owner_last_name"), upper=True,
          what=("owner_title", "doing_business_as_name")),
    Table("data.colorado.gov", "mr4v-jz8u", "Officer of a charity, Colorado", ("firstname", "middlename", "lastname"), upper=True, what=("title", "businessname"),
          address=("principaladdress", "principalcity", "principalstate", "principalzipcode"), phone="phone"),
    Table("data.colorado.gov", "4zse-6bnw", "Estate agent, Colorado", ("firstname", "middlename", "lastname"), upper=True, what=("licensetype", "licensestatus"),
          place=("city", "state", "zipcode"), date="licensefirstissuedate"),
    Table("data.colorado.gov", "k4uv-yvnk", "Notary public, Colorado", ("firstname", "middlename", "lastname"), upper=True, place=("zipcode",), date="commissionstart"),
    Table("data.colorado.gov", "8upq-58vz", "Debtor in a loan secured on property, Colorado", ("firstname", "middlename", "lastname"), upper=True,
          address=("address1", "address2", "city", "state", "zipcode")),
    Table("data.texas.gov", "gmd3-bnrd", "Notary public, Texas", ("first_name", "last_name"), upper=True, what=("agency",), address=("address",), email="email_address",
          date="effective_date"),
    Table("data.texas.gov", "s7ft-44qi", "Estate agent, Texas", ("first_name", "middle_name", "last_name"), upper=True, what=("license_type", "status", "related_license_full_name"),
          place=("county",), date="original_license_date"),
    Table("data.texas.gov", "tm3v-pfq9", "Doctor's licence, Texas", ("first_name", "last_name"), upper=True, what=("license_type", "license_status", "specialties"),
          address=("practice_address", "practice_city", "practice_state", "practice_zip"), date="license_issue_date", extra={"born": "year_of_birth"}),
    Table("data.oregon.gov", "j2pk-zk6z", "Notary public, Oregon", ("first_name", "mdle_name", "last_name"), upper=True, place=("city", "state", "zip"), date="effective_date"),
    Table("data.wa.gov", "6du3-3h9e", "Accountant, Washington State", ("firstname", "middlename", "lastname"), upper=True, what=("status",), place=("city", "state"),
          date="originalissue"),
    Table("data.vermont.gov", "cy8e-89cz", "Trade licence, Vermont", ("first_name", "last_name"), upper=True, what=("type_desc", "level_desc"),
          address=("street_address", "city", "state", "zip_code"), date="license_exp_date"),
    Table(NY, "ucu3-8265", "Hairdresser's or beautician's licence, New York", ("license_holder_name",), what=("license_type",), upper=True, date="license_expiration_date"),
    Table("data.delaware.gov", "q8dr-mj6p", "Notary public, Delaware", ("full_name",), upper=True, place=("city",), date="expiration"),
    Table(NYC, "feu5-w2e2", "Landlord or building manager, New York City", ("firstname", "middleinitial", "lastname"), upper=True, what=("type", "corporationname"),
          address=("businesshousenumber", "businessstreetname", "businesscity", "businessstate", "businesszip")),
    # ---- homes and donors
    Table("data.providenceri.gov", "6ub4-iebe", "Property tax payer, Providence", ("first_name", "last_name"), upper=True, address=("formated_address", "city_1", "state", "zip_postal_1"),
          extra={"assessed_usd": "total_assmt"}),
    Table("data.cambridgema.gov", "eey2-rv59", "Home owned, Cambridge (Massachusetts)", ("owner_name",), "last", upper=True, address=("address", "unit"), latest="yearofassessment",
          date="saledate", extra={"assessed_usd": "assessedvalue", "price_usd": "saleprice"}),
    Table("hicscdata.hawaii.gov", "jexd-xbcg", "Campaign donor, Hawaii", ("contributor_name",), "last", upper=True, what=("candidate_name", "employer", "occupation"),
          address=("street_address_1", "city", "state", "zip_code"), latest="date", date="date"),
    # ---- police and jail records: an arrest or a booking isn't a conviction
    Table("data.kingcounty.gov", "j56h-zgnm", "Booked into jail, King County (Seattle)", ("first_name", "middle_name", "last_name"), upper=True, what=("charge", "release_reason"),
          latest="booking_date_time", date="booking_date_time", extra={"court": "court"}, note="a booking, not a conviction"),
    Table("data.montgomerycountymd.gov", "xhwt-7h2h", "Arrested, Montgomery County (Maryland)", ("first_name", "middle_name", "last_name"), upper=True, what=("offense",),
          address=("street", "city", "state"), latest="arrest_date", date="arrest_date", extra={"age": "age"}, note="an arrest, not a conviction"),
    Table("data.providenceri.gov", "vank-fyx9", "Arrested or cited, Providence", ("first_name", "last_name"), upper=True, what=("statute_desc",),
          address=("from_address", "from_city", "from_state"), latest="arrest_date", date="arrest_date", extra={"born": "year_of_birth"}, note="an arrest, not a conviction"),
    # ---- births, marriages, deaths and immigration
    Table("health.data.ny.gov", "vafa-pf2s", "Died, New York State index", ("decedent_fn", "decedent_mn", "decedent_ln"), upper=True, what=("gender",), date="dateof_death",
          extra={"age": "decedent_age"}),
    Table(NYC, "5gq7-rgmv", "Born, New York City index", ("first_name", "last_name"), upper=True, place=("county",), date="year"),
    Table(NYC, "j62e-7maa", "Married, New York City index", ("first_name", "last_name"), upper=True, place=("county",), date="year"),
    Table(NYC, "797j-9xvg", "Died, New York City index", ("first_name", "last_name"), upper=True, place=("county",), date="year", extra={"age": "age"}),
    Table(NYC, "f5mc-f3zp", "Buried on Hart Island, New York City", ("first_name", "last_name"), upper=True, place=("place_of_death",), date="death_date", extra={"age": "age"}),
    Table("data.sccgov.org", "rvrb-h2ce", "Became a citizen, Santa Clara County", ("first_name", "last_name"), upper=True, what=("nationality", "court"),
          date="date_of_admission"),
)
# the same kind of table, in other countries that publish them on the same platform
ABROAD = (
    ("CA", Table("data.calgary.ca", "tcwg-fcae", "Buried, Calgary", ("first_name", "middle_name", "last_name"), upper=True, what=("cemetery_name",), date="interment_year",
                 extra={"age": "deceased_age"})),
    ("CA", Table("data.winnipeg.ca", "iibp-28fx", "Buried, Winnipeg", ("first_name", "middle_name", "last_name"), upper=True, what=("cemetery",), date="date_of_death",
                 extra={"age": "age", "maiden_name": "maiden_name"})),
    ("CA", Table("data.novascotia.ca", "367t-nqiz", "Heir to unclaimed money, Nova Scotia", ("firstname", "lastname"), upper=True, what=("courtname",), date="receiveddate",
                 extra={"amount": "amount"})),
    ("CA", Table("data.novascotia.ca", "hr8e-zhmr", "Born, Nova Scotia register", ("firstname", "lastname"), upper=True, place=("place", "county"), date="year",
                 extra={"father": ("father_first_name", "father_last_name")})),
    ("CA", Table("data.novascotia.ca", "77h9-je62", "Died, Nova Scotia register", ("firstname", "lastname"), upper=True, what=("occupation",), place=("place", "county"), date="year",
                 extra={"born": "birth_year"})),
    ("AU", Table("www.data.act.gov.au", "de4w-gbt3", "Professional licence, Canberra", ("given_names", "surname"), upper=True, what=("occupation", "licence_status"),
                 date="expiry_date")),
    ("AU", Table("www.data.act.gov.au", "fpmx-xbzt", "Buried, Canberra", ("name_of_deceased", "surname_of_deceased"), upper=True, what=("cemetery",), date="date_of_death")),
    ("CO", Table("www.datos.gov.co", "qmzu-gj57", "Supplier to the state, Colombia", ("nombre",), upper=True, what=("tipo_empresa",),
                 address=("direccion", "municipio", "departamento"), phone="telefono", email="correo", date="fecha_creacion", spanish=True)),
    ("CO", Table("www.datos.gov.co", "jbjy-vk9h", "Contract with the state, Colombia", ("proveedor_adjudicado",), upper=True, what=("nombre_entidad", "descripcion_del_proceso"),
                 place=("ciudad", "departamento"), latest="fecha_de_firma", date="fecha_de_firma", extra={"worth_cop": "valor_del_contrato"}, spanish=True)),
    ("CO", Table("www.datos.gov.co", "iaeu-rcn6", "Disciplinary sanction, Colombia", ("primer_nombre", "segundo_nombre", "primer_apellido", "segundo_apellido"),
                 what=("cargo", "sanciones", "entidad_sancionado"), place=("lugar_hechos_municipio", "lugar_hechos_departamento"), date="fecha_efectos_juridicos", spanish=True)),
    ("CO", Table("www.datos.gov.co", "c82u-588k", "Trades in own name, Colombia", ("razon_social",), "last", upper=True, what=("organizacion_juridica", "estado_matricula"),
                 place=("camara_comercio",), date="fecha_matricula", spanish=True)),
)


def clause(t: Table, words: list[str]) -> str:
    """The table's own way of writing 'Jane Ann Testman', as a filter. `words` are upper case and clean."""
    first, last = words[0], words[-1]
    if t.spanish:
        if len(t.name) == 4:
            return f"{t.name[0]} = '{first}' AND ({t.name[2]} = '{last}'" + (f" OR {t.name[2]} = '{words[-2]}')" if len(words) > 2 else ")")
        col = f"upper({t.name[0]})"
        if t.order == "last":
            return f"({col} like '{last} %{first}%'" + (f" OR {col} like '{words[-2]} {last} %{first}%')" if len(words) > 2 else ")")
        return f"({col} like '{first} %{last}%')"

    def c(column):
        return f"upper({column})" if t.upper else column
    cased = (lambda w: w) if t.upper or t.id != "e9ss-239a" else str.title         # that one writes 'John', 'Smith'
    if len(t.name) > 1:
        given = f"({c(t.name[0])} = '{first}' OR {c(t.name[0])} like '{first} %')" if t.upper else f"{c(t.name[0])} = '{cased(first)}'"
        return f"{given} AND {c(t.name[-1])} = '{cased(last)}'"
    col = c(t.name[0])
    if t.order == "last":
        return f"({col} like '{last}, {first}%' OR {col} like '{last},{first}%' OR {col} like '{last} {first}%')"
    return f"({col} = '{first} {last}' OR {col} like '{first} % {last}')"


def written(t: Table, row: dict) -> str:
    """The name on the row, first name first."""
    if len(t.name) > 1:
        return " ".join(str(row[c]).strip(" ,") for c in t.name if row.get(c)).title()
    raw = " ".join(str(row.get(t.name[0]) or "").split())
    raw = re.sub(r"\s*(&| AND | ET ).*$", "", raw, flags=re.I)
    if t.spanish and t.order == "last":                   # 'RODRIGUEZ GOMEZ JUAN CARLOS'
        w = raw.split()
        return " ".join(w[2:] + w[:2] if len(w) > 3 else w[1:] + w[:1]).title()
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


def spanish_name(shown: str, searched: str) -> bool:
    """'Juan Carlos Rodríguez Gómez' is 'Juan Rodríguez', 'Juan Carlos Rodríguez' and 'Juan Rodríguez Gómez': the first name, and a
    family name that stands where the first of two family names does. Everything given must be there, in order."""
    a, b = plain(shown).split(), plain(searched).split()
    if len(a) < 2 or len(b) < 2:
        return False
    if a[0] != b[0] or not set(b) <= set(a) or len(a) > 5:
        return False
    if any(a.index(x) > a.index(y) for x, y in zip(b, b[1:])):
        return False
    where = a.index(b[-1])
    return where >= len(a) - 2 and where > 0


class HomesSource(Source):
    name = "homes-and-licences"
    country = "US"
    kinds = ("name",)
    stage = "enrich"
    description = ("Addresses in American open data by name: owners of homes and land (New York State and City, Cook County, Baton Rouge, "
                   "Norfolk, Orlando, Providence, Cambridge), professional licences with town or phone (ten states), public payrolls, businesses and their "
                   "officers, campaign donors with address, jail bookings, and births, marriages, deaths and naturalisations")

    def tables(self, ctx: Context) -> list[Table]:
        return [] if _not_us(ctx) else list(TABLES)

    async def search(self, entity: Entity, ctx: Context):
        words = [re.sub(r"[^A-Z\-]", "", w) for w in _upper(entity.value).split()]
        words = [w for w in words if w]
        tables = self.tables(ctx)
        if len(words) < 2 or len(words[0]) < 2 or len(words[-1]) < 2 or not tables:
            return
        gate = asyncio.Semaphore(12)
        failed = []

        async def one(t: Table):
            async with gate:
                try:
                    return await self._table(t, words, entity, ctx)
                except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                    failed.append(t.title)
                    return []
        for i, fut in enumerate(asyncio.as_completed([one(t) for t in tables])):
            found = await fut
            ctx.progress(self.name, entity, i + 1, len(tables))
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
            fits = spanish_name(who, e.value) if t.spanish else same_person(who, e.value)
            if not fits or COMPANY_WORDS.search(who) and not t.spanish:
                continue
            if "borough" in row:
                row["borough"] = BOROUGHS.get(row["borough"], row["borough"])
            people.setdefault((who, joined(row, t.address or t.place or t.what)), row)      # the same home every year is one
        out = []
        middle = len(e.value.split()) > 2
        for (who, _), row in people.items():
            if not t.spanish and other_middle(e.value, who) or t.spanish and is_quoted(e.value) and not_the_quoted(who):
                continue
            conf = 0.55 if middle and len(who.split()) > 2 and not t.spanish else 0.42 if len(people) <= 5 else 0.32
            where = joined(row, t.address)
            town = joined(row, t.place)
            when = iso(row.get(t.date)) or str(row.get(t.date) or "").replace("null", "")[:10]
            if (m := re.fullmatch(r"(\d{4})-(\d\d)-(\d\d)", when)) and int(m[2]) > 12:      # some write year, day, month
                when = f"{m[1]}-{m[3]}-{m[2]}"
            what = " · ".join(dict.fromkeys(v for c in t.what if (v := " ".join(str(row.get(c) or "").split()).capitalize())))
            if t.category == "relationship":
                what = " ".join(str(row.get(c) or "") for c in t.what).title().strip()
                if "Unknown" in what or not what:
                    continue
            url = f"https://{t.site}/d/{t.id}"
            extra = {k: (joined(row, c) if isinstance(c, tuple) else row.get(c)) for k, c in t.extra.items()}
            data = {k: v for k, v in {"person": who, "date": when, "country": COUNTRY.get(t.site, "United States"), "location": town or where,
                                      "note": f"name match; {t.note}" if t.note else "name match", **extra}.items() if v}
            value = " · ".join(x for x in ((what if t.category == "relationship" else who), "" if t.category == "relationship" else what,
                                           where or town, when) if x)
            out.append(Finding(category=t.category, title=t.title, value=value[:400], url=url, source=self.name, target=e,
                               confidence=conf, data=data))
            if re.search(r"\d", where) and re.search(r"[A-Za-z]{3}", where):
                out.append(Finding(category="address", title=f"Address ({t.title[0].lower()}{t.title[1:]})",
                                   value=where, url=url, source=self.name, target=e, confidence=round(conf - 0.04, 3), data=dict(data)))
            if t.email and re.fullmatch(r"[\w.+\-]+@[\w\-]+(\.[\w\-]+)+", mail := str(row.get(t.email) or "").strip().lower()):
                out.append(Finding(category="email", title=f"Email ({t.title})", value=mail, url=url, source=self.name, target=e, confidence=round(conf - 0.04, 3),
                                   pivots=[Entity("email", mail)], data=dict(data)))
            digits = re.sub(r"\D", "", str(row.get(t.phone) or "")) if t.phone else ""
            if len(digits) == 10:
                number = f"+57 {digits[:3]} {digits[3:]}" if t.spanish else f"+1 {digits[:3]}-{digits[3:6]}-{digits[6:]}"
                out.append(Finding(category="phone", title=f"Phone ({t.title})", value=number, url=url, source=self.name, target=e,
                                   confidence=round(conf - 0.04, 3), pivots=[Entity("phone", number)], data=dict(data)))
        return out


COUNTRY = {"data.calgary.ca": "Canada", "data.winnipeg.ca": "Canada", "data.novascotia.ca": "Canada", "www.data.act.gov.au": "Australia", "www.datos.gov.co": "Colombia"}


class CivicRecordsSource(HomesSource):
    name = "civic-records"
    country = ""
    description = ("Open registers in Canada, Australia and Colombia by name: burials, births and deaths, unclaimed money, professional licences, and in Colombia "
                   "suppliers to the state with phone and email, contracts, sanctions and people trading in their own name")

    def tables(self, ctx: Context) -> list[Table]:
        return [t for cc, t in ABROAD if not elsewhere(ctx, cc)]


def _upper(name: str) -> str:
    return plain(name).upper()
