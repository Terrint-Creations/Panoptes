"""National ID numbers and bank account numbers (IBAN), read on this computer: the number itself says when and as what somebody was
registered. A person's number is never sent anywhere. A company's number is looked up in the company register."""
from __future__ import annotations

import datetime as dt
import re

import httpx

from panoptes.models import Entity, Finding
from panoptes.sources.base import Context, Source

COUNTRIES = {"IS": "Iceland", "SE": "Sweden", "NO": "Norway", "DK": "Denmark", "FI": "Finland", "EE": "Estonia", "LT": "Lithuania",
             "LV": "Latvia", "PL": "Poland", "GB": "Britain", "IE": "Ireland", "DE": "Germany", "NL": "the Netherlands", "BE": "Belgium",
             "FR": "France", "ES": "Spain", "PT": "Portugal", "IT": "Italy", "AT": "Austria", "CH": "Switzerland", "CZ": "Czechia",
             "SK": "Slovakia", "HU": "Hungary", "RO": "Romania", "BG": "Bulgaria", "GR": "Greece", "HR": "Croatia", "SI": "Slovenia",
             "LU": "Luxembourg", "MT": "Malta", "CY": "Cyprus", "FO": "the Faroe Islands", "GL": "Greenland", "LI": "Liechtenstein",
             "TR": "Turkey", "UA": "Ukraine", "RS": "Serbia", "CN": "China", "TW": "Taiwan", "HK": "Hong Kong", "IN": "India", "MX": "Mexico",
             "LK": "Sri Lanka", "CL": "Chile", "KR": "South Korea", "MY": "Malaysia", "ID": "Indonesia", "ZA": "South Africa",
             "YU": "the former Yugoslavia", "TH": "Thailand", "PK": "Pakistan", "EG": "Egypt", "BR": "Brazil", "AR": "Argentina", "KZ": "Kazakhstan",
             "KW": "Kuwait", "VN": "Vietnam", "US": "the United States", "CA": "Canada", "AE": "the United Arab Emirates"}


def _date(y: int, m: int, d: int) -> str | None:
    try:
        day = dt.date(y, m, d)
    except ValueError:
        return None
    return day.isoformat() if 1880 < y and day <= dt.date.today() else None


def _sum(digits: str, weights) -> int:
    return sum(int(a) * b for a, b in zip(digits, weights))


def _luhn(digits: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(digits)):
        n = int(c) * (1 + i % 2)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _baltic(n: str) -> bool:
    """The check digit Estonia and Lithuania share."""
    r = _sum(n, (1, 2, 3, 4, 5, 6, 7, 8, 9, 1)) % 11
    if r == 10:
        r = _sum(n, (3, 4, 5, 6, 7, 8, 9, 1, 2, 3)) % 11
    return r % 10 == int(n[10])


def readings(value: str) -> list[dict]:
    """Every national ID number `value` can be: country, type, and what it says. Only numbers whose check digits add up (Denmark's
    haven't had one since 2007)."""
    v = value.strip().upper()
    n, out = re.sub(r"\D", "", v), []

    def add(cc: str, kind: str, born: str | None = None, sex: str = "", checked: bool = True, what: str = "person"):
        out.append({"country": cc, "type": kind, "born": born, "sex": sex, "checked": checked, "what": what})
    if re.fullmatch(r"\d{6}[- ]?\d{4}", v):
        d, m, y = int(n[:2]), int(n[2:4]), int(n[4:6])
        century = {"8": 1800, "9": 1900, "0": 2000}.get(n[9])
        if century and _sum(n, (3, 2, 7, 6, 5, 4, 3, 2, 1)) % 11 == 0:
            if born := _date(century + y, m, d):
                add("IS", "kennitala", born)
            elif d > 40 and (founded := _date(century + y, m, d - 40)):
                add("IS", "company kennitala", founded, what="company")
        this = dt.date.today().year
        if _luhn(n):
            yy, mm, dd = d, m, y - 60 if y > 60 else y
            born = next((b for c in (2000, 1900) if c + yy <= this and (b := _date(c + yy, mm, dd))), None)
            if born:
                add("SE", "samordningsnummer" if y > 60 else "personnummer", born, "male" if int(n[8]) % 2 else "female")
        seventh = int(n[6])
        c = 1900 if seventh < 4 else (2000 if y < 37 else 1900) if seventh in (4, 9) else (2000 if y < 58 else 1800)
        if "-" in v and (born := _date(c + y, m, d)):
            add("DK", "CPR number", born, "male" if int(n[9]) % 2 else "female", checked=False)
    if re.fullmatch(r"(19|20)\d{6}[- ]?\d{4}", v) and _luhn(n[2:]):
        day = int(n[6:8])
        if born := _date(int(n[:4]), int(n[4:6]), day - 60 if day > 60 else day):
            add("SE", "personnummer", born, "male" if int(n[10]) % 2 else "female")
    if m := re.fullmatch(r"(\d{2})(\d{2})(\d{2})([-+A-FU-Y])(\d{3})([0-9A-Y])", v):
        c = 1800 if m[4] == "+" else 2000 if m[4] in "ABCDEF" else 1900
        if "0123456789ABCDEFHJKLMNPRSTUVWXY"[int(m[1] + m[2] + m[3] + m[5]) % 31] == m[6] and (
                born := _date(c + int(m[3]), int(m[2]), int(m[1]))):
            add("FI", "henkilötunnus", born, "male" if int(m[5]) % 2 else "female")
    if re.fullmatch(r"\d{6}[ -]?\d{5}", v):
        a = (11 - _sum(n, (3, 7, 6, 1, 8, 9, 4, 5, 2)) % 11) % 11
        b = (11 - (_sum(n, (5, 4, 3, 2, 7, 6, 5, 4, 3)) + 2 * a) % 11) % 11
        if f"{a}{b}" == n[9:]:
            d, m, y, i = int(n[:2]), int(n[2:4]), int(n[4:6]), int(n[6:9])
            c = 1900 if i < 500 else 1800 if i < 750 and y >= 54 else 2000 if y < 40 else 1900
            if born := _date(c + y, m, d - 40 if d > 40 else d):
                add("NO", "D-number" if d > 40 else "fødselsnummer", born, "male" if int(n[8]) % 2 else "female")
        if _sum(n, (1, 3, 7, 9, 1, 3, 7, 9, 1, 3, 1)) % 10 == 0:
            y, m, d = int(n[:2]), int(n[2:4]), int(n[4:6])
            if born := _date({0: 1900, 1: 2000, 4: 1800}.get(m // 20, 0) + y, m % 20, d):
                add("PL", "PESEL", born, "male" if int(n[9]) % 2 else "female")
        if n[0] in "123456" and _baltic(n):
            if born := _date(1800 + 100 * ((int(n[0]) - 1) // 2) + int(n[1:3]), int(n[3:5]), int(n[5:7])):
                for cc, kind in (("EE", "isikukood"), ("LT", "asmens kodas")):
                    add(cc, kind, born, "male" if int(n[0]) % 2 else "female")
        if "-" in v and n[6] in "012" and (1101 - _sum(n, (1, 6, 3, 7, 9, 10, 5, 8, 4, 2))) % 11 == int(n[10]):
            if born := _date(1800 + 100 * int(n[6]) + int(n[4:6]), int(n[2:4]), int(n[:2])):
                add("LV", "personas kods", born)
    from panoptes.idworld import world_readings
    return out + world_readings(v if value.strip() != value.strip().lower() else value.strip())


def valid_iban(value: str) -> bool:
    v = re.sub(r"[\s\-]", "", value).upper()
    return bool(re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", v)) and \
        int("".join(str(int(c, 36)) for c in v[4:] + v[:4])) % 97 == 1


# where the bank is in an IBAN, and the banks that are plain from it
BANK_AT = {"IS": (4, 8), "NO": (4, 8), "DK": (4, 8), "SE": (4, 7), "FI": (4, 7), "DE": (4, 12), "GB": (4, 8), "NL": (4, 8), "IE": (4, 8),
           "FR": (4, 9), "ES": (4, 8), "IT": (5, 10), "BE": (4, 7), "AT": (4, 9), "CH": (4, 9), "PL": (4, 12), "EE": (4, 6),
           "LT": (4, 9), "LV": (4, 8), "PT": (4, 8), "CZ": (4, 8)}
BANKS = {"IS01": "Landsbankinn", "IS03": "Arion banki", "IS05": "Íslandsbanki", "NLINGB": "ING", "NLRABO": "Rabobank",
         "NLABNA": "ABN AMRO", "NLBUNQ": "bunq", "NLTRIO": "Triodos Bank", "NLASNB": "ASN Bank", "NLKNAB": "Knab",
         "GBBARC": "Barclays", "GBHBUK": "HSBC", "GBLOYD": "Lloyds", "GBNWBK": "NatWest", "GBMONZ": "Monzo", "GBREVO": "Revolut",
         "GBSRLG": "Starling", "GBTRWI": "Wise", "BE967": "Wise", "LT32500": "Revolut", "LT36500": "Revolut", "IEREVO": "Revolut",
         "IEAIBK": "AIB", "IEBOFI": "Bank of Ireland", "DE10011001": "N26", "SE800": "Swedbank", "SE500": "SEB", "SE600": "Handelsbanken",
         "SE300": "Nordea", "EE22": "Swedbank", "EE10": "SEB", "EE77": "LHV", "LVHABA": "Swedbank", "LVUNLA": "SEB"}


class IdNumberSource(Source):
    name = "id-numbers"
    kinds = ("id-number", "iban")
    description = ("National ID numbers of 45 countries on every continent (Iceland and the Nordic countries to China, India, Brazil, South Africa and the United "
                   "States) and IBANs, read on this computer: birth date, sex, place of issue, country, bank. Nothing is sent out, except that a company's number is "
                   "looked up in the company register of Iceland or Brazil")

    def _f(self, e, cat, title, value, conf=0.97, pivots=(), url=None, **data) -> Finding:
        return Finding(category=cat, title=title, value=value, url=url, source=self.name, target=e, confidence=conf,
                       pivots=list(pivots), data={k: v for k, v in data.items() if v})

    async def search(self, entity: Entity, ctx: Context):
        number = entity.value
        if entity.kind == "iban":
            v = re.sub(r"[\s\-]", "", number).upper()
            if not valid_iban(v):
                yield self._f(entity, "record", "IBAN", "The check digits don't add up: there is a typing mistake in it")
                return
            a, b = BANK_AT.get(v[:2], (4, 8))
            code = v[a:b]
            bank = next((name for k, name in BANKS.items() if k[:2] == v[:2] and code.startswith(k[2:])), "")
            yield self._f(entity, "record", "Bank account", f"{bank or 'bank code ' + code}, {COUNTRIES.get(v[:2], v[:2])}", bank_code=code)
            if v[:2] != "IS" or len(v) != 26:
                return
            number = f"{v[16:22]}-{v[22:]}"                       # an Icelandic IBAN ends in its owner's kennitala
            yield self._f(entity, "record", "Account holder's kennitala", number, pivots=[Entity("id-number", number)])
            return
        found = readings(number)
        if not found:
            yield self._f(entity, "record", "ID number", "Not a number Panoptes knows, or a typing mistake in it", 0.9)
            return
        sure = sum(x["checked"] for x in found)
        for x in found:
            conf = (0.95 if sure == 1 else 0.7) if x["checked"] else 0.2 if sure else 0.6
            firm = x["what"] == "company"
            yield self._f(entity, "record", "ID number", f"{x['type']}, {COUNTRIES[x['country']]}", conf,
                          note="; ".join(v for v in (x.get("note"), "" if x["checked"] else "fits the form, which has no check digit to prove it") if v))
            if x["born"]:
                yield self._f(entity, "record" if firm else "profile", "Registered" if firm else f"Born ({x['type']})", x["born"], conf)
            if x.get("place"):
                yield self._f(entity, "profile", f"Place in the number ({x['type']})", x["place"], conf, country=COUNTRIES[x["country"]])
            if x["sex"]:
                yield self._f(entity, "profile", "Sex in the register", x["sex"], conf)
            if firm and x["country"] == "BR":
                async for f in self._brazil(re.sub(r"\D", "", number), entity, ctx):
                    yield f
            elif firm and x["country"] == "IS":
                async for f in self._company(re.sub(r"\D", "", number), entity, ctx):
                    yield f

    async def _brazil(self, cnpj: str, e: Entity, ctx: Context):
        """A Brazilian company, its address, phone and partners, from the open copy of the federal register."""
        from panoptes.sources.base import API_HEADERS, patient_get
        try:
            r = await patient_get(ctx, f"https://brasilapi.com.br/api/cnpj/v1/{cnpj}", headers=API_HEADERS, timeout=30)
            d = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            return
        if not d.get("razao_social"):
            return
        url = f"https://brasilapi.com.br/api/cnpj/v1/{cnpj}"
        street = " ".join(str(d.get(k) or "").strip() for k in ("descricao_tipo_de_logradouro", "logradouro")).strip()
        where = ", ".join(x for x in (street, str(d.get("numero") or ""), d.get("bairro") or "", d.get("municipio") or "", d.get("uf") or "", "Brazil") if x)
        yield self._f(e, "company", "Brazilian company (register)", d["razao_social"], 0.97, [Entity("company", d["razao_social"])], url, trading_name=d.get("nome_fantasia"),
                      founded=d.get("data_inicio_atividade"), status=d.get("descricao_situacao_cadastral"), activity=d.get("cnae_fiscal_descricao"))
        yield self._f(e, "location", "Company address (Brazilian register)", where, 0.95, [Entity("location", where)], url)
        if d.get("email"):
            yield self._f(e, "email", "Company email (Brazilian register)", d["email"].lower(), 0.9, [Entity("email", d["email"].lower())], url)
        for k in ("ddd_telefone_1", "ddd_telefone_2"):
            digits = re.sub(r"\D", "", str(d.get(k) or ""))
            if len(digits) in (10, 11):
                phone = f"+55 {digits[:2]} {digits[2:]}"
                yield self._f(e, "phone", "Company phone (Brazilian register)", phone, 0.9, [Entity("phone", phone)], url)
        for p in (d.get("qsa") or [])[:20]:
            who = str(p.get("nome_socio") or "").title()
            if who:
                yield self._f(e, "relationship", "Partner (Brazilian register)", who, 0.9, [Entity("name", who)] if p.get("identificador_de_socio") == 2 else [], url,
                              role=p.get("qualificacao_socio"), since=p.get("data_entrada_sociedade"), age=p.get("faixa_etaria"))

    async def _company(self, kt: str, e: Entity, ctx: Context):
        from panoptes.sources.registries import HEADERS, IcelandRegistrySource, _text, parse_is_company
        url = f"{IcelandRegistrySource.BASE}/leit/kennitala/{kt}"
        try:
            page = _text(await ctx.get(url, headers=HEADERS, timeout=25, follow_redirects=True))
        except httpx.HTTPError:
            return
        m = re.search(r"<h1[^>]*>\s*([^<(]+?)\s*(?:\((\d{10})\))?\s*</h1>", page)
        if m and len(m[1]) > 2:
            info = parse_is_company(page)
            yield self._f(e, "company", "Icelandic company (register)", f"{m[1]} (kt. {kt})", 0.97, [Entity("company", m[1])], url,
                          legal_address=info.get("legal_address"), form=info.get("form"))
