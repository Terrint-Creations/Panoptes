"""Export reports: HTML (with relationship graph), JSON, CSV and STIX 2.1 (OpenCTI / MISP import)."""
from __future__ import annotations

import csv
import datetime as dt
import html
import io
import json
import uuid
from urllib.parse import quote
from xml.sax.saxutils import escape as xml_escape, quoteattr
from pathlib import Path

from panoptes import __version__
from panoptes.breachintel import display, listed, rows as breach_rows
from panoptes.models import Entity, Report

CATEGORY_ORDER = ["summary", "insight", "account", "alt-account", "profile", "family", "person", "face-match", "image-link",
                  "address", "location", "geo", "sun", "weather", "email", "breach", "threat", "darkweb", "onion", "associate",
                  "travel", "activity", "relationship", "company", "key", "phone", "wallet", "vehicle", "file", "face", "metadata",
                  "software", "image", "image-match", "registration", "dns", "tls", "subdomain", "related-domain",
                  "lookalike", "web", "url", "network", "geolocation", "exposure", "archive", "lead"]
SEV_ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}


def category_rank(cat: str) -> int:
    return CATEGORY_ORDER.index(cat) if cat in CATEGORY_ORDER else len(CATEGORY_ORDER)


def to_json(report: Report) -> str:
    from panoptes.profile import build_profile
    from panoptes.identity import owners
    data, theirs = report.to_dict(), owners(report)
    for row, f in zip(data["findings"], report.sorted_findings()):
        if f.key() in theirs:
            row["ownership"] = round(theirs[f.key()], 3)
    data["profile"] = build_profile(report, final=True).to_dict()
    return json.dumps(data, indent=2, ensure_ascii=False, default=str)


STATUS_CSS = {"given": "#a371f7", "confirmed": "#3fb950", "likely": "#d29922", "possible": "#f0883e",
              "unverified": "var(--mut)"}


def profile_html(report: Report) -> str:
    """The merged subject profile as collapsible sections, all open."""
    from panoptes.profile import build_profile
    e = html.escape
    p = build_profile(report, final=True)
    h = p.headline
    facts = " · ".join(e(x) for x in (h.get("place"), h.get("time_zone")) if x)
    chips = (f"{h.get('accounts', 0)} accounts · {h.get('emails', 0)} emails · {h.get('phones', 0)} phones · "
             f"{h.get('confirmed', 0)} confirmed facts" + (f" · exposure {e(h['exposure'])}" if h.get("exposure") else ""))
    out = [f'<section class="profile"><h2>Profile <small>every finding, merged</small></h2>'
           f'<div class="headline"><div class="pname">{e(h.get("name") or "Unknown subject")}</div>'
           f'{f"<div>{facts}</div>" if facts else ""}<div class="meta">{chips}</div></div>']
    from panoptes.brief import brief_html, build_brief
    out.append(brief_html(build_brief(p)))
    if p.people and p.people.people:
        out.append(people_html(p.people))
    for sec in p.sections:
        rows = []
        for it in sec.items:
            val = e(it.value)
            if it.url:
                val = f'<a href="{e(it.url)}" target="_blank" rel="noopener noreferrer">{val}</a>'
            if sec.key == "insights":
                rows.append(f'<tr class="sev-{e(it.severity or "info")}"><td>{e((it.severity or "info").upper())}</td>'
                            f'<td><b>{e(it.label)}</b> - {val}</td><td></td><td></td></tr>')
                continue
            dot = STATUS_CSS.get(it.status, "var(--mut)")
            rows.append(f'<tr><td><span style="color:{dot}">●</span> {e(it.label)}</td><td class="val">{val}</td>'
                        f'<td class="src">{e(", ".join(sorted(it.sources)))}</td>'
                        f'<td>{it.confidence_label} <small class="src">{e(it.status)}</small></td></tr>')
        out.append(f'<details open><summary>{e(sec.title)} '
                   f'<small>{sec.total}</small></summary><table><tbody>{"".join(rows)}</tbody></table></details>')
    out.append('<p class="src legend"><span style="color:#a371f7">● given by you</span> · <span style="color:#3fb950">● confirmed</span> (2+ independent pieces of evidence, or your own verdict) · '
               '<span style="color:#d29922">● likely</span> · <span style="color:#f0883e">● possible</span> · ● unverified</p>'
               '</section>')
    return "".join(out)


CERTAINTY = {"confirmed": ("#f85149", "Confirmed"), "likely": ("#f0883e", "Likely"), "possible": ("#d29922", "Possible"),
             "unknown": ("#8b949e", "Not documented"), "reported": ("#8b949e", "Reported")}


def breach_html(report: Report, limit: int | None = None) -> str:
    """Every breach as a card: what leaked, where, when, how sure, who says so. Inline styles only, so the same
    markup works in the HTML report and in the app."""
    e = html.escape
    rows = breach_rows(report)
    if not rows:
        return ""
    own = [r for r in rows if r["title"] == "Data breach" and not r["doubtful"]]
    from panoptes.breachintel import by_type
    parts = []
    worst = by_type([r["finding"] for r in own if r["target"].startswith(("email:", "phone:"))])
    if worst:
        cells = "".join(
            f"<tr><td style='padding:3px 12px 3px 0'><b>{e(t)}</b></td><td style='padding:3px 12px 3px 0'>{len(fs)}</td><td>"
            f"{e(', '.join(dict.fromkeys(f.value for f in fs)))}</td></tr>"
            for t, fs in worst.items())
        parts.append("<h3>What has leaked</h3><table><tr><td><small>Kind of data</small></td><td><small>Breaches</small></td>"
                     f"<td><small>Where</small></td></tr>{cells}</table>")
    parts.append("<p><small><b style='color:#f85149'>Confirmed</b>: the leaked record was seen. "
                 "<b style='color:#f0883e'>Likely</b>: the identifier is listed in the breach and the breach is documented "
                 "to hold these fields. <b style='color:#d29922'>Possible</b>: only an account on a breached service is "
                 "known. Passwords themselves are never shown or stored.</small></p>")
    last = None
    for r in rows[:limit]:
        group = ("Unverified leads" if r["doubtful"] else "Possible exposure (inferred)" if r["title"] == "Possible exposure"
                 else "Breaches" if r["title"] == "Data breach" else "Other exposure")
        if group != last:
            parts.append(f"<h3>{e(group)}</h3>")
            last = group
        color, word = CERTAINTY.get(r["certainty"], CERTAINTY["reported"])
        name = e(r["breach"])
        if r["url"]:
            name = f'<a href="{e(r["url"])}" target="_blank" rel="noopener noreferrer">{name}</a>'
        lines = []
        for label, types in (("Leaked", r["confirmed"]), ("Likely leaked", r["likely"]), ("May include", r["possible"])):
            if types:
                lines.append(f"<b>{label}:</b> {e(listed(types, r['passwords'], 40))}")
        if r["where"]:
            lines.append(f"<b>Where:</b> {e(r['where'])}")
        if r["accounts"]:
            lines.append(f"<b>Size:</b> {e(r['accounts'])} accounts")
        if r["note"]:
            lines.append(e(r["note"]))
        if r["about"]:
            lines.append(f"<small>{e(r['about'])}</small>")
        lines.append(f"<small>{e(r['target'])} · {int(r['confidence'] * 100)}% · {e(', '.join(r['sources']))}"
                     + ("" if r["title"] == "Data breach" else f" · {e(r['title'])}") + "</small>")
        parts.append(f"<p style='margin:10px 0'><b style='color:{color}'>{word}</b> &nbsp;<b>{name}</b>"
                     + (f" &nbsp;{e(r['when'])}" if r["when"] else "") + "<br>" + "<br>".join(lines) + "</p>")
    if limit and len(rows) > limit:
        parts.append(f"<p><small>… {len(rows) - limit} more in the full results</small></p>")
    return "".join(parts)


def people_html(who, links: bool = False) -> str:
    """The candidate board: the people behind a search's pages as cards, most likely the subject first, grouped by
    how likely each is; every page and every reason shown. `links`: answer links for the app."""
    e = html.escape
    parts = []
    q = who.question()

    def ask(i):
        base = f"panoptes://person?key={quote(who.people[i].keys[0], safe='')}&answer="
        return (f" <a href='{base}yes'>This is them</a> · <a href='{base}no'>Someone else</a>"
                + (f" · <a href='{base}clear'>Undo</a>" if who.people[i].answered else ""))
    if links and q is not None:
        parts.append(f"<p><b style='color:#d4a017'>Is this them?</b> {e(q.summary)}"
                     f" ({e(', '.join(x.title for x in q.pages))}){ask(who.people.index(q))}</p>")

    def card(i, p):
        color = "#3fb950" if p.probability >= 0.85 else "#d29922" if p.probability >= 0.5 else "#8b949e"
        facts = "<br>".join(f"<span style='color:#8b949e'>{e(k)}:</span> {e(', '.join(sorted(v.values())))}"
                            for k, v in p.written.items() if k not in ("link", "avatar"))
        pages = " · ".join(f'<a href="{e(x.url)}" target="_blank" rel="noopener noreferrer">{e(x.title)}</a>' for x in p.pages)
        count = (f"{p.tied} page(s) tied by evidence, {p.loose} only by the name" if p.loose
                 else f"{len(p.pages)} page(s)")
        return (f"<td valign='top' width='50%' style='border:1px solid #30363d;padding:8px'>"
                f"<b style='color:{color};font-size:15px'>{p.probability:.0%}</b> &nbsp;<b>{e(p.label)}</b>"
                f"{ask(i) if links else ''}<br><small>{e(count)}</small><br>{facts}"
                f"{'<br>' if facts else ''}{pages}<br><small>{e('; '.join(p.why))}</small></td>")

    groups = (("Probably the subject", lambda p: p.probability >= 0.5),
              ("Could be the subject", lambda p: 0.15 <= p.probability < 0.5),
              ("Other people with this name or handle", lambda p: p.probability < 0.15))
    for title, test in groups:
        members = [(i, p) for i, p in enumerate(who.people) if test(p)]
        if not members:
            continue
        rows = "".join("<tr>" + "".join(card(i, p) for i, p in members[k:k + 2])
                       + ("<td></td>" if len(members[k:k + 2]) == 1 else "") + "</tr>"
                       for k in range(0, len(members), 2))
        parts.append(f"<h4 style='margin:12px 0 4px 0'>{e(title)} <small>({len(members)})</small></h4>"
                     f"<table width='100%' cellspacing='6' cellpadding='0'>{rows}</table>")
    if who.blank:
        blank = " · ".join(f'<a href="{e(x.url)}" target="_blank" rel="noopener noreferrer">{e(x.title)}</a> '
                           f'<small>{who.ownership[x.key]:.0%}</small>' for x in who.blank)
        parts.append(f"<p><b>Pages that say nothing about their owner</b> ({len(who.blank)})<br>{blank}</p>")
    body = "".join(parts)
    return body if links else (f'<details open><summary>People <small>whose pages these are, and how likely each is the '
                               f'subject</small></summary><div style="padding:0 16px">{body}</div></details>')


def to_markdown(report: Report) -> str:
    """The merged profile and the breach explanations as Markdown (for notes, tickets and wikis)."""
    from panoptes.profile import build_profile
    p = build_profile(report, final=True)
    h = p.headline

    def clean(v):
        return " ".join(str(v).split()).replace("|", "\\|")
    out = [f"# {clean(report.meta.get('case') or h.get('name') or ', '.join(t.value for t in report.targets))}", "",
           f"Targets: {', '.join(map(str, report.targets))}  ",
           f"Searched: {dt.datetime.fromtimestamp(report.started).strftime('%Y-%m-%d %H:%M')} · "
           f"{len(report.findings)} findings · {len(report.entities)} entities · Panoptes {__version__}", ""]
    if report.meta.get("notes"):
        out += [str(report.meta["notes"]), ""]
    for sec in p.sections:
        out += [f"## {sec.title} ({sec.total})", ""]
        if sec.key == "insights":
            out += [f"- **{(i.severity or 'info').upper()}** {clean(i.label)}: {clean(i.value)}" for i in sec.items]
        else:
            out += [f"- **{clean(i.label)}:** {clean(i.value)}" + (f" <{i.url}>" if i.url and i.url not in i.value else "")
                    + f" _({i.confidence_label} {i.status}; {', '.join(sorted(i.sources))})_" for i in sec.items]
        out.append("")
    return "\n".join(out)


def to_graphml(report: Report) -> str:
    """The relationship graph for Gephi, yEd or Cytoscape."""
    g = graph_data(report)
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
           '<key id="label" for="node" attr.name="label" attr.type="string"/>',
           '<key id="type" for="node" attr.name="type" attr.type="string"/>',
           '<key id="url" for="node" attr.name="url" attr.type="string"/>',
           '<key id="rel" for="edge" attr.name="label" attr.type="string"/>', '<graph edgedefault="directed">']

    def text(v):
        return xml_escape("".join(c for c in str(v or "") if c in "\t\n" or ord(c) >= 32))
    for n in g["nodes"]:
        out.append(f'<node id={quoteattr(text(n["id"]))}><data key="label">{text(n["label"])}</data>'
                   f'<data key="type">{text(n["group"])}</data><data key="url">{text(n.get("url"))}</data></node>')
    for i, x in enumerate(g["edges"]):
        out.append(f'<edge id="e{i}" source={quoteattr(text(x["from"]))} target={quoteattr(text(x["to"]))}>'
                   f'<data key="rel">{text(x.get("label"))}</data></edge>')
    return "\n".join(out + ["</graph>", "</graphml>"])


def to_csv(report: Report) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["target", "category", "title", "value", "url", "confidence", "sources", "theirs"])
    from panoptes.identity import owners
    theirs = owners(report)
    for f, real in zip(report.to_dict()["findings"], report.sorted_findings()):
        w.writerow([f["target"], f["category"], f["title"], (f["value"] + (" - " + f["data"]["summary"]
                    if f["category"] == "breach" and f["data"].get("summary") else "")), f["url"] or "", f["confidence"],
                    "; ".join(f["sources"]), round(theirs[real.key()], 3) if real.key() in theirs else ""])
    return buf.getvalue()


# ----------------------------------------------------------------------------- graph

GRAPH_CATEGORIES = {"account": 30, "alt-account": 10, "email": 15, "breach": 15, "related-domain": 10, "lookalike": 10,
                    "person": 10, "location": 6, "wallet": 4, "relationship": 15, "associate": 8, "darkweb": 8,
                    "face-match": 6, "image-match": 6}


def graph_data(report: Report) -> dict:
    """Entities + their most important findings as a node/edge graph."""
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    for ent, depth, via in report.entities.values():
        nid = str(ent)
        label = Path(ent.value.split("?")[0]).name if ent.kind == "file" else ent.value
        nodes[nid] = {"id": nid, "label": label, "group": ent.kind, "entity": True, "depth": depth}
        if via:
            src = via.split(" → ")[0]
            edges.append({"from": src, "to": nid, "label": via.split(" → ", 1)[-1]})
    counts: dict[tuple, int] = {}
    for f in sorted(report.findings.values(), key=lambda f: -f.confidence):
        if f.category not in GRAPH_CATEGORIES:
            continue
        k = (str(f.target), f.category)
        if counts.get(k, 0) >= GRAPH_CATEGORIES[f.category]:
            continue
        counts[k] = counts.get(k, 0) + 1
        piv = next((p for p in f.pivots if str(p) in nodes), None)
        if piv:
            continue  # already an entity node; the pivot edge covers it
        label = f.title if f.category == "account" else f.value
        nid = f"{f.category}:{label}:{f.target}"
        nodes[nid] = {"id": nid, "label": label[:40], "group": f.category, "entity": False, "url": f.url}
        edges.append({"from": str(f.target), "to": nid, "label": ""})
    edges = [e for e in edges if e["from"] in nodes and e["to"] in nodes]
    return {"nodes": list(nodes.values()), "edges": edges}


GRAPH_JS = r"""
(function(){const d=JSON.parse(document.getElementById('gdata').textContent);const c=document.getElementById('graph');
if(!d.nodes.length){c.style.display='none';return}const x=c.getContext('2d');const dpr=window.devicePixelRatio||1;
function size(){c.width=c.clientWidth*dpr;c.height=c.clientHeight*dpr}size();
const col={username:'#3fb950',email:'#d2a8ff',domain:'#79c0ff',ip:'#e3b341',phone:'#58a6ff',name:'#ffa657',crypto:'#f778ba',
file:'#a5d6ff',account:'#2ea04366',breach:'#f85149',location:'#e3b341','related-domain':'#79c0ff99',lookalike:'#f0883e',person:'#ffa657',wallet:'#f778ba'};
const N=d.nodes.map((n,i)=>({...n,x:Math.cos(i)*200+Math.random()*50,y:Math.sin(i)*200+Math.random()*50,vx:0,vy:0}));
const idx=Object.fromEntries(N.map((n,i)=>[n.id,i]));const E=d.edges.map(e=>[idx[e.from],idx[e.to],e.label]).filter(e=>e[0]!=null&&e[1]!=null);
let scale=1,ox=0,oy=0,drag=null,pan=null,own=false;
/* the whole graph in view, until you move or zoom it yourself */
function fit(){if(own)return;let l=1e9,t=1e9,r=-1e9,b=-1e9;for(const n of N){l=Math.min(l,n.x);r=Math.max(r,n.x);t=Math.min(t,n.y);b=Math.max(b,n.y)}
scale=Math.min(1.2,(c.clientWidth-150)/(r-l+1),(c.clientHeight-40)/(b-t+1));ox=-(l+r)/2*scale-45;oy=-(t+b)/2*scale}
let it=0,T=Math.max(120,Math.min(400,160000/N.length|0)),pull=.002;
function step(){for(let i=0;i<N.length;i++){const a=N[i];for(let j=i+1;j<N.length;j++){const b=N[j];const dx=a.x-b.x,dy=a.y-b.y,
dd=dx*dx+dy*dy+.01,f=2200/(dd*Math.sqrt(dd)*(1+dd/67600));a.vx+=dx*f;a.vy+=dy*f;b.vx-=dx*f;b.vy-=dy*f}}
for(const [a,b] of E){let dx=N[b].x-N[a].x,dy=N[b].y-N[a].y,dist=Math.sqrt(dx*dx+dy*dy)+.01,L=N[b].entity&&N[a].entity?160:70,f=(dist-L)*.02;
N[a].vx+=dx/dist*f;N[a].vy+=dy/dist*f;N[b].vx-=dx/dist*f;N[b].vy-=dy/dist*f}
for(const n of N){n.vx-=n.x*pull;n.vy-=n.y*pull;if(n!==drag){n.x+=Math.max(-20,Math.min(20,n.vx));n.y+=Math.max(-20,Math.min(20,n.vy))}n.vx*=.6;n.vy*=.6}it++}
/* a few steps per frame, so the page stays usable while a big graph settles */
function settle(){const t=performance.now();do step();while(it<T&&performance.now()-t<14);fit();draw();if(it<T)requestAnimationFrame(settle)}
const dark=matchMedia('(prefers-color-scheme: dark)').matches;
function draw(){x.setTransform(dpr,0,0,dpr,0,0);x.clearRect(0,0,c.width,c.height);x.translate(c.clientWidth/2+ox,c.clientHeight/2+oy);x.scale(scale,scale);
x.strokeStyle=dark?'#30363d':'#d0d7de';x.lineWidth=1/scale;x.beginPath();for(const [a,b] of E){x.moveTo(N[a].x,N[a].y);x.lineTo(N[b].x,N[b].y)}x.stroke();
for(const n of N){const r=n.entity?11:5;x.beginPath();x.arc(n.x,n.y,r,0,7);x.fillStyle=col[n.group]||'#8b949e';x.fill();
if(n.entity){x.lineWidth=2/scale;x.strokeStyle='#d4a017';x.stroke()}
if(n.entity||scale>1.3){x.fillStyle=dark?'#e6edf3':'#1f2328';x.font=(n.entity?'600 '+12/Math.min(1,scale):10)+'px system-ui';x.fillText(n.label,n.x+r+3,n.y+4)}}}
settle();function pt(e){const r=c.getBoundingClientRect();return[(e.clientX-r.left-c.clientWidth/2-ox)/scale,(e.clientY-r.top-c.clientHeight/2-oy)/scale]}
c.onmousedown=e=>{own=true;const[px,py]=pt(e);drag=N.find(n=>(n.x-px)**2+(n.y-py)**2<150);if(!drag)pan=[e.clientX-ox,e.clientY-oy]};
c.onmousemove=e=>{if(drag){[drag.x,drag.y]=pt(e);draw()}else if(pan){ox=e.clientX-pan[0];oy=e.clientY-pan[1];draw()}};
onmouseup=()=>{drag=null;pan=null};c.onwheel=e=>{e.preventDefault();own=true;scale*=e.deltaY<0?1.1:.9;draw()};
c.ondblclick=e=>{const[px,py]=pt(e);const n=N.find(n=>(n.x-px)**2+(n.y-py)**2<150);if(n&&n.url)open(n.url)};
addEventListener('resize',()=>{size();fit();draw()});})();
"""


def to_html(report: Report) -> str:
    e = html.escape
    started = dt.datetime.fromtimestamp(report.started).strftime("%Y-%m-%d %H:%M:%S")
    duration = f"{(report.finished or report.started) - report.started:.1f}s"
    by_entity = report.by_entity()

    # Summary & insights panel
    summary = [f for f in report.findings.values() if f.category == "summary"]
    insights = sorted((f for f in report.findings.values() if f.category == "insight"),
                      key=lambda f: SEV_ORDER.get(f.data.get("severity", "info"), 9))
    summary_rows = "".join(f"<tr><td>{e(f.title)}</td><td>{e(f.value)}</td><td class=src>{e(', '.join(sorted(f.sources)))}</td></tr>"
                           for f in sorted(summary, key=lambda f: (f.title, -f.confidence)))
    insight_rows = "".join(f'<li class="sev-{e(f.data.get("severity", "info"))}"><b>{e(f.title)}</b> - {e(f.value)} '
                           f'<small>{e(str(f.target))}</small></li>' for f in insights)

    from panoptes.identity import owners
    theirs = owners(report)
    sections = []
    for target, cats in by_entity.items():
        rows = []
        for cat in sorted(cats, key=category_rank):
            if cat in ("summary", "insight"):
                continue
            for f in cats[cat]:
                val = e(display(f))
                if f.url:
                    val = f'<a href="{e(f.url)}" target="_blank" rel="noopener noreferrer">{val}</a>'
                pct = int(f.confidence * 100)
                own = f"<br><small>theirs: {theirs[f.key()]:.0%}</small>" if f.key() in theirs else ""
                rows.append(
                    f'<tr data-cat="{e(cat)}"><td><span class="cat">{e(cat)}</span></td><td>{e(f.title)}</td><td class="val">{val}</td>'
                    f'<td class="src">{e(", ".join(sorted(f.sources)))}</td>'
                    + ('<td>to check</td></tr>' if f.is_check else
                       f'<td title="{f.independent} independent"><div class="bar"><span style="width:{pct}%"></span></div>{pct}%{own}</td></tr>'))
        total = sum(len(v) for k, v in cats.items() if k not in ("summary", "insight"))
        if rows:
            sections.append(f'<section><h2>{e(target)} <small>{total} findings</small></h2>'
                            f'<table><thead><tr><th>Category</th><th>Title</th><th>Value</th><th>Sources</th>'
                            f'<th>Confidence</th></tr></thead><tbody>{"".join(rows)}</tbody></table></section>')
    entities = "".join(f"<li><code>{e(str(ent))}</code> <small>depth {d}{' via ' + e(via) if via else ''}</small></li>"
                       for ent, d, via in report.entities.values())
    errors = "".join(f"<li>{e(x)}</li>" for x in report.errors)
    gjson = json.dumps(graph_data(report)).replace("</", "<\\/")
    breaches = breach_html(report)
    case = report.meta.get("case")
    notes = report.meta.get("notes")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Panoptes report - {e(case or ', '.join(map(str, report.targets)))}</title>
<style>
:root{{color-scheme:light dark;--bg:#0d1117;--fg:#e6edf3;--mut:#8b949e;--line:#30363d;--acc:#d4a017;--card:#161b22}}
@media (prefers-color-scheme:light){{:root{{--bg:#f6f8fa;--fg:#1f2328;--mut:#59636e;--line:#d0d7de;--acc:#9a6700;--card:#fff}}}}
body{{margin:0;font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;background:var(--bg);color:var(--fg)}}
header{{padding:24px 32px;border-bottom:1px solid var(--line)}} h1{{margin:0;font-size:22px;letter-spacing:.08em}}
h1 span{{color:var(--acc)}} main{{padding:24px 32px;max-width:1500px}} .meta{{color:var(--mut)}}
section{{background:var(--card);border:1px solid var(--line);border-radius:8px;margin:0 0 24px;overflow:auto}}
h2{{font-size:16px;margin:0;padding:14px 16px;border-bottom:1px solid var(--line)}} h2 small{{color:var(--mut);font-weight:400}}
table{{width:100%;border-collapse:collapse}} th,td{{text-align:left;padding:6px 16px;border-bottom:1px solid var(--line);vertical-align:top}}
th{{color:var(--mut);font-weight:500;font-size:12px;text-transform:uppercase}} td.val{{word-break:break-all;max-width:640px}}
td.src,.src{{color:var(--mut);font-size:12px}} a{{color:var(--acc)}} .cat{{font-size:12px;color:var(--mut)}}
.bar{{display:inline-block;width:50px;height:6px;background:var(--line);border-radius:3px;margin-right:6px;vertical-align:middle}}
.bar span{{display:block;height:100%;background:var(--acc);border-radius:3px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:24px}} @media(max-width:1000px){{.grid{{grid-template-columns:1fr}}}}
ul.ins{{list-style:none;margin:0;padding:8px 16px}} ul.ins li{{padding:6px 0 6px 12px;border-left:3px solid var(--line);margin:4px 0}}
ul.ins small{{color:var(--mut)}} .sev-high{{border-color:#f85149!important}} .sev-medium{{border-color:#d29922!important}}
.sev-low{{border-color:#58a6ff!important}} #graph{{width:100%;height:520px;display:block;cursor:grab}}
.notes{{padding:12px 16px;white-space:pre-wrap}}
.profile details{{border-top:1px solid var(--line)}} .profile summary{{cursor:pointer;padding:10px 16px;font-weight:600}}
.profile summary small{{color:var(--mut);font-weight:400}} .headline{{padding:14px 16px}}
.pname{{font-size:24px;font-weight:700;color:var(--acc)}} .legend{{padding:8px 16px}}
</style></head><body><header><h1><span>◉</span> PANOPTES{' · ' + e(case) if case else ''}</h1>
<div class="meta">Targets: {e(', '.join(map(str, report.targets)))} · {started} · {duration} · {len(report.findings)} findings · {len(report.entities)} entities · v{__version__}</div></header>
<main>
{f'<section><h2>Case notes</h2><div class="notes">{e(notes)}</div></section>' if notes else ''}
{profile_html(report)}
<div class="grid">
<section><h2>Identity summary</h2><table><tbody>{summary_rows or '<tr><td>No summary</td></tr>'}</tbody></table></section>
<section><h2>Insights <small>{len(insights)}</small></h2><ul class="ins">{insight_rows or '<li>No notable insights</li>'}</ul></section>
</div>
{f'<section><h2>Breaches &amp; exposure <small>what leaked, where and when</small></h2><div style="padding:6px 16px">{breaches}</div></section>' if breaches else ''}
<section><h2>Relationship graph <small>drag nodes · scroll to zoom · double-click to open</small></h2><canvas id="graph"></canvas></section>
{''.join(sections) or '<p>No findings.</p>'}
<section><h2>Entities searched</h2><ul>{entities}</ul></section>
{f'<section><h2>Errors</h2><ul>{errors}</ul></section>' if errors else ''}</main>
<script type="application/json" id="gdata">{gjson}</script><script>{GRAPH_JS}</script></body></html>"""


# ----------------------------------------------------------------------------- STIX 2.1

def _sid(kind: str, value: str) -> str:
    return f"{kind}--{uuid.uuid5(uuid.NAMESPACE_URL, f'panoptes:{kind}:{value.lower()}')}"


def _sco(ent: Entity) -> dict | None:
    v = ent.value
    if ent.kind == "email":
        return {"type": "email-addr", "id": _sid("email-addr", v), "value": v}
    if ent.kind == "domain":
        return {"type": "domain-name", "id": _sid("domain-name", v), "value": v}
    if ent.kind == "ip":
        t = "ipv6-addr" if ":" in v else "ipv4-addr"
        return {"type": t, "id": _sid(t, v), "value": v}
    if ent.kind == "username":
        return {"type": "user-account", "id": _sid("user-account", v), "account_login": v}
    if ent.kind == "phone":
        return {"type": "phone-number", "id": _sid("phone-number", v), "value": v}            # OpenCTI custom SCO
    if ent.kind == "crypto":
        return {"type": "cryptocurrency-wallet", "id": _sid("cryptocurrency-wallet", v), "value": v}  # OpenCTI
    if ent.kind == "name":
        return {"type": "identity", "id": _sid("identity", v), "name": v, "identity_class": "individual"}
    return None


def to_stix(report: Report) -> str:
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")
    objs: dict[str, dict] = {}

    def add(o):
        if o is None:
            return None
        o.setdefault("spec_version", "2.1")
        if o["type"] == "identity":
            o.setdefault("created", now)
            o.setdefault("modified", now)
        objs[o["id"]] = o
        return o["id"]

    def rel(a, b, desc=""):
        if a and b and a != b:
            rid = _sid("relationship", f"{a}|{b}")
            objs[rid] = {"type": "relationship", "spec_version": "2.1", "id": rid, "created": now, "modified": now,
                         "relationship_type": "related-to", "source_ref": a, "target_ref": b, "description": desc}

    ent_ids = {}
    for ent, _, via in report.entities.values():
        ent_ids[str(ent)] = add(_sco(ent))
    for ent, _, via in report.entities.values():
        if via:
            rel(ent_ids.get(via.split(" → ")[0]), ent_ids.get(str(ent)), via)
    for f in report.findings.values():
        src = ent_ids.get(str(f.target))
        if f.category == "account" and f.url:
            uid = add({"type": "url", "id": _sid("url", f.url), "value": f.url})
            rel(src, uid, f"account on {f.title}")
        for p in f.pivots:
            pid = ent_ids.get(str(p)) or add(_sco(p))
            rel(src, pid, f"{f.category}: {f.title}")
        if f.category in ("insight", "summary"):
            nid = _sid("note", f"{f.target}|{f.title}|{f.value}")
            objs[nid] = {"type": "note", "spec_version": "2.1", "id": nid, "created": now, "modified": now,
                         "abstract": f.title, "content": f.value, "object_refs": [src] if src else list(ent_ids.values())[:1]}
    rid = _sid("report", f"{report.started}")
    objs[rid] = {"type": "report", "spec_version": "2.1", "id": rid, "created": now, "modified": now,
                 "name": report.meta.get("case") or f"Panoptes: {', '.join(t.value for t in report.targets)}",
                 "description": report.meta.get("notes") or "Generated by Panoptes OSINT", "published": now,
                 "report_types": ["threat-actor", "identity"] if any(t.kind != "domain" for t in report.targets) else ["infrastructure"],
                 "object_refs": [k for k in objs if not k.startswith("report--")] or [rid]}
    bundle = {"type": "bundle", "id": f"bundle--{uuid.uuid4()}", "objects": list(objs.values())}
    return json.dumps(bundle, indent=2, ensure_ascii=False)


EXPORTERS = {".json": to_json, ".csv": to_csv, ".html": to_html, ".htm": to_html, ".stix": to_stix, ".md": to_markdown,
             ".graphml": to_graphml}


def export(report: Report, path: str | Path) -> Path:
    path = Path(path)
    name = path.name.lower()
    fn = to_stix if name.endswith((".stix.json", ".stix")) else EXPORTERS.get(path.suffix.lower())
    if fn is None:
        raise ValueError(f"Unsupported report format '{path.suffix}'. Use .html, .md, .json, .csv, .graphml or .stix.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(fn(report), encoding="utf-8")
    return path
