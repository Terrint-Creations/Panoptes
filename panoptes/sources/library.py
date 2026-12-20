"""What was said and printed about a name: subtitles of television news, transcripts of radio, the full text of scanned books, magazines and
newspapers, and family trees.

Much of this is old. A name printed before the subject was born is somebody else's, and says so; with no birth year known it stays a weak lead."""
from __future__ import annotations

import re
from html import unescape
from xml.etree import ElementTree as ET

from panoptes.models import Entity
from panoptes.names import other_middle, untitled
from panoptes.scripts import script_of
from panoptes.sources.base import API_HEADERS, Context, elsewhere, patient_get
from panoptes.sources.community import _text
from panoptes.sources.education import born_year
from panoptes.sources.works import _Named, same_one

IA = "https://archive.org/services/search/beta/page_production/"
DDB = "https://api.deutsche-digitale-bibliothek.de/search/index/newspaper-issues/select"


class LibrarySource(_Named):
    name = "broadcasts-and-print"
    kinds = ("name",)
    stage = "enrich"                    # a birth year decides which century's newspapers can be about them
    description = ("Said on air or printed, by name: subtitles of American and other television news since 2009, radio transcripts, the full text of the Internet "
                   "Archive's books, magazines and directories, Dutch newspapers from 1618 to 1995, German newspapers, and family trees on WikiTree")

    async def search(self, entity: Entity, ctx: Context):
        if len(untitled(entity.value).split()) >= 2 or script_of(entity.value) in ("han", "kana", "hangul"):
            async for f in super().search(entity, ctx):
                yield f

    @staticmethod
    def _weigh(year: int | None, born: int | None, total: int, top: float) -> tuple[float, dict]:
        """How much a mention says, by when it was made and how often the name is found at all."""
        conf = top if total <= 50 else top - 0.06 if total <= 1000 else top - 0.12
        if born and year:
            if year < born:
                return 0.12, {"note": f"from {year}, before the subject was born ({born}): somebody else of the name"}
            if year - born <= 100:
                return round(min(conf + 0.1, 0.55), 3), {"age_then": year - born}
        return round(conf if not year or year >= 1950 else min(conf, 0.22), 3), {}

    async def _archive(self, e, ctx, backend, extra, title, category, top, limit):
        phrase = untitled(e.value).replace('"', "")
        r = await patient_get(ctx, IA, headers=API_HEADERS, timeout=45, params={"service_backend": backend, "user_query": f'"{phrase}"{extra}', "hits_per_page": 40})
        d = r.json() if r.status_code == 200 else {}
        hits = ((d.get("response") or {}).get("body") or {}).get("hits") or {}
        total, born, out, seen = hits.get("total") or 0, born_year(ctx), [], set()
        for h in hits.get("hits") or []:
            f = h.get("fields") or {}
            # one programme is often kept several times, and one book in several files
            label = " ".join(str(f.get("title") or "").split())
            key = re.sub(r"\W", "", re.split(r" : |\[", label)[0].lower())[:40] + str(f.get("date") or "")[:10]
            if not label or key in seen:
                continue
            seen.add(key)
            year = f.get("year") if isinstance(f.get("year"), int) else int(f["year"]) if str(f.get("year") or "").isdigit() else None
            conf, more = self._weigh(year, born, total, top)
            said = " … ".join(" ".join(re.sub(r"[{}]", "", unescape(t)).split()) for t in ((h.get("highlight") or {}).get("text") or [])[:2])
            if said and other_middle(e.value, said):
                continue
            link = f.get("__href__") or ""
            out.append(self._f(e, category, title, label[:200], f"https://archive.org{link}" if link.startswith("/") else link, conf, snippet=said[:320],
                               date=str(f.get("date") or year or "")[:10], by=", ".join(f.get("creator") or [])[:120] if isinstance(f.get("creator"), list) else f.get("creator"),
                               language=", ".join(f.get("language") or []) if isinstance(f.get("language"), list) else f.get("language"), found_in_all=total, **more))
        return sorted(out, key=lambda f: -f.confidence)[:limit]

    async def _on_television(self, e, ctx):
        return await self._archive(e, ctx, "tvs", "", "Named on television (subtitles)", "news", 0.4, 15)

    async def _on_radio(self, e, ctx):
        return await self._archive(e, ctx, "rcs", "", "Named on the radio (transcript)", "news", 0.36, 10)

    async def _on_texts(self, e, ctx):
        return await self._archive(e, ctx, "fts", " AND NOT collection:yearbooks", "Named in a book, magazine or directory", "news", 0.34, 20)

    async def _on_dutch_papers(self, e, ctx):
        if elsewhere(ctx, "NL") and elsewhere(ctx, "BE"):
            return []
        r = await patient_get(ctx, "https://jsru.kb.nl/sru/sru", headers={**API_HEADERS, "Accept": "*/*"}, timeout=30, params={
            "operation": "searchRetrieve", "version": "1.2", "x-collection": "DDD_artikel", "query": f'"{untitled(e.value)}"', "maximumRecords": 20})
        root, born, out = ET.fromstring(r.text), born_year(ctx), []
        total = int(next((x.text for x in root.iter() if x.tag.endswith("}numberOfRecords")), "0") or 0)
        for rec in root.iter():
            if not rec.tag.endswith("}recordData"):
                continue
            got = {x.tag.rsplit("}", 1)[-1]: x.text or "" for x in rec}
            day = got.get("date", "")[:10].replace("/", "-")
            conf, more = self._weigh(int(day[:4]) if day[:4].isdigit() else None, born, total, 0.32)
            out.append(self._f(e, "news", "Dutch newspaper", " · ".join(x for x in (_text(got.get("title", "")), got.get("publisher"), day) if x),
                               got.get("identifier", "").removesuffix(":ocr").replace("http:", "https:"), conf, date=day, place="Netherlands", found_in_all=total, **more))
        return sorted(out, key=lambda f: -f.confidence)[:12]

    async def _on_german_papers(self, e, ctx):
        if all(elsewhere(ctx, cc) for cc in ("DE", "AT", "CH")):
            return []
        phrase = untitled(e.value).replace('"', "")
        d = await self._json(ctx, DDB, params={"q": f'plainpagefulltext:"{phrase}"', "rows": 20, "fl": "id,paper_title,publication_date,pagenumber"})
        hits, born = d.get("response") or {}, born_year(ctx)
        total, out = hits.get("numFound") or 0, []
        for x in hits.get("docs") or []:
            day = (x.get("publication_date") or "")[:10]
            conf, more = self._weigh(int(day[:4]) if day[:4].isdigit() else None, born, total, 0.3)
            issue = x["id"].split("-", 1)[0]
            out.append(self._f(e, "news", "German newspaper", " · ".join(v for v in (x.get("paper_title"), day, f"page {x['pagenumber']}" if x.get("pagenumber") else "") if v),
                               f"https://www.deutsche-digitale-bibliothek.de/newspaper/item/{issue}?query=%22{phrase.replace(' ', '%20')}%22&issuepage={x.get('pagenumber') or 1}",
                               conf, date=day, place="Germany", found_in_all=total, **more))
        return sorted(out, key=lambda f: -f.confidence)[:10]

    async def _on_wikitree(self, e, ctx):
        """Family trees: birth, death and the family around them. Living people are mostly kept private there, so this is often an ancestor or a namesake."""
        parts = untitled(e.value).split()
        if len(parts) < 2 or script_of(e.value) != "latin":
            return []
        api = "https://api.wikitree.com/api.php"
        r = await ctx.get(api, headers=API_HEADERS, timeout=25, params={
            "action": "searchPerson", "appId": "Panoptes", "FirstName": parts[0], "LastName": parts[-1], "limit": 30,
            "fields": "Id,Name,FirstName,MiddleName,LastNameAtBirth,LastNameCurrent,BirthDate,DeathDate,BirthLocation,DeathLocation"})
        d = r.json()
        rows = []
        for x in (d[0].get("matches") if isinstance(d, list) and d else None) or []:
            names = [" ".join(v for v in (x.get("FirstName"), x.get("MiddleName"), x.get(k)) if v) for k in ("LastNameAtBirth", "LastNameCurrent")]
            if who := next((n for n in names if same_one(n, e.value)), None):
                rows.append((who, x))
        born, out = born_year(ctx), []
        kin = await self._kin(ctx, api, [x["Name"] for _, x in rows[:8]])
        for who, x in rows[:12]:
            start, end = (str(x.get(k) or "").replace("-00", "").removeprefix("0000") for k in ("BirthDate", "DeathDate"))
            same = born and start[:4] == str(born)
            life = f"{start or '?'} - {end}" if end else f"born {start}" if start else ""
            out.append(self._f(e, "record", "Family tree (WikiTree)", " · ".join(v for v in (who, life, x.get("BirthLocation")) if v), f"https://www.wikitree.com/wiki/{x['Name']}",
                               0.5 if same else 0.15 if born and start else 0.28, person=who, born=start, died=end, birthplace=x.get("BirthLocation"),
                               **kin.get(x["Name"], {})))
        return out

    async def _kin(self, ctx, api, names) -> dict[str, dict]:
        if not names:
            return {}
        try:
            r = await ctx.get(api, headers=API_HEADERS, timeout=25, params={"action": "getRelatives", "appId": "Panoptes", "keys": ",".join(names), "getParents": 1, "getSpouses": 1,
                                                                            "getChildren": 1, "getSiblings": 1, "fields": "Name,FirstName,LastNameAtBirth,BirthDate"})
            items = r.json()[0].get("items") or []
        except Exception:                                 # the family is an extra: the person is already found
            return {}
        out = {}
        for it in items:
            p = it.get("person") or {}
            got = {}
            for group, label in (("Parents", "parents"), ("Spouses", "spouse"), ("Children", "children"), ("Siblings", "siblings")):
                people = p.get(group) or {}
                who = [" ".join(v for v in (q.get("FirstName"), q.get("LastNameAtBirth")) if v) for q in (people.values() if isinstance(people, dict) else people)]
                if any(who):
                    got[label] = ", ".join(w for w in who if w)[:200]
            out[it.get("key") or p.get("Name")] = got
        return out


__all__ = ["LibrarySource"]
