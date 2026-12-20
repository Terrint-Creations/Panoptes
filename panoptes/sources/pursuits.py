"""What a person does with their time, found by name: chess (FIDE, US Chess), Go (European Go Database), speedcubing
(World Cube Association), trail running (UTMB), powerlifting (OpenPowerlifting), speed skating, the Olympics
(Olympedia), professional sport (TheSportsDB) and nature observation (iNaturalist).

Every result is somebody of that name: each comes back as a page of its own with the name, country and birth year
it shows, and the identity resolver decides whether it is the subject or a namesake, as for any other page."""
from __future__ import annotations

import csv
import html as _html
import io
import re
from urllib.parse import quote

from panoptes.models import Entity, Finding
from panoptes.sources.works import _Named, same_person


FIS_SPORTS = {"AL": "alpine skiing", "CC": "cross-country skiing", "JP": "ski jumping", "NK": "Nordic combined",
              "SB": "snowboard", "FS": "freestyle", "MA": "masters", "GS": "grass skiing", "TM": "telemark", "SS": "speed skiing"}


class PursuitsSource(_Named):
    name = "pursuits"
    kinds = ("name",)
    description = ("Competitions, sport and hobbies by name: chess (FIDE, US Chess), Go (European Go Database), World Cube "
                   "Association, trail running (UTMB), skiing (FIS), powerlifting, speed skating, Olympians (Olympedia), professional "
                   "athletes (TheSportsDB) and iNaturalist observers")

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
            if value in (None, "", 0):
                continue
            out.append(Finding(category="profile", title=f"{site} {title.replace('_', ' ')}", value=str(value), url=url,
                               source=self.name, target=e, confidence=conf))
        return out

    async def _on_fis(self, e: Entity, ctx) -> list[Finding]:
        """Skiers and snowboarders registered with the International Ski Federation, from club level up."""
        parts = e.value.split()
        r = await ctx.get("https://www.fis-ski.com/DB/general/biographies.html", timeout=30, params={
            "lastname": parts[-1], "firstname": parts[0], "search": "true"})
        out = []
        for url, row in re.findall(r'<a[^>]*href="(https://www\.fis-ski\.com/DB/general/athlete-biography\.html[^"]*)"[^>]*>(.*?)</a>',
                                   r.text if r.status_code == 200 else "", re.S):
            cells = [" ".join(_html.unescape(x).split()) for x in re.sub(r"<[^>]+>", "\n", row).split("\n")]
            cells = [x for x in cells if x]
            # 'KLAEBO Johannes Hoesflot': the surname is the part in capitals
            raw = next((x for x in cells if len(x.split()) > 1 and x.split()[0].isupper()), "")
            last = [w for w in raw.split() if w.isupper() and len(w) > 1]
            shown = " ".join([w for w in raw.split() if w not in last] + [w.title() for w in last])
            if not same_person(shown, e.value):
                continue
            nation = next((x for x in cells if re.fullmatch(r"[A-Z]{3}", x)), "")
            born = next((x for x in cells if re.fullmatch(r"\d\d-\d\d-\d{4}", x)), "") or next(
                (x for x in cells if re.fullmatch(r"(19|20)\d\d", x)), "")
            after = cells[cells.index(raw):]
            club = next((x for i, x in enumerate(after) if i and after[i - 1] in FIS_SPORTS and x not in FIS_SPORTS), "")
            out += self._page(e, "FIS skiing", _html.unescape(url), shown, place=FED.get(nation, nation), born=born,
                              discipline=next((FIS_SPORTS[x] for x in after if x in FIS_SPORTS), ""), club=club)
        return out[:40]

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
        people = [p for p in (d.get("result") or [])[:10] if p.get("wca_id") and same_person(p.get("name", ""), e.value)]
        for p in people:
            url = f"https://www.worldcubeassociation.org/persons/{p['wca_id']}"
            out += self._page(e, "World Cube Association", url,
                              re.sub(r"\s*\(.*\)$", "", p["name"]), place=(p.get("country") or {}).get("name", ""),
                              competitor_id=p["wca_id"], first_competed=p["wca_id"][:4])
            if len(people) <= 3:              # where each competition was held: a journey when it is away from home
                comps = await self._json(ctx, f"https://www.worldcubeassociation.org/api/v0/persons/{p['wca_id']}/competitions")
                out += self._journeys(e, url, "World Cube Association", [
                    (c.get("city"), _country(c.get("country_iso2")), c.get("start_date"), c.get("name"), c.get("latitude_degrees"), c.get("longitude_degrees"))
                    for c in (comps if isinstance(comps, list) else [])])
        return out

    def _journeys(self, e: Entity, url: str, site: str, events, conf: float = 0.5) -> list[Finding]:
        """Each place an event was held, once a year: (town, country, date, event, latitude, longitude)."""
        out, seen = [], set()
        for town, land, date, what, lat, lon in events:
            place = ", ".join(x for x in (town, land) if x and x != "Multiple Countries")
            year = str(date or "")[:4]
            if not place or (place, year) in seen:
                continue
            seen.add((place, year))
            data = {"date": str(date or "")[:10], "event": what, "place": place, "site": site}
            if lat and lon:
                data |= {"lat": lat, "lon": lon}
            out.append(Finding("travel", f"Competed there ({site})", " · ".join(x for x in (place, str(date or "")[:10], what) if x),
                               self.name, e, conf, url, data=data))
        return out[:40]

    async def _on_uschess(self, e: Entity, ctx) -> list[Finding]:
        d = await self._json(ctx, "https://ratings-api.uschess.org/api/v1/members", params={"Fuzzy": e.value, "Size": 20})
        out = []
        for p in d.get("items") or []:
            shown = f"{p.get('firstName', '')} {p.get('lastName', '')}".strip()
            if not same_person(shown, e.value):
                continue
            rated = {x.get("ratingSystem"): x.get("rating") for x in p.get("ratings") or [] if x.get("rating")}
            state = p.get("stateRep") or ""
            out += self._page(e, "US Chess", f"https://ratings.uschess.org/player/{p['id']}", shown.title(),
                              place=f"{state}, United States" if state else "",
                              member_id=p["id"], rating=", ".join(f"{n} {rated[k]}" for k, n in
                                                                  (("R", "regular"), ("Q", "quick"), ("B", "blitz")) if k in rated))
        return out[:30]

    async def _on_go(self, e: Entity, ctx) -> list[Finding]:
        from panoptes.sources.works import _fold
        parts = _fold(e.value).split()
        if len(parts) < 2:
            return []
        d = await self._json(ctx, "https://www.europeangodatabase.eu/EGD/GetPlayerDataByData.php",
                             params={"lastname": parts[-1], "name": parts[0]})
        out = []
        for p in (d.get("players") or [])[:20]:
            shown = f"{p.get('Real_Name') or p.get('Name', '')} {p.get('Real_Last_Name') or p.get('Last_Name', '')}".strip()
            if not same_person(shown, e.value):
                continue
            last = re.match(r"[A-Z](\d\d)", p.get("Last_Appearance") or "")
            out += self._page(e, "European Go Database",
                              f"https://www.europeangodatabase.eu/EGD/Player_Card.php?key={p['Pin_Player']}", shown,
                              place=_country(p.get("Country_Code")), grade=p.get("Grade") or "", club=p.get("Club") or "",
                              tournaments=p.get("Tot_Tournaments") or "",
                              last_played=(("19" if last.group(1) > "80" else "20") + last.group(1)) if last else "")
        return out

    async def _on_utmb(self, e: Entity, ctx) -> list[Finding]:
        d = await self._json(ctx, "https://api.utmb.world/search/runners",
                             params={"category": "general", "limit": 20, "offset": 0, "search": e.value})
        out = []
        for p in d.get("runners") or []:
            if not same_person(p.get("fullname", ""), e.value):
                continue
            out += self._page(e, "UTMB trail running", f"https://utmb.world/runner/{p['uri']}", p["fullname"].title(),
                              place=_country(p.get("nationality")), age_group=p.get("ageGroup") or "",
                              performance_index=p.get("ip") or "")
        return out[:30]

    async def _on_speedskating(self, e: Entity, ctx) -> list[Finding]:
        parts = e.value.split()
        if len(parts) < 2:
            return []
        d = await self._json(ctx, "https://speedskatingresults.com/api/json/skater_lookup.php",
                             params={"givenname": parts[0], "familyname": parts[-1]})
        out = []
        for p in (d.get("skaters") or [])[:10]:
            shown = f"{p.get('givenname', '')} {p.get('familyname', '')}".strip()
            if same_person(shown, e.value):
                out += self._page(e, "Speed skating results", f"https://speedskatingresults.com/index.php?p=17&s={p['id']}",
                                  shown, place=FED.get(p.get("country"), p.get("country") or ""), sport="Speed skating")
        return out

    async def _on_olympedia(self, e: Entity, ctx) -> list[Finding]:
        r = await ctx.get("https://www.olympedia.org/athletes/quick_search", params={"query": e.value}, timeout=25)
        out = []
        for row in re.findall(r"<tr>(.*?)</tr>", r.text, re.S)[:60] if r.status_code == 200 else []:
            cells = [" ".join(_html.unescape(re.sub(r"<[^>]+>", " ", c)).split()) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
            m = re.search(r'href="/athletes/(\d+)"', row)
            if not m or len(cells) < 6 or not same_person(cells[1], e.value):
                continue
            out += self._page(e, "Olympedia", f"https://www.olympedia.org/athletes/{m.group(1)}", cells[1],
                              place=FED.get(cells[2], cells[2]), role=cells[3], sport=OLYMPIC.get(cells[4], cells[4]), years=cells[5])
        return out[:30]

    async def _on_powerlifting(self, e: Entity, ctx) -> list[Finding]:
        from panoptes.sources.works import _fold
        slug = _fold(e.value).replace(" ", "")
        site = "https://www.openpowerlifting.org"
        r = await ctx.get(f"{site}/u/{slug}", timeout=25)
        if r.status_code != 200:
            return []
        # several lifters of one name: the page lists them as name1, name2...
        slugs = list(dict.fromkeys(re.findall(rf'href="/u/({re.escape(slug)}\d+)"', r.text)))[:4] or [slug]
        out = []
        for one in slugs:
            page = r if one == slug else await ctx.get(f"{site}/u/{one}", timeout=25)
            head = re.search(r"<h1>(.*?)</h1>", page.text, re.S)
            c = await ctx.get(f"{site}/api/liftercsv/{one}", timeout=25)
            rows = list(csv.DictReader(io.StringIO(c.text))) if c.status_code == 200 else []
            if not head or not rows:
                continue
            shown = re.sub(r"\s*#\d+$", "", rows[0].get("Name", ""))
            if not same_person(shown, e.value):
                continue
            rows.sort(key=lambda x: x.get("Date") or "", reverse=True)
            home = next((x for x in rows if x.get("Country")), {})
            age = next((x for x in rows if re.fullmatch(r"\d+(\.5)?", x.get("Age") or "")), None)
            got = self._page(e, "OpenPowerlifting", f"{site}/u/{one}", shown,
                             place=", ".join(x for x in (home.get("State"), home.get("Country")) if x),
                             competitions=len(rows), sport="Powerlifting",
                             last_meet=" · ".join(x for x in (rows[0].get("Date"), rows[0].get("MeetName"),
                                                              rows[0].get("MeetTown"), rows[0].get("MeetCountry")) if x),
                             age=f"{int(float(age['Age']))} in {age['Date'][:4]}" if age else "")
            got += self._journeys(e, f"{site}/u/{one}", "OpenPowerlifting", [
                (x.get("MeetTown"), x.get("MeetCountry"), x.get("Date"), x.get("MeetName"), None, None) for x in rows])
            for handle in re.findall(r"instagram\.com/([\w.]+)", head.group(1))[:1]:
                got.append(Finding(category="alias", title="OpenPowerlifting linked instagram handle", value=handle,
                                   url=f"{site}/u/{one}", source=self.name, target=e, confidence=0.5,
                                   pivots=[Entity("username", handle)]))
            out += got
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


def _country(code) -> str:
    from panoptes.sources.interests import country_name
    return country_name(code) or str(code or "")


# FIDE federation codes for the countries most searched; others are shown as the code itself
OLYMPIC = {"ATH": "Athletics", "SWM": "Swimming", "GYM": "Gymnastics", "GAR": "Gymnastics", "ROW": "Rowing",
           "FBL": "Football", "HBL": "Handball", "BKB": "Basketball", "VVO": "Volleyball", "JUD": "Judo", "WRE": "Wrestling",
           "BOX": "Boxing", "FEN": "Fencing", "SHO": "Shooting", "SAL": "Sailing", "CSP": "Canoe sprint", "WLF": "Weightlifting",
           "TEN": "Tennis", "TTE": "Table tennis", "BDM": "Badminton", "HOK": "Hockey", "IHO": "Ice hockey",
           "ALP": "Alpine skiing", "CCS": "Cross-country skiing", "SJP": "Ski jumping", "BTH": "Biathlon",
           "SSK": "Speed skating", "FSK": "Figure skating", "SBD": "Snowboarding", "CUR": "Curling", "CRD": "Road cycling",
           "CTR": "Track cycling", "MTB": "Mountain biking", "TRI": "Triathlon", "WPO": "Water polo", "DIV": "Diving",
           "ARC": "Archery", "TKW": "Taekwondo", "GOL": "Golf"}
FED = {"ISL": "Iceland", "NOR": "Norway", "SWE": "Sweden", "DEN": "Denmark", "FIN": "Finland", "FAI": "Faroe Islands",
       "ENG": "England", "SCO": "Scotland", "WLS": "Wales", "IRL": "Ireland", "USA": "United States", "CAN": "Canada",
       "GER": "Germany", "FRA": "France", "ESP": "Spain", "POR": "Portugal", "ITA": "Italy", "NED": "Netherlands",
       "BEL": "Belgium", "SUI": "Switzerland", "AUT": "Austria", "POL": "Poland", "CZE": "Czech Republic",
       "SVK": "Slovakia", "HUN": "Hungary", "ROU": "Romania", "BUL": "Bulgaria", "GRE": "Greece", "TUR": "Turkey",
       "UKR": "Ukraine", "RUS": "Russia", "EST": "Estonia", "LAT": "Latvia", "LTU": "Lithuania", "CRO": "Croatia",
       "SRB": "Serbia", "SLO": "Slovenia", "ISR": "Israel", "EGY": "Egypt", "RSA": "South Africa", "IND": "India",
       "CHN": "China", "JPN": "Japan", "KOR": "South Korea", "AUS": "Australia", "NZL": "New Zealand", "BRA": "Brazil",
       "ARG": "Argentina", "MEX": "Mexico", "CHI": "Chile", "COL": "Colombia", "PER": "Peru", "JAM": "Jamaica",
       "KEN": "Kenya", "ETH": "Ethiopia", "MAR": "Morocco", "NGR": "Nigeria", "GBR": "United Kingdom", "CUB": "Cuba",
       "KAZ": "Kazakhstan", "BLR": "Belarus", "UAE": "United Arab Emirates"}
