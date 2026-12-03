"""What changed between two searches of the same subject: new and gone findings, confidence shifts, changed values."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from panoptes.breachintel import display
from panoptes.models import Entity, Finding, Report

# Re-worded on every run (counts, scores, search links): never news by themselves.
NOISE = {"lead", "insight", "summary", "url", "weather", "sun", "web", "image-match"}
# One answer per target: a different value is a change, not one finding gone and another new.
SINGLE = {"bio", "location", "name", "display name", "website", "headline", "registrar", "balance", "mail security",
          "web security posture", "open ports", "software", "title", "server", "followers"}
KEEP_FIRST = ("breach", "threat", "exposure", "account", "alt-account", "email", "phone", "location", "address",
              "company", "record", "profile", "darkweb")


@dataclass
class Diff:
    old: Report
    new: Report
    added: list[Finding] = field(default_factory=list)
    gone: list[Finding] = field(default_factory=list)
    changed: list[tuple[Finding, Finding]] = field(default_factory=list)      # same fact, new value
    confirmed: list[tuple[float, Finding]] = field(default_factory=list)      # became notably more certain
    not_checked: list[Finding] = field(default_factory=list)                  # gone only because nothing re-checked it
    entities: list[Entity] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.added or self.gone or self.changed or self.confirmed or self.entities)


def _rank(f: Finding):
    return (KEEP_FIRST.index(f.category) if f.category in KEEP_FIRST else 99, -f.confidence, f.title, f.value)


def _single(f: Finding) -> bool:
    t = f.title.lower()
    return any(t == s or t.endswith(" " + s) for s in SINGLE)


def compare(old: Report, new: Report) -> Diff:
    a = {k: f for k, f in old.findings.items() if f.category not in NOISE}
    b = {k: f for k, f in new.findings.items() if f.category not in NOISE}
    d = Diff(old, new)
    added = [f for k, f in b.items() if k not in a]
    gone = [f for k, f in a.items() if k not in b]
    slot: dict[tuple, list[Finding]] = {}
    for f in gone:
        if _single(f):
            slot.setdefault((f.target.key(), f.category, f.title.lower()), []).append(f)
    moved = set()
    for f in added:
        before = slot.get((f.target.key(), f.category, f.title.lower()), [])
        if _single(f) and len(before) == 1 and id(before[0]) not in moved:
            d.changed.append((before[0], f))
            moved |= {id(before[0]), id(f)}
    d.added = sorted((f for f in added if id(f) not in moved), key=_rank)
    # A finding is only gone if its target and source were looked at again; otherwise nothing is known about it.
    targets = {e.key() for e, _d, _v in new.entities.values()}
    ran = {(s, f.target.key()) for f in new.findings.values() for s in f.sources}
    for f in sorted((f for f in gone if id(f) not in moved), key=_rank):
        checked = f.target.key() in targets and any((s, f.target.key()) in ran for s in f.sources)
        (d.gone if checked else d.not_checked).append(f)
    for k in a.keys() & b.keys():
        if b[k].confidence - a[k].confidence >= 0.2:
            d.confirmed.append((a[k].confidence, b[k]))
    d.confirmed.sort(key=lambda x: _rank(x[1]))
    d.entities = [e for k, (e, _dep, _v) in new.entities.items() if k not in old.entities]
    return d


def _when(r: Report) -> str:
    return dt.datetime.fromtimestamp(r.started).strftime("%Y-%m-%d %H:%M") if r.started else "?"


def to_markdown(d: Diff, limit: int = 200) -> str:
    out = [f"# What changed: {', '.join(t.value for t in d.new.targets)}", "", f"{_when(d.old)} → {_when(d.new)}", ""]
    if d.empty:
        out.append("Nothing new was found.")

    def section(title, lines):
        if lines:
            out.extend([f"## {title} ({len(lines)})", "", *lines[:limit]])
            if len(lines) > limit:
                out.append(f"- … {len(lines) - limit} more")
            out.append("")
    section("New", [f"- **{f.category}** {f.title}: {display(f)} ({int(f.confidence * 100)}%, {f.target})" for f in d.added])
    section("Changed", [f"- **{n.title}** ({n.target}): {o.value} → {n.value}" for o, n in d.changed])
    section("More certain", [f"- **{f.title}**: {f.value} ({int(c * 100)}% → {int(f.confidence * 100)}%)"
                             for c, f in d.confirmed])
    section("No longer found", [f"- **{f.category}** {f.title}: {f.value} ({f.target})" for f in d.gone])
    section("New identifiers searched", [f"- {e}" for e in d.entities])
    if d.not_checked:
        out.append(f"{len(d.not_checked)} earlier finding(s) weren't checked again (their source didn't answer this time, "
                   "or their identifier wasn't followed), so nothing is known about whether they still hold.")
    return "\n".join(out)
