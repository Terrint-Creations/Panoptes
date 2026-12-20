"""Who owns which home in the United States: the land registers that states and large counties publish as map layers.

Each layer is one line of LAYERS: where it is and which columns say what. An owner is found by name, and a house by its
address. A name match is a lead: the same name in another state is most likely somebody else, so the address, the co-owner
and the value come along for the rest of the search to check."""
from __future__ import annotations

import asyncio
import datetime as dt
import re
from dataclasses import dataclass

import httpx

from panoptes.models import Entity, Finding
from panoptes.names import other_middle, plain
from panoptes.sources.base import API_HEADERS, Context, Source, patient_get
from panoptes.sources.records import _not_us
from panoptes.sources.vehicles import COMPANY_WORDS
from panoptes.sources.works import same_person

ARC = "/arcgis/rest/services/"


@dataclass(frozen=True)
class Layer:
    where: str                           # 'Florida', 'Dallas (Texas)'
    state: str
    url: str
    owner: tuple[str, ...]               # the columns that name owners
    home: tuple[str, ...]                # the property's own address
    post: tuple[str, ...] = ()           # where the owner's post goes: their home, when they live elsewhere
    value: str = ""
    built: str = ""
    since: str = ""
    county: str = ""
    kind: str = ""
    mixed: bool = False                  # names are written 'John Smith' rather than 'SMITH JOHN'
    more: tuple[tuple[str, str], ...] = ()


LAYERS = (
    Layer("Florida", "FL", f"https://services9.arcgis.com/Gh9awoU677aKree0{ARC}Florida_Statewide_Cadastral/FeatureServer/0", ("OWN_NAME",),
          ("PHY_ADDR1", "PHY_CITY", "PHY_ZIPCD"), ("OWN_ADDR1", "OWN_ADDR2", "OWN_CITY", "OWN_STATE", "OWN_ZIPCD"), "JV", "ACT_YR_BLT", "SALE_YR1"),
    Layer("North Carolina", "NC", "https://services.nconemap.gov/secure/rest/services/NC1Map_Parcels/FeatureServer/1", ("ownname",),
          ("siteadd", "scity", "szip"), ("mailadd", "mcity", "mstate", "mzip"), "parval", "structyear", "saledate", "cntyname"),
    Layer("Wisconsin", "WI", f"https://services3.arcgis.com/n6uYoouQZW75n5WI{ARC}Wisconsin_Statewide_Parcels_DB/FeatureServer/0", ("OWNERNME1", "OWNERNME2"),
          ("SITEADRESS", "PLACENAME", "ZIPCODE"), ("PSTLADRESS",), "ESTFMKVALUE", "", "", "CONAME"),
    Layer("Massachusetts", "MA", f"https://services1.arcgis.com/hGdibHYSPO59RG1h{ARC}Massachusetts_Property_Tax_Parcels/FeatureServer/0", ("OWNER1",),
          ("SITE_ADDR", "CITY", "ZIP"), ("OWN_ADDR", "OWN_CITY", "OWN_STATE", "OWN_ZIP"), "TOTAL_VAL", "YEAR_BUILT", "LS_DATE", "", "USE_DESC",
          more=(("price_usd", "LS_PRICE"),)),
    Layer("Tennessee", "TN", f"https://services1.arcgis.com/YuVBSS7Y1of2Qud1{ARC}Tennessee_Property_Boundaries_Public_Use/FeatureServer/0", ("OWNER",),
          ("ADDRESS",), county="COUNTY_NAME"),
    Layer("Connecticut", "CT", f"https://services3.arcgis.com/3FL1kr7L4LvwA2Kb{ARC}Connecticut_CAMA_and_Parcel_Layer_2025/FeatureServer/0", ("Owner",),
          ("Location", "Property_City", "Property_Zip"), ("Mailing_Address", "Mailing_City", "Mailing_State", "Mailing_Zip"), "Assessed_Total", "AYB",
          "Sale_Date", "Town_Name", "State_Use_Description", more=(("bedrooms", "Number_of_Bedroom"),)),
    Layer("West Virginia", "WV", f"https://services.wvgis.wvu.edu{ARC}Planning_Cadastre/WV_Parcels/MapServer/0", ("FullOwnerName",),
          ("FullPhysicalAddress",), ("FullOwnerAddress",)),
    Layer("Arkansas", "AR", f"https://gis.arkansas.gov{ARC}FEATURESERVICES/Planning_Cadastre/FeatureServer/6", ("ownername",),
          ("adrlabel", "adrcity", "adrzip5"), (), "totalvalue", "", "", "county"),
    Layer("Montana", "MT", f"https://services.arcgis.com/qnjIrwR8z5Izc0ij{ARC}Montana_Cadastral_Framework/FeatureServer/1", ("OwnerName",),
          ("AddressLine1", "CityStateZip"), ("OwnerAddress1", "OwnerCity", "OwnerState", "OwnerZipCode"), "TotalValue", "", "", "CountyName", "PropType"),
    Layer("Idaho", "ID", f"https://services1.arcgis.com/CNPdEkvnGl65jCX8{ARC}Public_Idaho_Parcels_/FeatureServer/0", ("OWNER1", "OWNER2"),
          ("SITE_ADD", "SITE_CITY", "SITE_ZIP"), ("MAIL_ADD1", "MAIL_CITY", "MAIL_STATE", "MAIL_ZIP"), "VAL_TOTAL", "", "", "County"),
    Layer("Vermont", "VT", f"https://services1.arcgis.com/BkFxaEFNwHqX3tAw{ARC}FS_VCGI_OPENDATA_Cadastral_VTPARCELS_poly_standardized_parcels_SP_v1/FeatureServer/0",
          ("OWNER1", "OWNER2"), ("E911ADDR", "TNAME"), ("ADDRGL1", "CITYGL", "STGL", "ZIPGL"), "REAL_FLV", "", "", "", "DESCPROP"),
    Layer("Minnesota (counties with open data)", "MN", "https://enterprise.gisdata.mn.gov/aghost/rest/services/us_mn_state_mngeo/plan_parcels_open/FeatureServer/0",
          ("owner_name", "owner_more"), ("anumber", "st_name", "st_pos_typ", "postcomm", "zip"), ("own_add_l1", "own_add_l2", "own_add_l3"), "emv_total",
          "year_built", "sale_date", "co_name", mixed=True),
    Layer("Maricopa County (Phoenix, Arizona)", "AZ", f"https://services.arcgis.com/ykpntM6e3tHvzKRJ{ARC}Parcel_Data_View/FeatureServer/0", ("OwnerName",),
          ("PropertyFullStreetAddress", "PropertyCity", "PropertyZipCode"), ("OwnerAddressLine1", "OwnerCity", "OwnerState", "OwnerZipCode"), "", "", "DeedDate"),
    Layer("Harris County (Houston, Texas)", "TX", f"https://services.arcgis.com/su8ic9KbA7PYVxPS{ARC}Harris_County_Parcels/FeatureServer/1",
          ("owner_name_1", "owner_name_2", "owner_name_3"), ("site_str_num", "site_str_name", "site_str_sfx", "site_city", "site_zip"),
          ("mail_addr_1", "mail_city", "mail_state", "mail_zip"), "total_market_val", "", "new_owner_date"),
    Layer("Tarrant County (Fort Worth, Texas)", "TX", f"https://services5.arcgis.com/3ddLCBXe1bRt7mzj{ARC}Parcels_Public_Vview/FeatureServer/0", ("OWNER_NAME",),
          ("SITUS_ADDR", "CITYNAME", "Situs_ZipCode"), ("OWNER_ADDRESS", "OWNER_CITY_ST", "OWNER_ZIP_CODE"), "MARKET_VALUE", "YR_BUILT", "DEED_DATE"),
    Layer("Fulton County (Atlanta, Georgia)", "GA", f"https://services1.arcgis.com/AQDHTHDrZzfsFsB5{ARC}Tax_Parcels/FeatureServer/0", ("Owner",),
          ("Address",), ("OwnerAddr1", "OwnerAddr2")),
    Layer("DeKalb County (Georgia)", "GA", "https://dcgis.dekalbcountyga.gov/mapping/rest/services/TaxParcels/FeatureServer/0", ("OWNERNME1", "OWNERNME2"),
          ("SITEADDRESS",), ("PSTLADDRESS", "PSTLCITY", "PSTLSTATE", "PSTLZIP5"), "TOTAPR1"),
    Layer("Franklin County (Columbus, Ohio)", "OH", "https://gis.franklincountyohio.gov/hosting/rest/services/ParcelFeatures/Parcel_Features/MapServer/0",
          ("OWNERNME1", "OWNERNME2"), ("SITEADDRESS", "ZIPCD"), ("MAILNME1", "MAILNME2"), "TOTVALUEBASE", "RESYRBLT", "SALEDATE", "", "CLASSDSCRP"),
    Layer("Denver (Colorado)", "CO", f"https://services1.arcgis.com/zdB7qR0BtYrg0Xpl{ARC}ODC_PROP_PARCELS_A/FeatureServer/245", ("OWNER_NAME",),
          ("SITUS_ADDRESS_LINE1", "SITUS_CITY", "SITUS_STATE", "SITUS_ZIP"), ("OWNER_ADDRESS_LINE1", "OWNER_CITY", "OWNER_STATE", "OWNER_ZIP"),
          "APPRAISED_TOTAL_VALUE", "", "", "", "D_CLASS_CN"),
    Layer("Philadelphia (Pennsylvania)", "PA", f"https://services.arcgis.com/fLeGjb7u4uXqeF9q{ARC}PWD_PARCELS/FeatureServer/0", ("owner1", "owner2"), ("address",),
          kind="bldg_desc"),
    Layer("Detroit (Michigan)", "MI", f"https://services2.arcgis.com/PpbvckyUgaYqseNQ{ARC}Detroit_MP_Parcel_Authoritative/FeatureServer/0",
          ("taxpayer_1",), ("address", "zip_code"), (), "", "year_built", "sale_date", "", "property_class_description", more=(("price_usd", "sale_price"),)),
)
# what stands after an owner's name and isn't part of it
TAIL = re.compile(r"\b(?:ET ?AL|ET ?UX|ETUX|ET ?VIR|ETVIR|TRUSTEES?|TTEES?|TRS?|CO-?TR\w*|(?:LIVING|FAMILY|REVOCABLE|REV|IRREVOCABLE|LIV|FAM)(?: .*)?|TRUST|ESTATE(?: OF)?|"
                  r"LIFE EST\w*|L/?E|JTWROS|JT ?TEN|JT|H/?W|W/?H|HUSBAND|WIFE|HEIRS?|DECEASED|C/O.*|%.*|JR|SR|II|III|IV)\b\.?", re.I)


def owners(raw: str, mixed: bool = False) -> list[str]:
    """The people named on a deed, first name first: 'SMITH JOHN R & JANICE L' -> ['John R Smith', 'Janice L Smith']."""
    text = " ".join(str(raw or "").split())
    if not text or COMPANY_WORDS.search(text):
        return []
    family, out = "", []
    for i, part in enumerate(re.split(r"\s*(?:&|;|\+|\bAND\b)\s*", text, flags=re.I)):
        part = " ".join(TAIL.sub(" ", part).split()).strip(" ,.-")
        if not part:
            continue
        if "," in part:
            family, _, rest = (x.strip() for x in part.partition(","))
        elif mixed:
            rest, _, family = part.rpartition(" ")
        else:
            words = part.split()
            if i and family and (len(words) == 1 or len(words) == 2 and len(words[1].rstrip(".")) == 1):
                rest = part                                 # '& JANICE L': the family name stands once
            else:
                family, rest = words[0], " ".join(words[1:])
        if rest and family:
            out.append(f"{rest} {family}".title())
    return list(dict.fromkeys(out))


def _like(words: list[str], layer: Layer, columns=None) -> str:
    first, last = words[0].replace("'", "''"), words[-1].replace("'", "''")
    out = []
    for c in columns or layer.owner:
        if layer.mixed:
            out += [f"UPPER({c}) LIKE '{first} %{last}%'"]
        else:
            out += [f"{c} LIKE '{last} {first}%'", f"{c} LIKE '{last}, {first}%'", f"{c} LIKE '{last},{first}%'", f"{c} LIKE '{last} %& {first}%'"]
    return " OR ".join(out)


def joined(row: dict, columns) -> str:
    out: list[str] = []
    for c in columns:
        v = " ".join(str(row.get(c) if row.get(c) is not None else "").split()).strip(" ,")
        if not v or v in ("0", "None", "<Null>"):
            continue
        if re.fullmatch(r"\d+(\.0)?", v) and c.lower().endswith(("num", "number")):
            v = v.removesuffix(".0")
        v = re.sub(r"(\d)(St|Nd|Rd|Th)\b", lambda m: m[1] + m[2].lower(), v.title()) if v.isupper() and len(v) > 2 else v
        glue = out and (re.search(r"(_name|_typ|_sfx)$", c) and not c.startswith(("OWNER", "co_")))
        if glue:
            out[-1] += " " + v
        elif not out or v.lower() not in out[-1].lower():       # some layers repeat the town in the street column
            out.append(v)
    return ", ".join(out)


def when(value) -> str:
    """Layers give dates as milliseconds, as '20250314', as '6/23/1989' or as a year."""
    if isinstance(value, (int, float)) and abs(value) > 10 ** 8:
        try:
            return (dt.datetime(1970, 1, 1) + dt.timedelta(milliseconds=value)).date().isoformat()
        except OverflowError:
            return ""
    v = str(value or "").split(" ")[0]
    if re.fullmatch(r"(19|20)\d{6}", v):
        return f"{v[:4]}-{v[4:6]}-{v[6:]}"
    if m := re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{4})", v):
        return f"{m[3]}-{int(m[1]):02}-{int(m[2]):02}"
    return v if re.fullmatch(r"(19|20)\d\d", v) else ""


async def ask(ctx: Context, layer: Layer, where: str, limit: int = 25) -> tuple[list[dict], bool]:
    """(rows, whether there are more)."""
    r = await patient_get(ctx, layer.url + "/query", params={
        "where": where, "outFields": "*", "returnGeometry": "false", "resultRecordCount": limit, "f": "json"}, headers=API_HEADERS, timeout=80)
    r.raise_for_status()
    d = r.json()
    if "error" in d:
        raise ValueError(str(d["error"])[:120])
    return [f["attributes"] for f in d.get("features") or []], bool(d.get("exceededTransferLimit"))


def describe(layer: Layer, row: dict) -> dict:
    """What a row says, the same way for every layer."""
    home = re.sub(r"^(\D+?) (\d+)$", r"\2 \1", joined(row, layer.home))         # Tennessee writes 'Main St 12'
    home = re.sub(rf"\b{layer.state.title()}(?= \d{{5}})", layer.state, home)
    if home and not re.search(rf"\b{layer.state}\b", home):
        home += f", {layer.state}"
    worth = row.get(layer.value) if layer.value else None
    try:
        worth = int(float(worth)) or None
    except (TypeError, ValueError):
        worth = None
    built = str(row.get(layer.built) or "")[:4] if layer.built else ""
    return {"home": home, "post": joined(row, layer.post), "value_usd": worth, "built": built if re.fullmatch(r"(17|18|19|20)\d\d", built) else None,
            "since": when(row.get(layer.since)) if layer.since else "", "county": str(row.get(layer.county) or "").title() if layer.county else "",
            "kind": str(row.get(layer.kind) or "").capitalize() if layer.kind else "",
            **{k: row.get(c) for k, c in layer.more if row.get(c) not in (None, 0, "")}}


class PropertyOwnersSource(Source):
    name = "us-property"
    country = "US"
    kinds = ("name",)
    stage = "enrich"
    description = ("Homes and land by owner in the United States, from the registers themselves: all of Florida, North Carolina, Wisconsin, Massachusetts, "
                   "Tennessee, Connecticut, West Virginia, Arkansas, Montana, Idaho and Vermont, much of Minnesota, and the counties or cities of Phoenix, "
                   "Houston, Fort Worth, Atlanta, Columbus, Denver, Philadelphia and Detroit: address, where the owner's post goes, co-owner, value")

    async def search(self, entity: Entity, ctx: Context):
        words = [w for w in (re.sub(r"[^A-Z\-']", "", w) for w in plain(entity.value).upper().split()) if w]
        if len(words) < 2 or len(words[0]) < 2 or len(words[-1]) < 2 or _not_us(ctx):
            return
        failed, crowded = [], []

        async def one(layer: Layer):
            try:
                rows, more = await ask(ctx, layer, _like(words, layer))
            except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
                failed.append(layer.where)
                return []
            if more:
                crowded.append(layer.where)
            return self._read(layer, rows, entity)
        for i, fut in enumerate(asyncio.as_completed([one(x) for x in LAYERS])):
            found = await fut
            ctx.progress(self.name, entity, i + 1, len(LAYERS))
            for f in found:
                yield f
        if failed:
            ctx.log(f"{self.name}: no answer from {', '.join(sorted(failed))}", "warning")
        if crowded:
            ctx.log(f"{self.name}: more than 25 homes under this name in {', '.join(sorted(crowded))}; add a middle name or a town to tell them apart")

    def _read(self, layer: Layer, rows: list[dict], e: Entity) -> list[Finding]:
        homes: dict[tuple, tuple] = {}
        for row in rows:
            people = [p for c in layer.owner for p in owners(row.get(c), layer.mixed)]
            who = next((p for p in people if same_person(p, e.value) and not other_middle(e.value, p)), None)
            if who:
                d = describe(layer, row)
                homes.setdefault((who, d["home"] or d["post"]), (d, [p for p in people if p != who]))
        out = []
        for (who, _), (d, others) in homes.items():
            full = len(e.value.split()) > 2 and len(who.split()) > 2
            conf = 0.55 if full else 0.42 if len(homes) <= 4 else 0.3
            data = {k: v for k, v in {"person": who, "country": "United States", "location": d["home"], "post_goes_to": d["post"], "owned_with": ", ".join(others[:3]),
                                      "value_usd": d["value_usd"], "built": d["built"], "since": d["since"], "county": d["county"],
                                      "price_usd": d.get("price_usd"), "bedrooms": d.get("bedrooms"), "note": "name match"}.items() if v}
            bits = [who, d["home"], d["kind"], f"worth ${d['value_usd']:,}" if d["value_usd"] else "", f"with {', '.join(others[:2])}" if others else "",
                    f"since {d['since']}" if d["since"] else ""]
            out.append(Finding(category="record", title=f"Home or land owned, {layer.where}", value=" · ".join(b for b in bits if b)[:400], url=layer.url,
                               source=self.name, target=e, confidence=conf, data=data))
            # where the owner's post goes is where they live; the property itself may be let
            lives = d["post"] or d["home"]
            if re.match(r"\s*\d+\s+\S*[A-Za-z]{2}", lives):
                out.append(Finding(category="address", title="Address (property owner)", value=lives, url=layer.url, source=self.name, target=e,
                                   confidence=round(conf - 0.04, 3), data={**data, "location": lives}))
        return out
