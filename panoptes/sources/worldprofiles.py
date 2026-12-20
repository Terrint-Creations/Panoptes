"""Profiles on sites that are household names in one part of the world and unknown in the rest: Japan, Korea, China,
Taiwan, India, Russia and Ukraine. Same shape as `community.py`: one small reader per site."""
from __future__ import annotations

import html as htmlmod
import json
import re

from panoptes.models import Entity
from panoptes.sources.base import patient_get
from panoptes.sources.community import ProfileReaders, _same, _text
from panoptes.sources.profiles import _Out, _ts

BROWSER = {"User-Agent": "Mozilla/5.0 (compatible; panoptes-osint)", "Accept": "text/html,application/xml;q=0.9,*/*;q=0.8"}


def metas(page: str) -> dict[str, str]:
    """The page's <meta> tags by property or name, whichever way round and however quoted."""
    out: dict[str, str] = {}
    for tag in re.findall(r"<meta\b[^>]*>", page):
        key = re.search(r"""(?:property|name)=(["'])(.*?)\1""", tag)
        val = re.search(r"""content=(["'])(.*?)\1""", tag, re.S)
        if key and val:
            out.setdefault(key[2].lower(), " ".join(htmlmod.unescape(htmlmod.unescape(val[2])).split()))
    return out


def tag(xml: str, name: str) -> str:
    """The first <name> of a feed, with or without CDATA."""
    m = re.search(rf"<{name}\b[^>]*>\s*(?:<!\[CDATA\[(.*?)\]\]>|(.*?))\s*</{name}>", xml, re.S)
    return _text(m[1] if m[1] is not None else m[2]) if m else ""


def tag_body(xml: str, name: str) -> str:
    """Everything inside the first <name>, tags included."""
    return (re.search(rf"<{name}\b[^>]*>(.*?)</{name}>", xml, re.S) or ["", ""])[1]


DEFAULT_TEXT = re.compile(r"님의 블로그 ?입니다|의 브런치입니다|^歡迎光臨.*小天地|のプロフィールページです")      # what the site fills in itself


class WorldProfilesSource(ProfileReaders):
    name = "world-profiles"
    kinds = ("username",)
    description = ("Profiles on sites that are big in one part of the world: Qiita, note, Zenn, Hatena, Ameba, SUZURI and teratail (Japan), Velog, Naver Blog, "
                   "Tistory and Brunch (Korea), V2EX, Bangumi, Luogu and cnblogs (China), PIXNET and Plurk (Taiwan), CodeChef, GeeksforGeeks and HackerEarth (India), "
                   "Habr, Pikabu, Shikimori and DOU (Russia, Ukraine), and WakaTime and Speaker Deck: name, home town, employer, linked accounts")

    async def _page(self, ctx, url, lang="", **kw) -> str:
        r = await patient_get(ctx, url, headers={**BROWSER, **({"Accept-Language": lang} if lang else {})}, timeout=20, **kw)
        return r.text if r.status_code == 200 else ""

    @staticmethod
    def _bio(o: _Out, text):
        if text and not DEFAULT_TEXT.search(str(text)):
            o.bio(text)

    def _linked(self, o: _Out, **handles):
        """Accounts the profile itself links to."""
        for site, h in handles.items():
            h = str(h or "").strip().lstrip("@").rstrip("/").rsplit("/", 1)[-1]
            if re.fullmatch(r"[\w.\-]{2,40}", h):
                o.field(f"linked {site}", h, cat="alias", conf=0.9, pivots=[] if _same(h, o.e.value) else [Entity("username", h)])

    # ---- Japan
    async def _on_qiita(self, u, e, ctx):
        d = await self._json(ctx, f"https://qiita.com/api/v2/users/{u}")
        if not d or not _same(d.get("id"), u):
            return []
        o = _Out(self.name, e, "Qiita", f"https://qiita.com/{d['id']}")
        o.account(articles=d.get("items_count"), followers=d.get("followers_count"))
        o.name(d.get("name"))
        o.location(d.get("location"))
        o.field("organization", d.get("organization"), conf=0.8)
        o.field("website", d.get("website_url"), conf=0.85)
        self._bio(o, d.get("description"))
        o.avatar(d.get("profile_image_url"))
        self._linked(o, github=d.get("github_login_name"), twitter=d.get("twitter_screen_name"), facebook=d.get("facebook_id"), linkedin=d.get("linkedin_id"))
        return o.items

    async def _on_note(self, u, e, ctx):
        d = (await self._json(ctx, f"https://note.com/api/v2/creators/{u}") or {}).get("data") or {}
        if not _same(d.get("urlname"), u):
            return []
        o = _Out(self.name, e, "note", f"https://note.com/{d['urlname']}")
        o.account(posts=d.get("noteCount"), followers=d.get("followerCount"))
        o.display(d.get("nickname"))
        self._bio(o, d.get("profile"))
        o.avatar(d.get("profileImageUrl"))
        for site in ("twitter", "facebook", "instagram"):
            link = ((d.get("socials") or {}).get(site) or {})
            self._linked(o, **{site: link.get("nickname") or link.get("url") if isinstance(link, dict) else link})
        return o.items

    async def _on_zenn(self, u, e, ctx):
        d = (await self._json(ctx, f"https://zenn.dev/api/users/{u}") or {}).get("user") or {}
        if not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Zenn", f"https://zenn.dev/{d['username']}")
        o.account(articles=d.get("articles_count"), followers=d.get("follower_count"))
        o.name(d.get("name")) if len(str(d.get("name") or "").split()) > 1 else o.display(d.get("name"))
        self._bio(o, d.get("bio"))
        o.field("website", d.get("website_url"), conf=0.85)
        o.avatar(d.get("avatar_url"))
        self._linked(o, github=d.get("github_username"), twitter=d.get("twitter_username"), hatena=d.get("hatena_id"))
        return o.items

    async def _on_hatena(self, u, e, ctx):
        if not re.fullmatch(r"[A-Za-z][\w\-]{2,31}", u):
            return []
        page = await self._page(ctx, f"https://profile.hatena.ne.jp/{u}/", lang="ja")
        if "はてなID" not in page:
            return []
        o = _Out(self.name, e, "Hatena", f"https://profile.hatena.ne.jp/{u}/")
        o.account(conf=0.93)
        rows = {_text(k): _text(v) for k, v in re.findall(r"<dt[^>]*>(.*?)</dt>\s*<dd[^>]*>(.*?)</dd>", page, re.S)}
        o.display(rows.get("ニックネーム"))
        self._bio(o, rows.get("自己紹介") or rows.get("一行紹介"))
        o.location(rows.get("居住地") or rows.get("住所"))
        face = re.search(rf"https://cdn\.profile-image\.st-hatena\.com/users/{re.escape(u)}/profile\.\w+", page, re.I)
        o.avatar(face[0] if face else None)
        return o.items

    async def _on_ameba(self, u, e, ctx):
        page = await self._page(ctx, f"https://profile.ameba.jp/ameba/{u}", lang="ja")
        m = metas(page)
        who = re.sub(r"さんのプロフィールページ.*$", "", m.get("og:title", ""))
        if "プロフィールページ" not in m.get("og:title", "") or not who:
            return []
        o = _Out(self.name, e, "Ameba", f"https://profile.ameba.jp/ameba/{u}", lang="ja")
        o.account(conf=0.93)
        o.display(who)
        if "プロフィールページ" not in m.get("description", "プロフィールページ"):
            self._bio(o, m["description"])
        o.avatar(m.get("og:image"))
        return o.items

    async def _on_suzuri(self, u, e, ctx):
        page = await self._page(ctx, f"https://suzuri.jp/{u}")
        for block in re.findall(r"application/ld\+json[^>]*>(.*?)</script>", page, re.S):
            data = json.loads(block)
            for x in data if isinstance(data, list) else [data]:
                who = x.get("mainEntity") or {}
                if x.get("@type") == "ProfilePage" and str(who.get("url", "")).lower().endswith("/" + u.lower()):
                    o = _Out(self.name, e, "SUZURI", who["url"])
                    o.account(conf=0.93)
                    o.display(who.get("name"))
                    self._bio(o, who.get("description"))
                    o.avatar(who.get("image"))
                    for link in who.get("sameAs") or []:
                        o.field("link", link, conf=0.8)
                    return o.items
        return []

    async def _on_teratail(self, u, e, ctx):
        page = await self._page(ctx, f"https://teratail.com/users/{u}", lang="ja")
        if not metas(page).get("og:title", "").lower().startswith(u.lower() + " |"):
            return []
        o = _Out(self.name, e, "teratail", f"https://teratail.com/users/{u}")
        since = re.search(r"(20\d\d)/(\d\d)/(\d\d)\s*~", _text(page))
        o.account(conf=0.93, created="-".join(since.groups()) if since else None)
        face = re.search(r'ownerImg[^"]*"[^>]*>\s*<img[^>]*\bsrc="([^"]+)', page)
        o.avatar(face[1] if face else None)
        return o.items

    # ---- Korea
    async def _on_velog(self, u, e, ctx):
        feed = await self._page(ctx, f"https://v2.velog.io/rss/{u}")
        if "<rss" not in feed or not _same(tag(feed, "title"), f"{u}.log"):
            return []
        o = _Out(self.name, e, "Velog", f"https://velog.io/@{u}")
        o.account(last_post=tag(feed, "pubDate")[:16])
        self._bio(o, tag(feed, "description"))
        page = await self._page(ctx, f"https://velog.io/@{u}")
        if m := re.search(rf"<title>\s*{re.escape(u)}\s*\((.+?)\)", page, re.I):
            who = htmlmod.unescape(m[1])
            o.name(who) if len(who.split()) > 1 else o.display(who)
        face = re.search(rf"https://images\.velog\.io/images/{re.escape(u)}/profile/[^\"'\s\\]+", page, re.I)
        o.avatar(face[0] if face else None)
        return o.items

    async def _on_naver(self, u, e, ctx):
        feed = await self._page(ctx, f"https://rss.blog.naver.com/{u}.xml")
        title = tag(feed, "title")
        if "Naver Blog" not in feed or not title:
            return []
        o = _Out(self.name, e, "Naver Blog", f"https://blog.naver.com/{u}")
        item = feed.partition("<item>")[2]
        o.account(posts_in_feed=feed.count("<item>"), last_post=tag(item, "pubDate")[:16])
        o.field("title", title, conf=0.8)
        self._bio(o, tag(feed, "description"))
        o.avatar(tag(tag_body(feed, "image"), "url"))
        return o.items

    async def _on_tistory(self, u, e, ctx):
        if not re.fullmatch(r"[a-z0-9][a-z0-9\-]{3,31}", u.lower()):
            return []
        feed = await self._page(ctx, f"https://{u.lower()}.tistory.com/rss")
        if "TISTORY</generator>" not in feed:
            return []
        o = _Out(self.name, e, "Tistory", f"https://{u.lower()}.tistory.com/")
        o.account(posts_in_feed=feed.count("<item>"), last_post=tag(feed.partition("<item>")[2], "pubDate")[:16])
        o.field("title", tag(feed, "title"), conf=0.8)
        self._bio(o, tag(feed, "description"))
        o.display(tag(feed, "managingEditor"))
        o.avatar(tag(tag_body(feed, "image"), "url"))
        return o.items

    async def _on_brunch(self, u, e, ctx):
        m = metas(await self._page(ctx, f"https://brunch.co.kr/@{u}"))
        if m.get("og:type") != "profile":
            return []
        o = _Out(self.name, e, "Brunch", f"https://brunch.co.kr/@{u}")
        o.account(conf=0.93)
        o.display(m.get("og:article:author"))
        self._bio(o, m.get("og:description"))
        o.avatar(m.get("og:image"))
        return o.items

    # ---- China and Taiwan
    async def _on_v2ex(self, u, e, ctx):
        d = await self._json(ctx, "https://www.v2ex.com/api/members/show.json", params={"username": u}) or {}
        if d.get("status") != "found" or not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "V2EX", d.get("url") or f"https://www.v2ex.com/member/{u}")
        o.account(created=_ts(d.get("created")))
        o.location(d.get("location"))
        o.field("website", d.get("website"), conf=0.85)
        self._bio(o, " · ".join(x for x in (d.get("tagline"), d.get("bio")) if x))
        o.field("bitcoin address", d.get("btc"), conf=0.85)
        o.avatar(d.get("avatar_large"))
        self._linked(o, github=d.get("github"), twitter=d.get("twitter"), playstation=d.get("psn"))
        return o.items

    async def _on_bangumi(self, u, e, ctx):
        d = await self._json(ctx, f"https://api.bgm.tv/v0/users/{u}") or {}
        if not _same(d.get("username"), u):
            return []
        o = _Out(self.name, e, "Bangumi", f"https://bgm.tv/user/{d['username']}")
        o.account(user_id=d.get("id"))
        o.display(d.get("nickname"))
        self._bio(o, d.get("sign"))
        o.avatar((d.get("avatar") or {}).get("large"))
        return o.items

    async def _on_luogu(self, u, e, ctx):
        d = await self._json(ctx, "https://www.luogu.com.cn/api/user/search", params={"keyword": u}) or {}
        x = next((x for x in d.get("users") or [] if x and _same(x.get("name"), u)), None)
        if not x:
            return []
        o = _Out(self.name, e, "Luogu", f"https://www.luogu.com.cn/user/{x['uid']}")
        o.account(user_id=x["uid"])
        self._bio(o, x.get("slogan"))
        o.avatar(x.get("avatar"))
        return o.items

    async def _on_cnblogs(self, u, e, ctx):
        feed = await self._page(ctx, f"https://www.cnblogs.com/{u}/rss")
        if "<feed" not in feed or f"cnblogs.com/{u.lower()}" not in feed.lower():
            return []
        o = _Out(self.name, e, "cnblogs", f"https://www.cnblogs.com/{u}/")
        o.account(posts_in_feed=feed.count("<entry>"), last_post=tag(feed, "updated")[:10])
        author = re.search(r"<author>.*?<name>(.*?)</name>", feed, re.S)
        o.display(_text(author[1]) if author else "")
        return o.items

    async def _on_pixnet(self, u, e, ctx):
        if not re.fullmatch(r"[a-z0-9]{3,30}", u.lower()):
            return []
        m = metas(await self._page(ctx, f"https://{u.lower()}.pixnet.net/blog"))
        if "PIXNET" not in m.get("og:title", "") or "|" not in m["og:title"]:
            return []
        o = _Out(self.name, e, "PIXNET", f"https://{u.lower()}.pixnet.net/blog")
        o.account(conf=0.93)
        o.field("title", m["og:title"].split("|")[0].strip(), conf=0.8)
        self._bio(o, m.get("og:description"))
        return o.items

    async def _on_plurk(self, u, e, ctx):
        page = await self._page(ctx, f"https://www.plurk.com/{u}")
        m = metas(page)
        who = re.fullmatch(r"(.*?)\s*\[(.+?)\]", m.get("og:title", ""))
        if not who or not _same(who[2], u):
            return []
        o = _Out(self.name, e, "Plurk", f"https://www.plurk.com/{u}")
        o.account(conf=0.95)
        o.display(who[1])
        self._bio(o, m.get("og:description"))
        o.avatar(m.get("og:image"))
        return o.items

    # ---- India
    async def _on_codechef(self, u, e, ctx):
        page = await self._page(ctx, f"https://www.codechef.com/users/{u}")
        if not metas(page).get("og:title", "").lower().startswith(u.lower() + " -"):
            return []
        o = _Out(self.name, e, "CodeChef", f"https://www.codechef.com/users/{u}")
        rating = re.search(r'class="rating-number"[^>]*>\s*(\d+)', page)
        o.account(rating=rating[1] if rating else None)
        rows = {_text(k).rstrip(":").lower(): _text(v) for k, v in re.findall(r"<li>\s*<label>(.*?)</label>\s*<span[^>]*>(.*?)</span>\s*</li>", page, re.S)}
        head = re.search(r'user-details-container.*?<h1[^>]*>(.*?)</h1>', page, re.S)
        name = _text(head[1]) if head else ""
        o.name(name) if len(name.split()) > 1 else o.display(name)
        o.location(", ".join(x for x in (rows.get("city"), rows.get("state"), rows.get("country")) if x), conf=0.75)
        o.field("student or professional", rows.get("student/professional"), conf=0.75)
        o.field("school" if "institution" in rows else "organization", rows.get("institution") or rows.get("organisation"), conf=0.8)
        return o.items

    async def _on_geeksforgeeks(self, u, e, ctx):
        d = (await self._json(ctx, "https://authapi.geeksforgeeks.org/api-get/user-profile-info/", params={"handle": u}) or {}).get("data") or {}
        if not d.get("created_date"):
            return []
        o = _Out(self.name, e, "GeeksforGeeks", f"https://www.geeksforgeeks.org/user/{u}/")
        o.account(created=str(d["created_date"])[:10], problems_solved=d.get("total_problems_solved"), articles=d.get("total_articles_published"))
        name = d.get("name") or ""
        o.name(name) if len(name.split()) > 1 else o.display(name)
        o.field("school", d.get("institute_name") or d.get("school"), conf=0.8)
        o.field("organization", d.get("organization_name"), conf=0.8, role=d.get("designation"))
        o.avatar(None if "/user_web" in str(d.get("profile_image_url")) else d.get("profile_image_url"))
        return o.items

    async def _on_hackerearth(self, u, e, ctx):
        m = metas(await self._page(ctx, f"https://www.hackerearth.com/@{u}/"))
        if m.get("og:type") != "profile" or f"/{u.lower()}/" not in m.get("og:image", "").lower():
            return []
        o = _Out(self.name, e, "HackerEarth", f"https://www.hackerearth.com/@{u}/")
        o.account(conf=0.93)
        o.name(m.get("og:title", "").split("|")[0].strip())
        return o.items

    # ---- Russia and Ukraine
    async def _on_habr(self, u, e, ctx):
        d = await self._json(ctx, f"https://habr.com/kek/v2/users/{u}/card") or {}
        if not _same(d.get("alias"), u):
            return []
        o = _Out(self.name, e, "Habr", f"https://habr.com/ru/users/{d['alias']}/")
        counts = d.get("counterStats") or {}
        o.account(created=str(d.get("registerDateTime") or "")[:10], last_seen=str(d.get("lastActivityDateTime") or "")[:10], posts=counts.get("postCount"),
                  comments=counts.get("commentCount"))
        o.name(d.get("fullname"))
        o.field("speciality", d.get("speciality"), conf=0.8)
        o.field("birthday", d.get("birthday"), conf=0.8)
        place = d.get("location") or {}
        o.location(", ".join(x["title"] for x in (place.get("city"), place.get("region"), place.get("country")) if x and x.get("title")))
        for job in d.get("workplace") or []:
            o.field("employer", job.get("title") or job.get("alias"), conf=0.85)
        avatar = str(d.get("avatarUrl") or "")
        o.avatar("https:" + avatar if avatar.startswith("//") else avatar)
        more = await self._json(ctx, f"https://habr.com/kek/v2/users/{u}/whois") or {}
        self._bio(o, _text(more.get("aboutHtml")))
        for c in more.get("contacts") or []:
            if str(c.get("url") or "").startswith("http"):
                o.field(f"link ({c.get('title') or 'contact'})", c["url"], conf=0.85)
        return o.items

    async def _on_pikabu(self, u, e, ctx):
        page = await self._page(ctx, f"https://pikabu.ru/@{u}")
        for block in re.findall(r"application/ld\+json[^>]*>(.*?)</script>", page, re.S):
            d = json.loads(block)
            if isinstance(d, dict) and d.get("@type") == "Person" and _same(d.get("name"), u):
                o = _Out(self.name, e, "Pikabu", f"https://pikabu.ru/@{u}")
                o.account(user_id=d.get("identifier"))
                o.field("gender", str(d.get("gender") or "").rsplit("/", 1)[-1], conf=0.7)
                self._bio(o, d.get("description"))
                o.avatar((d.get("image") or {}).get("contentUrl") if isinstance(d.get("image"), dict) else d.get("image"))
                return o.items
        return []

    async def _on_shikimori(self, u, e, ctx):
        d = await self._json(ctx, f"https://shikimori.one/api/users/{u}", params={"is_nickname": 1}) or {}
        if not _same(d.get("nickname"), u):
            return []
        o = _Out(self.name, e, "Shikimori", f"https://shikimori.one/{d['nickname']}")
        o.account(last_seen=str(d.get("last_online_at") or "")[:10])
        name = d.get("name") or ""
        o.name(name) if len(name.split()) > 1 else o.display(name)
        o.field("gender", d.get("sex"), conf=0.7)
        o.field("age", d.get("full_years"), conf=0.7)
        o.location(d.get("location"))
        o.field("website", d.get("website"), conf=0.85)
        self._bio(o, d.get("about"))
        o.avatar((d.get("image") or {}).get("x160") or d.get("avatar"))
        return o.items

    async def _on_dou(self, u, e, ctx):
        m = metas(await self._page(ctx, f"https://dou.ua/users/{u.lower()}/"))
        if f"dou.ua/users/{u.lower()}/" not in m.get("og:url", "").lower():
            return []
        o = _Out(self.name, e, "DOU", f"https://dou.ua/users/{u.lower()}/")
        o.account(conf=0.93)
        o.name(m.get("og:title"))
        self._bio(o, m.get("description"))
        o.avatar(m.get("og:image"))
        return o.items

    # ---- everywhere
    async def _on_wakatime(self, u, e, ctx):
        d = (await self._json(ctx, f"https://wakatime.com/api/v1/users/{u}") or {}).get("data") or {}
        if not str(d.get("profile_url") or "").lower().endswith("@" + u.lower()):
            return []
        o = _Out(self.name, e, "WakaTime", d["profile_url"])
        o.account(created=str(d.get("created_at") or "")[:10])
        o.name(d.get("full_name"))
        o.location((d.get("city") or {}).get("title"), conf=0.85)
        o.field("website", d.get("human_readable_website"), conf=0.85)
        o.email(d.get("public_email"))
        o.avatar(d.get("photo"))
        self._bio(o, d.get("bio"))
        self._linked(o, github=d.get("github_username"), twitter=d.get("twitter_username"), linkedin=d.get("linkedin_username"))
        return o.items

    async def _on_speakerdeck(self, u, e, ctx):
        page = await self._page(ctx, f"https://speakerdeck.com/{u}")
        m = re.search(rf"<title>\s*(.+?) \(@{re.escape(u)}\) on Speaker Deck", page, re.I)
        if not m:
            return []
        o = _Out(self.name, e, "Speaker Deck", f"https://speakerdeck.com/{u}")
        o.account(conf=0.95)
        o.name(htmlmod.unescape(m[1]))
        face = re.search(r'class="avatar avatar-lg"[^>]*\bsrc="([^"]+)', page)
        o.avatar(htmlmod.unescape(face[1]) if face else None)
        return o.items
