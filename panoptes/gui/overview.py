"""The Overview tab: the subject as a page you can read from top to bottom.

A header with their picture, the brief, the pictures found, one card per account with what that profile says, every other
section as a table, and whose pages were found. Long sections open with a click; nothing is left out."""
from __future__ import annotations

import html
import re

ACCENT = "#d4a017"
FONTS = "-apple-system, 'Segoe UI', 'Helvetica Neue', Ubuntu, 'Noto Sans', Arial, sans-serif"
STATUS_COLORS = {"given": "#a371f7", "confirmed": "#3fb950", "likely": "#e3b341", "possible": "#f0883e",
                 "unverified": "#6e7681", "rejected": "#f85149"}
SEV_COLORS = {"high": "#f85149", "medium": "#d29922", "low": "#58a6ff", "info": "#8b949e"}
ACCOUNT_SECTIONS = ("social", "gaming", "dev", "accounts")
FIRST = {"identity": 14, "insights": 12, "contact": 14, "places": 10, "social": 16, "gaming": 12, "dev": 12, "accounts": 12,
         "timeline": 15}
PICTURES = 12
PLAIN = re.compile(r"avatar|photo|picture|user ?id|^id$|profile image", re.I)


def zoom(url: str, tag: str, caption: str = "") -> str:
    """A picture that opens large when clicked."""
    from urllib.parse import quote
    return f"<a href='panoptes://image?u={quote(url, safe='')}&c={quote(caption, safe='')}'>{tag}</a>" if tag else ""


def legend() -> str:
    return " &nbsp; ".join(f"<span style='color:{c}'>●</span> {s + (' by you' if s in ('given', 'rejected') else '')}"
                           for s, c in STATUS_COLORS.items())


def is_picture(url) -> bool:
    return isinstance(url, str) and url.startswith("http")


def picture_of(item) -> str | None:
    """The picture an account shows of its owner."""
    for f in item.findings:
        for k in ("avatar", "image", "thumbnail"):
            if is_picture(f.data.get(k)):
                return f.data[k]
    return next((v for label, v in item.facts if re.search(r"avatar|photo|picture", label, re.I) and is_picture(v)), None)


def _same(url: str) -> str:
    """One picture can be linked in several sizes: the address without its options."""
    return re.sub(r"[?#].*$", "", url).lower()


def pictures(profile) -> list[tuple[str, str, float]]:
    """(address, where from, certainty) of every picture found of the subject, the most certain first, each once."""
    out: dict[str, tuple[str, str, float]] = {}
    media = profile.section("media")
    faces = {_same(u) for it in (media.items if media else []) for f in it.findings if f.category == "face"
             for u in (f.url, f.value, f.data.get("image")) if is_picture(u)}
    for key in (*ACCOUNT_SECTIONS, "media"):
        sec = profile.section(key)
        for it in sec.items if sec else []:
            if it.status == "rejected":
                continue
            if key == "media":
                shows = it.value if any(f.category == "image" for f in it.findings) else None
            else:
                shows = picture_of(it)
            if is_picture(shows) and not re.search(r"default|opengraph|placeholder|no-?avatar", shows, re.I):
                was = out.get(_same(shows))
                if was is None or it.confidence > was[2]:
                    out[_same(shows)] = (shows, re.sub(r"\s*\(.*?\)| avatar$", "", it.label), it.confidence)
    return sorted(out.values(), key=lambda x: (-(_same(x[0]) in faces and x[2] >= 0.6), -x[2]))      # a face says most


class Overview:
    """Writes the page. `image(url, size)` gives the <img> tag of a picture that has been fetched, '' while it hasn't."""

    def __init__(self, image, opened: set[str], width: int = 560):
        self.image, self.opened, self.width = image, opened, width

    def page(self, profile, case: str = "", notes: str = "") -> str:
        from panoptes.brief import brief_html, build_brief
        from panoptes.report import people_html
        parts = [f"<div style=\"font-family:{FONTS};color:#e6edf3\">", self._header(profile, case, notes)]
        if profile.final or profile.people:
            parts.append(brief_html(build_brief(profile), ACCENT))
        parts.append(self._gallery(profile))
        accounts = [s for s in profile.sections if s.key in ACCOUNT_SECTIONS]
        for sec in profile.sections:
            if sec.key not in ACCOUNT_SECTIONS:
                parts.append(self._table(sec))
            elif accounts and sec is accounts[0]:
                parts += [self._cards(s) for s in accounts]
        who = profile.people
        if who and (who.people or who.blank):
            parts.append(self._title("Whose pages these are", len(who.people)) + people_html(who, links=True))
        if not profile.sections:
            parts.append("<p style='color:#8b949e'>Nothing found yet.</p>")
        parts.append(f"<p style='color:#8b949e;font-size:11px'>{legend()}</p></div>")
        return "".join(parts)

    def _title(self, text: str, n: int) -> str:
        return (f"<table width='100%' cellpadding='0' cellspacing='0' style='margin-top:18px;margin-bottom:6px'><tr>"
                f"<td style='border-bottom:1px solid #30363d;padding-bottom:4px'><span style='font-size:15px;font-weight:600;"
                f"color:#e6edf3'>{html.escape(text)}</span> <span style='color:#8b949e'>{n}</span></td></tr></table>")

    def _more(self, sec, shown: int) -> str:
        if sec.key in self.opened and sec.total > FIRST.get(sec.key, 8):
            return f"<p><a href='panoptes://fold?section={sec.key}' style='color:#58a6ff'>Show fewer</a></p>"
        if len(sec.items) <= shown:
            return ""
        return (f"<p><a href='panoptes://unfold?section={sec.key}' style='color:#58a6ff'>Show all {len(sec.items)}</a></p>")

    def _items(self, sec) -> list:
        n = len(sec.items) if sec.key in self.opened else FIRST.get(sec.key, 8)
        return sec.items[-n:] if sec.key == "timeline" else sec.items[:n]

    def _header(self, profile, case, notes) -> str:
        e, h = html.escape, profile.headline
        state = ("<span style='color:#3fb950'>finished</span>" if profile.final else
                 f"<span style='color:{ACCENT}'>live, updating as results arrive</span>")
        facts = [e(x) for x in (h.get("place"), h.get("time_zone")) if x]
        numbers = [(h.get("accounts", 0), "accounts"), (h.get("emails", 0), "emails"), (h.get("phones", 0), "phones"),
                   (h.get("confirmed", 0), "confirmed"), (profile.findings, "findings")]
        boxes = "".join(f"<td style='padding-right:22px'><span style='font-size:17px;font-weight:600'>{e(str(n))}</span><br>"
                        f"<span style='color:#8b949e;font-size:11px'>{what}</span></td>" for n, what in numbers)
        face = next((zoom(url, tag, where) for url, where, _ in pictures(profile)[:6] if (tag := self.image(url, 96))), "")
        text = (f"<div style='color:#8b949e;font-size:11px'>Profile · {state}</div>"
                f"<div style='font-size:24px;font-weight:700;color:{ACCENT}'>{e(h.get('name') or case or 'Unknown subject')}</div>"
                + (f"<div style='font-size:14px;color:#c9d1d9'>{' · '.join(facts)}</div>" if facts else "")
                + (f"<div style='color:#8b949e'>Exposure {e(str(h['exposure']))}</div>" if h.get("exposure") else "")
                + f"<table cellpadding='0' cellspacing='0' style='margin-top:8px'><tr>{boxes}</tr></table>"
                + (f"<p style='color:#c9d1d9'>{e(notes)}</p>" if notes else ""))
        left = f"<td width='112' valign='top'>{face}</td>" if face else ""
        return f"<table width='100%' cellpadding='0' cellspacing='0'><tr>{left}<td valign='top'>{text}</td></tr></table>"

    def _gallery(self, profile) -> str:
        found = pictures(profile)
        shown = found if "pictures" in self.opened else found[:PICTURES]
        cells = [(f"<td align='center' valign='top' width='84' style='padding:4px'>{zoom(u, tag, where)}"
                  f"<br><span style='font-size:10px;color:#8b949e'>{html.escape(where[:16])}<br>{sure:.0%}</span></td>")
                 for u, where, sure in shown if (tag := self.image(u, 72))]
        if not cells:
            return ""
        n = max(2, (self.width - 30) // 84)
        rows = "".join("<tr>" + "".join(cells[i:i + n]) + "</tr>" for i in range(0, len(cells), n))
        link = ("<p><a href='panoptes://unfold?section=pictures' style='color:#58a6ff'>Show all "
                f"{len(found)}</a></p>" if len(found) > len(shown) else "")
        return self._title("Pictures", len(found)) + f"<table cellpadding='0' cellspacing='0'>{rows}</table>{link}"

    def _cards(self, sec) -> str:
        items = self._items(sec)
        n = 1 if self.width < 460 else 2 if self.width < 1000 else 3
        cards = [self._card(it, 100 // n) for it in items]
        cards += [f"<td width='{100 // n}%'></td>"] * (-len(cards) % n)
        rows = "".join("<tr>" + "".join(cards[i:i + n]) + "</tr>" for i in range(0, len(cards), n))
        return (self._title(sec.title, sec.total)
                + f"<table width='100%' cellspacing='6' cellpadding='8'>{rows}</table>" + self._more(sec, len(items)))

    def _card(self, it, share: int) -> str:
        e = html.escape
        dot = STATUS_COLORS.get(it.status, "#8b949e")
        shown = it.value.split("//")[-1].removeprefix("www.").rstrip("/")
        name = f"<a href='{e(it.url, quote=True)}' style='color:#58a6ff'>{e(shown if len(shown) <= 44 else shown[:43] + '…')}</a>" if it.url else e(it.value[:90])
        seen, facts = set(), []
        for k, v in it.facts:               # 'Name' and 'Display name' often say the same
            if not PLAIN.search(k) and not v.startswith("http") and v.lower() not in seen:
                seen.add(v.lower())
                facts.append((k, v))
        facts = facts[:6]
        lines = "".join(f"<br><span style='color:#8b949e'>{e(k)}:</span> {e(v[:140])}{'…' if len(v) > 140 else ''}" for k, v in facts)
        url = picture_of(it)
        face = zoom(url, self.image(url, 44), re.sub(r" *[(].*?[)]", "", it.label)) if url else ""
        left = f"<td width='52' valign='top'>{face}</td>" if face else ""
        return (f"<td width='{share}%' valign='top' bgcolor='#161b22' style='border:1px solid #30363d'>"
                f"<table width='100%' cellpadding='0' cellspacing='0'><tr>{left}<td valign='top'>"
                f"<span style='color:{dot}'>●</span> <b>{e(re.sub(r' *[(].*?[)]', '', it.label)[:40])}</b> "
                f"<span style='color:{dot};font-size:11px'>{e(it.status)} {it.confidence:.0%}</span><br>{name}{lines}"
                f"</td></tr></table></td>")

    def _table(self, sec) -> str:
        e, rows = html.escape, []
        items = self._items(sec)
        for it in items:
            if sec.key == "insights":
                color = SEV_COLORS.get(it.severity or "info", "#8b949e")
                rows.append(f"<tr><td width='26%' valign='top' style='color:{color}'><b>{e(it.label)}</b></td>"
                            f"<td valign='top'>{e(it.value)}</td><td></td></tr>")
                continue
            value = it.value if len(it.value) <= 400 else it.value[:400] + "…"
            if it.url:
                value = f"<a href='{e(it.url, quote=True)}' style='color:#58a6ff'>{e(value)}</a>"
            else:
                value = e(value)
            dot = STATUS_COLORS.get(it.status, "#8b949e")
            src = ", ".join(sorted(it.sources - {"correlation"}))[:80]
            label = (it.date or it.label) if sec.key == "timeline" else it.label
            extra = f"{e(it.label[:60])}: " if sec.key == "timeline" and it.date else ""
            rows.append(f"<tr><td width='26%' valign='top' style='color:#8b949e'><span style='color:{dot}'>●</span> {e(label[:60])}</td>"
                        f"<td valign='top'>{extra}{value}" + (f"<br><span style='color:#6e7681;font-size:11px'>{e(src)}</span>" if src else "")
                        + f"</td><td align='right' valign='top' width='48' style='color:{dot}'>{it.confidence:.0%}</td></tr>")
        return (self._title(sec.title, sec.total) + f"<table width='100%' cellpadding='3' cellspacing='0'>{''.join(rows)}</table>"
                + self._more(sec, len(items)))
