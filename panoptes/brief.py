"""The one-page brief a case opens on: who this most likely is and how sure that is, how we know, who else it could
be, what is still missing, and the one question whose answer would settle the most.

Nothing here is new evidence: it reads the profile and the identity resolver and says it in a few lines. Everything
behind it stays in the profile, the list of people and the findings."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass, field

# what a well-understood subject has, and how the brief asks for it when it's missing
GAPS = (("identity", "Name", "a full name"), ("places", "Place", "where they live"),
        ("work", None, "where they work or study"), ("contact", "Email", "an email address"),
        ("contact", "Phone", "a phone number"), ("media", None, "a photo"),
        ("social", None, "a social-media account"))


def _accountish(label: str) -> bool:
    return "(" not in label and not label.lower().startswith(("likely alt", "possible alt"))


# what the brief shows, in order: the facts that say who somebody is, then where they are found
KEY_FACTS = (("identity", lambda x: x in ("Name", "Alias / display name") or x.lower().startswith("born")),
             ("contact", lambda x: x in ("Email", "Phone", "Website / domain")),
             ("places", lambda x: x in ("Place", "Address")),
             ("work", lambda x: "works at" in x or x.lower().startswith(("office", "past employer", "job", "title", "employer", "school"))),
             ("family", lambda x: True),
             ("education", lambda x: x.lower().startswith(("education", "educated at", "academic degree", "certificate", "thesis"))),
             ("legal", lambda x: "name match" not in x.lower()),
             ("travel", lambda x: x == "Countries"),
             ("social", _accountish), ("dev", _accountish), ("gaming", _accountish))


# unconfirmed, but what an investigator would look at next; how many of each the brief names
LEADS = (("places", lambda x: x == "Address" or x.startswith("Likely family home"), 3), ("contact", lambda x: x in ("Phone", "Email"), 3),
         ("work", lambda x: True, 3), ("education", lambda x: True, 3), ("legal", lambda x: True, 3), ("associates", lambda x: True, 3), ("vehicles", lambda x: True, 2))


@dataclass
class Brief:
    who: str = ""
    match: str = ""                                     # the best candidate's pages, when they show another name
    sure: float = 0.0
    words: str = ""                                     # 'very likely', 'unclear' ...
    facts: list[tuple[str, str, str]] = field(default_factory=list)   # label, value, confidence label
    leads: list[tuple[str, str, str]] = field(default_factory=list)   # the best of what isn't certain: label, value, confidence
    because: list[str] = field(default_factory=list)
    rivals: list[tuple[str, float, str]] = field(default_factory=list)  # label, probability, what sets them apart
    missing: list[str] = field(default_factory=list)
    ask: str = ""
    counts: dict = field(default_factory=dict)


def sure_words(p: float) -> str:
    return ("nearly certain" if p >= 0.95 else "very likely" if p >= 0.85 else "likely" if p >= 0.65 else
            "possible" if p >= 0.4 else "unclear")


def build_brief(profile) -> Brief:
    b = Brief()
    if profile.headline.get("thing"):
        return _about_a_thing(profile, b)
    who = profile.people
    lead = who.people[0] if who and who.people else None
    h = profile.headline
    b.who = (h.get("name") or (lead.label if lead else "") or "").strip()
    if lead:
        b.sure = lead.probability
        from panoptes.identity import fold
        if lead.label and fold(lead.label) != fold(b.who):
            b.match = f"{lead.label} ({', '.join(dict.fromkeys(x.title for x in lead.pages[:4]))})"
        b.because = [w for w in lead.why if not w.startswith("you said")][:4]
        if lead.answered == "right":
            b.because.insert(0, "you confirmed these pages are theirs")
        from panoptes.identity import IDENTIFYING
        # a rival is somebody: a group of pages that only shows a place or a picture isn't
        others = [p for p in who.people[1:] if p.probability >= 0.1 and p.answered != "wrong"
                  and any(p.facts.get(k) for k in IDENTIFYING) and p.facts.get("name")]
        # (pages with an address or handle but no name stay on the list of people; here they'd read as
        # "could also be: someone@example.com", which says nothing about who that is)
        for p in others[:4]:
            apart = [w for w in p.why if w.startswith("different")][:1]
            b.rivals.append((p.label, p.probability, apart[0] if apart else "nothing separates them yet"))
        q = who.question()
        if q is not None:
            b.ask = f"Is {q.label} ({', '.join(x.title for x in q.pages[:3])}) the person you're looking for?"
    else:
        b.sure = 1.0 if b.who else 0.0
    b.words = sure_words(b.sure) if lead else ("given" if b.who else "nothing yet")
    for sec_key, pick in KEY_FACTS:
        sec = profile.section(sec_key)
        if sec is None or len(b.facts) >= 9:
            continue
        for it in [i for i in sec.items if pick(i.label) and i.status in ("confirmed", "likely", "given")][:2]:
            b.facts.append((it.label, it.value[:120], "given" if it.status == "given" else it.confidence_label))
    shown, leads = {v for _, v, _ in b.facts}, []
    for key, pick, most in LEADS:
        sec = profile.section(key)
        items = [i for i in sec.items if pick(i.label) and i.status in ("possible", "likely", "confirmed") and i.confidence >= 0.3
                 and i.value[:120] not in shown] if sec else []
        for it in sorted(items, key=lambda i: -i.confidence)[:most]:
            # a listing that leaves out part of the name may be a namesake's: say so where it is read
            part = next((m[1] for f in it.findings if (m := re.search(r"(without the (?:family name|patronymic) [^\s,]+)", str(f.data.get("note"))))), "")
            said = "" if not part or part in it.label else f", {part}"
            leads.append((it.confidence, (it.label, it.value[:120], f"{it.confidence:.0%}{said}")))
    b.leads = [x for _, x in sorted(leads, key=lambda x: -x[0])[:12]]
    have = {(s.key, i.label) for s in profile.sections for i in s.items if i.status != "rejected"}
    keys = {s.key for s in profile.sections if s.items}
    b.missing = [say for key, label, say in GAPS if (key, label) not in have and (label is not None or key not in keys)
                 and not (say == "a full name" and len(b.who.split()) >= 2)]
    b.counts = {"accounts": h.get("accounts", 0), "confirmed": h.get("confirmed", 0), "findings": profile.findings,
                "people": len(who.people) if who else 0}
    return b


def _about_a_thing(profile, b: Brief) -> Brief:
    """A car, a flight, a link or an ID number: what it is and where it was, not which person facts are missing."""
    b.who, b.sure, b.words = profile.headline["thing"], 1.0, "given"
    seen = set()
    for key in ("vehicles", "places", "work", "associates", "identity", "accounts", "activity", "infra", "finance", "web"):
        sec = profile.section(key)
        for it in sec.items if sec else []:
            if it.status in ("given", "rejected") or it.label in seen or len(b.facts) >= 9 or (key != "vehicles" and not any(
                    f.source in ("aircraft", "flight", "vehicle-registers", "ship-registers", "is-land",
                                 "is-tourism", "is-transport", "reykjavik-records", "address-registers", "at-address",
                                 "link-reader", "ad-accounts", "id-numbers") for f in it.findings)):
                continue
            seen.add(it.label)
            b.facts.append((it.label, it.value[:160], it.confidence_label))
    b.counts = {"findings": profile.findings, "people": 0, "accounts": 0, "confirmed": profile.headline.get("confirmed", 0)}
    return b


def brief_html(b: Brief, accent: str = "#d4a017") -> str:
    e = html.escape
    color = "#3fb950" if b.sure >= 0.85 else "#d29922" if b.sure >= 0.5 else "#8b949e"
    out = [f"<table width='100%' cellspacing='0' cellpadding='10' style='border:1px solid #30363d;margin:6px 0 14px 0'>"
           f"<tr><td>"
           f"<div style='font-size:11px;color:#8b949e;letter-spacing:1px'>BRIEF</div>"
           f"<div style='font-size:17px;margin:2px 0'><b>{e(b.who or 'Not known yet')}</b> &nbsp;"
           f"<span style='color:{color}'>{e(b.words)}{f' · {b.sure:.0%}' if b.who and b.words != 'given' else ''}</span></div>"]
    if b.match:
        out.append(f"<div><span style='color:#8b949e'>Best match:</span> {e(b.match)}</div>")
    if b.because:
        out.append(f"<div><span style='color:#8b949e'>How we know:</span> {e('; '.join(b.because))}</div>")
    if b.facts:
        out.append("<table cellspacing='0' cellpadding='2' style='margin-top:6px'>" + "".join(
            f"<tr><td style='color:#8b949e;padding-right:14px'>{e(label)}</td><td>{e(value)}</td>"
            f"<td style='padding-left:10px'><small style='color:#8b949e'>{e(conf)}</small></td></tr>"
            for label, value, conf in b.facts) + "</table>")
    if b.leads:
        out.append("<div style='margin-top:6px;color:#8b949e'>Leads to check (found by name, not confirmed)</div>"
                   "<table cellspacing='0' cellpadding='2'>" + "".join(
                       f"<tr><td style='color:#8b949e;padding-right:14px'>{e(label)}</td><td>{e(value)}</td>"
                       f"<td style='padding-left:10px'><small style='color:#8b949e'>{e(conf)}</small></td></tr>"
                       for label, value, conf in b.leads) + "</table>")
    if b.rivals:
        out.append("<div style='margin-top:4px'><span style='color:#8b949e'>Could also be:</span> " + "; ".join(
            f"{e(name)} <small style='color:#6e7681'>{p:.0%} · {e(apart)}</small>" for name, p, apart in b.rivals)
            + " <small>(compared below)</small></div>")
    if b.missing:
        out.append(f"<div style='margin-top:4px'><span style='color:#8b949e'>Still missing:</span> {e(', '.join(b.missing))}</div>")
    if b.ask:
        out.append(f"<div style='margin-top:4px'><b style='color:{accent}'>Next:</b> {e(b.ask)} "
                   f"<small>(answer below, under Whose pages these are)</small></div>")
    out.append("</td></tr></table>")
    return "".join(out)


def brief_text(b: Brief) -> str:
    lines = [f"{b.who or 'Not known yet'} - {b.words}" + (f" ({b.sure:.0%})" if b.who and b.words != "given" else "")]
    if b.match:
        lines.append("Best match: " + b.match)
    if b.because:
        lines.append("How we know: " + "; ".join(b.because))
    for label, value, conf in b.facts:
        lines.append(f"  {label}: {value} [{conf}]")
    if b.leads:
        lines.append("Leads to check (found by name, not confirmed):")
    for label, value, conf in b.leads:
        lines.append(f"  {label}: {value} [{conf}]")
    for name, p, apart in b.rivals:
        lines.append(f"Could also be: {name} ({p:.0%}) - {apart}")
    if b.missing:
        lines.append("Still missing: " + ", ".join(b.missing))
    if b.ask:
        lines.append("Next: " + b.ask)
    return "\n".join(lines)
