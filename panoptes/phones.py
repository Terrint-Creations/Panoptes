"""Is this string of digits a phone number? Pages are full of numbers that aren't: product and part codes, order and
invoice numbers, ISBNs and barcodes, dates, prices, IDs in links. Every reader of pages asks here before it calls a
number a phone, and a search for a number only counts a page where the number stands on its own."""
from __future__ import annotations

import re

# words that, just before a number, say what kind of number it is
NOT_PHONE_BEFORE = re.compile(
    r"(?:sku|item|art(?:icle|ikel)?|art\.?\s*nr|part|model|mod|ref(?:erence)?|order|invoice|receipt|tracking|serial|"
    r"s/n|sn|isbn|issn|ean|upc|gtin|asin|mpn|product|prod|catalog(?:ue)?|cat|lot|batch|id|no|nr|number|vörunúmer|"
    r"kennitala|kt|vat|tax|reg(?:istration)?|account|acct|iban|swift|bic|zip|postal|postcode|code|pin|version|ver|v|"
    r"build|patent|case|ticket|doi|pmid|issue|vol|page|pp|price|qty|quantity|stock|kr|isk|usd|eur|gbp|nok|sek|dkk|"
    r"\$|€|£|#)\s*[:#.\-]?\s*$", re.I)
PHONE_BEFORE = re.compile(r"(?:phone|tel(?:ephone|efon|éfono|efone)?|mobile|mob|cell|gsm|sími|simi|farsími|puh(?:elin)?|"
                          r"handy|whatsapp|call|ring|hringdu|fax|contact|kontakt)\s*[:.\-]?\s*$", re.I)
NOT_PHONE_AFTER = re.compile(r"^\s*(?:kr|isk|usd|eur|gbp|nok|sek|dkk|%|€|\$|£|pcs|stk|units?|mm|cm|kg|g|mb|gb|tb|"
                             r"px|views?|likes?|followers?|downloads?|points?|pts)\b", re.I)
DATE = re.compile(r"^(?:\d{4}[\-./]\d{1,2}[\-./]\d{1,2}|\d{1,2}[\-./]\d{1,2}[\-./]\d{2,4})$")
IP = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")


def _ean_ok(d: str) -> bool:
    """A barcode (EAN-8/12/13, UPC) whose check digit adds up."""
    if len(d) not in (8, 12, 13):
        return False
    body, check = d[:-1], int(d[-1])
    weights = (3, 1) if len(body) % 2 else (1, 3)
    total = sum(int(c) * weights[i % 2] for i, c in enumerate(body))
    return (10 - total % 10) % 10 == check


def _boring(d: str) -> bool:
    """'0000000', '1234567', '1111111': placeholders, not numbers anyone has."""
    return len(set(d)) <= 2 or d in "01234567890123456789" or d in "98765432109876543210"


def plausible(raw: str, before: str = "", after: str = "", region: str | None = None) -> bool:
    """Could `raw`, found between `before` and `after` on a page, be somebody's phone number?"""
    s = raw.strip()
    d = re.sub(r"\D", "", s)
    if not 7 <= len(d) <= 15 or DATE.match(s) or IP.match(s) or _boring(d):
        return False
    if re.search(r"[A-Za-z]", s) or re.search(r"\d[.,]\d{1,2}$", s) and "+" not in s:
        return False                                         # 'AB-1234567', '1 234 567,00' (a price)
    labelled = bool(PHONE_BEFORE.search(before[-30:]))
    if not labelled and NOT_PHONE_BEFORE.search(before[-25:]):
        return False
    if NOT_PHONE_AFTER.match(after[:12]):
        return False
    if re.search(r"[\w/#=\-]$", before[-1:] or " ") or re.match(r"^[\w/\-]", after[:1] or " "):
        return False                                         # part of a longer code or a link: 'X-1234567', '1234567/2'
    if not s.startswith("+") and not labelled and (_ean_ok(d) or d.startswith(("978", "979")) and len(d) == 13):
        return False                                         # a barcode or an ISBN
    return valid(s, region, lenient=labelled)


def valid(s: str, region: str | None = None, lenient: bool = False) -> bool:
    """Does the numbering plan allow it? With a country code it must be a real number there; without one, it must be
    one in the region we think the subject is in, or (for a number labelled 'phone') a possible one anywhere."""
    try:
        import phonenumbers
    except ImportError:
        return True
    try:
        if s.strip().startswith("+") or s.strip().startswith("00"):
            n = phonenumbers.parse("+" + re.sub(r"\D", "", s).removeprefix("00") if s.strip().startswith("00") else s, None)
            return phonenumbers.is_valid_number(n)
        if region:
            n = phonenumbers.parse(s, region)
            if phonenumbers.is_valid_number(n):
                return True
        return lenient and 7 <= len(re.sub(r"\D", "", s)) <= 12
    except Exception:
        return False


def find(text: str, region: str | None = None, labelled_only: bool = False) -> list[str]:
    """The phone numbers in a piece of text, as written."""
    out = []
    for m in re.finditer(r"(?<![\w+])(\+?\(?\d[\d\s\-().]{5,18}\d)(?!\w)", text):
        raw = m.group(1).strip()
        before, after = text[max(0, m.start() - 30):m.start()], text[m.end():m.end() + 12]
        if labelled_only and not PHONE_BEFORE.search(before):
            continue
        if plausible(raw, before, after, region):
            out.append(raw)
    return list(dict.fromkeys(out))


def mentions(text: str, number: str, region: str | None = None) -> bool:
    """Does the text show this number as a number of its own, in any usual writing of it? '5551234' inside
    'SKU 9555123401' or 'product/55512345' doesn't count."""
    forms = writings(number, region)
    for f in forms:
        for m in re.finditer(re.escape(f), text):
            before, after = text[max(0, m.start() - 25):m.start()], text[m.end():m.end() + 12]
            if re.search(r"[\w]$", before[-1:] or " ") or re.match(r"^\w", after[:1] or " "):
                continue
            if before[-1:] in "/=#-" and not PHONE_BEFORE.search(before):
                continue                                     # an ID in a link or a code
            if NOT_PHONE_BEFORE.search(before) and not PHONE_BEFORE.search(before):
                continue
            return True
    return False


def writings(number: str, region: str | None = None) -> list[str]:
    """'+354 555 1234' is also written '+3545551234', '555 1234', '555-1234' and '5551234'."""
    out = {number.strip()}
    digits = re.sub(r"\D", "", number)
    try:
        import phonenumbers
        n = phonenumbers.parse(number, None if number.strip().startswith("+") else (region or "US"))
        for fmt in (phonenumbers.PhoneNumberFormat.E164, phonenumbers.PhoneNumberFormat.INTERNATIONAL,
                    phonenumbers.PhoneNumberFormat.NATIONAL):
            out.add(phonenumbers.format_number(n, fmt))
        nat = str(n.national_number)
        out |= {nat, phonenumbers.format_number(n, phonenumbers.PhoneNumberFormat.NATIONAL).replace(" ", "-")}
    except Exception:
        out.add(digits)
    return sorted((f for f in out if len(re.sub(r"\D", "", f)) >= 7), key=len, reverse=True)


def region_for(number: str, hints: list[str | None]) -> str | None:
    """Which country a number without a country code belongs to: the first hinted country where it is a real number.
    None when none of them fits: better to say 'unknown' than to call an Icelandic number American."""
    if number.strip().startswith("+"):
        return None
    try:
        import phonenumbers
    except ImportError:
        return next((h for h in hints if h), None)
    for h in dict.fromkeys(h.upper() for h in hints if h):
        try:
            if phonenumbers.is_valid_number(phonenumbers.parse(number, h)):
                return h
        except Exception:
            continue
    return None
