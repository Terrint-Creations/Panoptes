"""US people-search records (ThatsThem): who an email address or phone number is registered to, and what the
public-records brokers hold on a person - aliases, age and birth month, current and past addresses, relatives.

Most US people-search sites refuse visitors from outside the US outright; ThatsThem doesn't, and it answers three
questions: a name (with every matching person), an email (reverse lookup) and a phone number (reverse lookup). The
pages are opened in the local browser (they sit behind a bot check).

Confidence follows the evidence: an email or phone shown in full on exactly one record is strong; a name match is
only a lead unless the record's places agree with where the subject is already known to live, because a name
alone matches many people.
"""
from __future__ import annotations

import html as htmlmod
import re
from urllib.parse import quote

from panoptes.models import Entity, Finding
from panoptes.sources.base import Context, Source

SITE = "https://thatsthem.com"
STOP = {"Phone Numbers:", "Current Address:", "Previous Addresses:", "Email Addresses:", "Family:", "Home Facts",
        "View Profile Details", "Demographics", "Reveal complete phone numbers now →",
        "Uncover full current and past addresses now →", "Search for all social and dating profiles now →"}


def _lines(fragment: str) -> list[str]:
    t = re.sub(r"<script.*?</script>|<style.*?</style>|<svg.*?</svg>", " ", fragment, flags=re.S)
    t = htmlmod.unescape(re.sub(r"<[^>]+>", "\n", t))
    return [re.sub(r"\s+", " ", x).strip() for x in t.splitlines() if x.strip()]


def parse_records(page: str) -> list[dict]:
    """Each person card on a ThatsThem results page."""
    out = []
    for chunk in re.split(r'<div class="record\b', page)[1:]:
        h2 = re.search(r"<h2[^>]*>(.*?)</h2>", chunk, re.S)
        name = _lines(h2.group(1))[0] if h2 and _lines(h2.group(1)) else None
        if not name:
            continue
        lines = _lines(chunk)
        rec: dict = {"name": name, "aliases": [], "phones": [], "emails": [], "family": [], "previous": []}
        section = None
        i = 0
        while i < len(lines):
            x = lines[i]
            if x == "Known as:":
                section = "aliases"
            elif x.startswith(("Lives in ", "Lived in ")):
                rec["lives_in"] = x.split(" in ", 1)[1]
                section = None
            elif x.startswith("Born "):
                rec["born"] = re.sub(r"\s*\(.*", "", x[5:]).strip()
                age = re.search(r"\((\d+) years old\)", x)
                rec["age"] = int(age.group(1)) if age else None
                section = None
            elif x == "Deceased":
                rec["deceased"] = True
            elif x == "Phone Numbers:":
                section = "phones"
            elif x == "Email Addresses:":
                section = "emails"
            elif x == "Family:":
                section = "family"
            elif x == "Current Address:":
                if i + 2 < len(lines) and re.search(r"\b[A-Z]{2} \d{5}", lines[i + 2]):
                    rec["address"] = f"{lines[i + 1]}, {lines[i + 2]}"
                    i += 2
                section = None
            elif x == "Previous Addresses:":
                section = "previous"
            elif x in STOP or x.startswith(("Last updated", "Run Full")):
                section = None
            elif section == "aliases" and x != "•":
                rec["aliases"].append(x)
            elif section == "phones" and re.fullmatch(r"\d{3}-\d{3}-\d{4}", x):
                rec["phones"].append(x)            # only the numbers shown in full
            elif section == "emails" and re.fullmatch(r"[\w.+\-]+@[\w\-]+\.[\w.\-]+", x):
                rec["emails"].append(x.lower())
            elif section == "family" and len(x.split()) >= 2 and x[:1].isupper():
                rec["family"].append(x)
            elif section == "previous" and i + 1 < len(lines) and re.search(r"\b[A-Z]{2} \d{5}", lines[i + 1]):
                if re.match(r"\d", x):              # only full street addresses
                    rec["previous"].append(f"{x}, {lines[i + 1]}")
                i += 1
            i += 1
        out.append(rec)
    return out


def us_phone(value: str) -> str | None:
    """The 10-digit US number, or None for any other country's (a '+354' number can have ten digits too)."""
    try:
        import phonenumbers
        n = phonenumbers.parse(value, "US")
        if phonenumbers.region_code_for_number(n) != "US":
            return None
        digits = str(n.national_number)
    except Exception:
        return None
    return digits if len(digits) == 10 else None


class USPeopleSource(Source):
    name = "us-people"
    slow = True
    kinds = ("name", "email", "phone")
    stage = "enrich"
    description = ("US people-search records (ThatsThem): who an email or phone is registered to; a person's aliases, "
                   "birth month, addresses and relatives")

    async def search(self, entity: Entity, ctx: Context):
        from panoptes import browser
        if not browser.available(ctx.config):
            return
        if entity.kind == "phone":
            digits = us_phone(entity.value)
            if not digits:
                return
            url = f"{SITE}/phone/{digits}"
        elif entity.kind == "email":
            url = f"{SITE}/email/{quote(entity.value.strip().lower(), safe='@')}"
        else:
            cc = ctx.knowledge.country_code() if ctx.knowledge else None
            parts = entity.value.split()
            if (cc or "").upper() != "US" or len(parts) < 2:
                return                 # a name alone, anywhere: thousands of American namesakes
            if ctx.report and str(entity) in ctx.report.meta.get("speculative", []):
                return
            url = f"{SITE}/name/{quote(parts[0])}-{quote(parts[-1])}"
        got = await browser.through_wall(ctx, url, budget_key="us-people-budget", budget=12, timeout=40)
        if not got or got[0] >= 400:
            return
        records = parse_records(got[2])
        for f in self._findings(entity, ctx, url, records):
            yield f

    def _findings(self, entity: Entity, ctx: Context, url: str, records: list[dict]) -> list[Finding]:
        from panoptes.sources.social_direct import fold, same_person_name
        if entity.kind == "email":
            hits = [r for r in records if entity.value.strip().lower() in r["emails"]]
        elif entity.kind == "phone":
            d = us_phone(entity.value) or ""
            hits = [r for r in records if any(re.sub(r"\D", "", p) == d for p in r["phones"])]
        else:
            hits = [r for r in records if any(same_person_name(n, entity.value) for n in [r["name"], *r["aliases"]])]
        if not hits:
            return []
        cities = {fold(v.split(",")[0]) for v in (ctx.knowledge.trusted_values("location") if ctx.knowledge else [])}
        out = []
        for r in hits[:5]:
            seen = " ".join(fold(x) for x in [r.get("lives_in") or "", r.get("address") or "", *r["previous"]])
            here = any(len(c) > 3 and c in seen for c in cities)
            if entity.kind in ("email", "phone"):
                conf = 0.8 if len(hits) == 1 else 0.55
            else:
                conf = 0.75 if here else 0.5 if len(hits) == 1 else 0.3
            summary = " · ".join(x for x in (r["name"], r.get("lives_in") and f"lives in {r['lives_in']}",
                                             r.get("born") and f"born {r['born']}") if x)
            base = dict(source=self.name, target=entity, url=url)
            out.append(Finding(category="record", title="US people-search record (ThatsThem)", value=summary,
                               confidence=conf, data={k: v for k, v in {
                                   "listed_name": r["name"], "also_known_as": r["aliases"][:8], "age": r.get("age"),
                                   "deceased": r.get("deceased"), "family": r["family"][:10],
                                   "previous_addresses": r["previous"][:8], "records_found": len(hits)}.items() if v},
                               pivots=[Entity("name", r["name"])] if entity.kind != "name" and conf >= 0.8 else [],
                               **base))
            if conf < 0.6:
                continue               # several people share it, or a name match only: the record is the lead
            if entity.kind != "name":
                out.append(Finding(category="profile", title="Listed name (ThatsThem)", value=r["name"],
                                   confidence=conf, data={"listed_name": r["name"]}, **base))
            if r.get("born"):
                out.append(Finding(category="profile", title="Born (ThatsThem)", value=r["born"], confidence=conf,
                                   data={"listed_name": r["name"], "age": r.get("age")}, **base))
            if r.get("address"):
                out.append(Finding(category="location", title="Current address (ThatsThem)", value=r["address"],
                                   confidence=conf * 0.95, data={"listed_name": r["name"]}, **base))
            for rel in r["family"][:8]:
                out.append(Finding(category="relationship", title="Relative (ThatsThem)", value=rel,
                                   confidence=conf * 0.9, data={"listed_name": r["name"]}, **base))
        return out
