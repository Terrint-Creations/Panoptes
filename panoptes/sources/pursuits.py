"""What a person does with their time, found by name: chess ratings (FIDE), speedcubing competitions (World Cube
Association), professional sport (TheSportsDB) and nature observation (iNaturalist).

Every result is somebody of that name: each comes back as a page of its own with the name, country and birth year
it shows, and the identity resolver decides whether it is the subject or a namesake, as for any other page."""
from __future__ import annotations

import html as _html
import re
from urllib.parse import quote

from panoptes.models import Entity, Finding
from panoptes.sources.works import _Named, same_person


class PursuitsSource(_Named):
    name = "pursuits"
    kinds = ("name",)
    description = ("Competitions, sport and hobbies by name: FIDE chess ratings, World Cube Association results, "
                   "professional athletes (TheSportsDB) and iNaturalist observers")

    def _page(self, e: Entity, site: str, url: str, shown: str, conf: float = 0.5, place: str = "", born: str = "",
              **extra) -> list[Finding]:
        """A page found by name: an account that shows a name (and maybe a country and a birth year)."""
        data = {"display_name": shown, "location": place, "method": "name match", **extra}
        out = [Finding(category="account", title=f"{site} (name match)", value=url, url=url, source=self.name,
                       target=e, confidence=conf, data={k: v for k, v in data.items() if v})]
        if place:
            out.append(Finding(category="location", title=f"{site} country", value=place, url=url, source=self.name,
                               target=e, confidence=conf))
        if born:
            out.append(Finding(category="profile", title=f"{site} born", value=born, url=url, source=self.name,
                               target=e, confidence=conf))
        for title, value in extra.items():
            out.append(Finding(category="profile", title=f"{site} {title.replace('_', ' ')}", value=str(value), url=url,
                               source=self.name, target=e, confidence=conf))
        return out

    async def _on_fide(self, e: Entity, ctx) -> list[Finding]:
        from panoptes.sources.works import _fold
        parts = _fold(e.value).split()            # FIDE writes names without accents: 'Gretarsson, Hjorvar'
        if len(parts) < 2:
            return []
        q = f"{parts[-1]}, {parts[0]}"
        r = await ctx.get(f"https://ratings.fide.com/incl_search_l.php?search={quote(q)}&simple=1",
                          headers={"X-Requested-With": "XMLHttpRequest"}, timeout=25)
        if r.status_code != 200:
            return []
        out = []
        for row in re.findall(r"<tr>(.*?)</tr>", r.text, re.S)[:40]:
            cells = {k: re.sub(r"<[^>]+>", " ", v) for k, v in re.findall(r'data-label="([^"]+)"[^>]*>(.*?)</td>', row, re.S)}
            fid = re.search(r"/profile/(\d+)", row)
            fed = re.search(r'alt="([A-Z]{3})"', row)
            if not fid or "Name" not in cells:
                continue
            raw = " ".join(_html.unescape(cells["Name"]).split())
            shown = " ".join(reversed([x.strip() for x in raw.split(",", 1)])) if "," in raw else raw
            if not same_person(shown, e.value):
                continue
            born = re.sub(r"\D", "", cells.get("B-Year", ""))[:4]
            rtg = [re.sub(r"\D", "", v) for k, v in re.findall(r'data-label="(Rtg)"[^>]*>(.*?)</td>', row, re.S)]
            ratings = {k: v for k, v in zip(("standard", "rapid", "blitz"), rtg) if v and v != "0"}
            title = cells.get("title", "").strip()
            out += self._page(e, "FIDE chess", f"https://ratings.fide.com/profile/{fid.group(1)}", shown,
                              place=FED.get(fed.group(1), fed.group(1)) if fed else "",
                              born=born if len(born) == 4 and born != "0000" else "",
                              chess_title=title, rating=", ".join(f"{k} {v}" for k, v in ratings.items()))
        return out[:30]

    async def _on_wca(self, e: Entity, ctx) -> list[Finding]:
        d = await self._json(ctx, f"https://www.worldcubeassociation.org/api/v0/search/users?q={quote(e.value)}"
                                  f"&persons_table=true")
        out = []
        for p in (d.get("result") or [])[:10]:
            if not p.get("wca_id") or not same_person(p.get("name", ""), e.value):
                continue
            out += self._page(e, "World Cube Association", f"https://www.worldcubeassociation.org/persons/{p['wca_id']}",
                              re.sub(r"\s*\(.*\)$", "", p["name"]), place=(p.get("country") or {}).get("name", ""),
                              competitor_id=p["wca_id"], first_competed=p["wca_id"][:4])
        return out

    async def _on_sportsdb(self, e: Entity, ctx) -> list[Finding]:
        d = await self._json(ctx, f"https://www.thesportsdb.com/api/v1/json/123/searchplayers.php?p={quote(e.value)}")
        out = []
        for p in (d.get("player") or [])[:10]:
            if not same_person(p.get("strPlayer", ""), e.value):
                continue
            out += self._page(e, "TheSportsDB athlete", f"https://www.thesportsdb.com/player/{p['idPlayer']}",
                              p["strPlayer"], place=p.get("strNationality") or "", born=p.get("dateBorn") or "",
                              sport=p.get("strSport") or "", team=p.get("strTeam") or "",
                              position=p.get("strPosition") or "")
        return out

    async def _on_inaturalist(self, e: Entity, ctx) -> list[Finding]:
        d = await self._json(ctx, f"https://api.inaturalist.org/v1/users/autocomplete?q={quote(e.value)}&per_page=10")
        out = []
        for u in (d.get("results") or [])[:10]:
            if u.get("spam") or u.get("suspended") or not same_person(u.get("name") or "", e.value):
                continue
            page = self._page(e, "iNaturalist", f"https://www.inaturalist.org/people/{u['login']}", u["name"],
                              conf=0.45, observations=u.get("observations_count") or "",
                              species=u.get("species_count") or "")
            page[0].pivots = [Entity("username", u["login"])]       # the observer's handle: searched as a lead
            out += page
        return out


# FIDE federation codes for the countries most searched; others are shown as the code itself
FED = {"ISL": "Iceland", "NOR": "Norway", "SWE": "Sweden", "DEN": "Denmark", "FIN": "Finland", "FAI": "Faroe Islands",
       "ENG": "England", "SCO": "Scotland", "WLS": "Wales", "IRL": "Ireland", "USA": "United States", "CAN": "Canada",
       "GER": "Germany", "FRA": "France", "ESP": "Spain", "POR": "Portugal", "ITA": "Italy", "NED": "Netherlands",
       "BEL": "Belgium", "SUI": "Switzerland", "AUT": "Austria", "POL": "Poland", "CZE": "Czech Republic",
       "SVK": "Slovakia", "HUN": "Hungary", "ROU": "Romania", "BUL": "Bulgaria", "GRE": "Greece", "TUR": "Turkey",
       "UKR": "Ukraine", "RUS": "Russia", "EST": "Estonia", "LAT": "Latvia", "LTU": "Lithuania", "CRO": "Croatia",
       "SRB": "Serbia", "SLO": "Slovenia", "ISR": "Israel", "EGY": "Egypt", "RSA": "South Africa", "IND": "India",
       "CHN": "China", "JPN": "Japan", "KOR": "South Korea", "AUS": "Australia", "NZL": "New Zealand", "BRA": "Brazil",
       "ARG": "Argentina", "MEX": "Mexico", "CHI": "Chile", "COL": "Colombia", "PER": "Peru", "UAE": "United Arab Emirates"}
