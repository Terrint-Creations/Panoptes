"""What changed between two searches of the same subject: new and gone findings, confidence shifts, changed values."""
from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import dataclass, field

from panoptes.breachintel import display
from panoptes.models import Entity, Finding, Report, entity_from_str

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
    weakened: list[tuple[float, Finding]] = field(default_factory=list)
    support: list[tuple[Finding, Finding]] = field(default_factory=list)
    not_checked: list[Finding] = field(default_factory=list)                  # gone only because nothing re-checked it
    entities: list[Entity] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not (self.added or self.gone or self.changed or self.confirmed or self.weakened
                    or self.support or self.entities)


def _rank(f: Finding):
    return (KEEP_FIRST.index(f.category) if f.category in KEEP_FIRST else 99, -f.confidence, f.title, f.value)


def _single(f: Finding) -> bool:
    t = f.title.lower()
    return any(t == s or t.endswith(" " + s) for s in SINGLE)


def _slot(f: Finding) -> tuple:
    return f.target.key(), f.category, f.title.lower()


def _origins(f: Finding) -> set[str]:
    # Different readers of a single site are still one origin.
    return {origin for origin, _ in f.lineage()}


def _checked(report: Report) -> set[tuple[str, tuple[str, str]]]:
    # Interrupted searches keep a completion journal. A partial result from a
    # source that timed out does not mean it finished checking the identifier.
    done = (report.meta.get("journal") or {}).get("done")
    if done is not None:
        return {(source, entity_from_str(target).key()) for source, target in done}
    return {(s, f.target.key()) for f in report.findings.values() for s in f.sources}


def compare(old: Report, new: Report) -> Diff:
    a = {k: f for k, f in old.findings.items() if f.category not in NOISE}
    b = {k: f for k, f in new.findings.items() if f.category not in NOISE}
    d = Diff(old, new)
    added = [f for k, f in b.items() if k not in a]
    gone = [f for k, f in a.items() if k not in b]
    slot: dict[tuple, list[Finding]] = {}
    for f in gone:
        if _single(f):
            slot.setdefault(_slot(f), []).append(f)
    arrivals = Counter(map(_slot, added))
    moved = set()
    for f in added:
        before = slot.get(_slot(f), [])
        if len(before) == 1 and arrivals[_slot(f)] == 1:
            d.changed.append((before[0], f))
            moved |= {id(before[0]), id(f)}
    d.added = sorted((f for f in added if id(f) not in moved), key=_rank)
    # A finding is only gone if its target and source were looked at again; otherwise nothing is known about it.
    targets = {e.key() for e, _d, _v in new.entities.values()}
    ran = _checked(new)
    for f in sorted((f for f in gone if id(f) not in moved), key=_rank):
        checked = f.target.key() in targets and all((s, f.target.key()) in ran for s in f.sources)
        (d.gone if checked else d.not_checked).append(f)
    for k, current in b.items():
        previous = a.get(k)
        if previous is None:
            continue
        delta = round(current.confidence - previous.confidence, 12)
        if abs(delta) >= 0.2:
            (d.confirmed if delta > 0 else d.weakened).append((previous.confidence, current))
        if _origins(previous) != _origins(current):
            d.support.append((previous, current))
    for changes in (d.confirmed, d.weakened, d.support):
        changes.sort(key=lambda x: _rank(x[1]))
    d.entities = [e for k, (e, _dep, _v) in new.entities.items() if k not in old.entities]
    return d


def _when(r: Report) -> str:
    return dt.datetime.fromtimestamp(r.started).strftime("%Y-%m-%d %H:%M") if r.started else "?"


def _support_line(old: Finding, new: Finding) -> str:
    before, after = _origins(old), _origins(new)
    details = []
    for label, origins in (("New", after - before), ("Not seen again", before - after)):
        if origins:
            details.append(f"{label} " + ", ".join(sorted(origins)))
    return (f"- **{new.title}** {new.value} ({new.target}), independent sources "
            f"{old.independent} → {new.independent}. " + ". ".join(details))


def to_markdown(d: Diff, limit: int | None = None) -> str:
    out = [f"# What changed: {', '.join(t.value for t in d.new.targets)}", "", f"{_when(d.old)} → {_when(d.new)}", ""]
    if d.empty:
        out.append("Nothing new was found.")

    def section(title, lines):
        if lines:
            out.extend([f"## {title} ({len(lines)})", "", *lines[:limit]])
            if limit is not None and len(lines) > limit:
                out.append(f"- … {len(lines) - limit} more")
            out.append("")
    section("New", [f"- **{f.category}** {f.title}: {display(f)} ({int(f.confidence * 100)}%, {f.target})" for f in d.added])
    section("Changed", [f"- **{n.title}** ({n.target}): {o.value} → {n.value}" for o, n in d.changed])
    for label, changes in (("More certain", d.confirmed), ("Less certain", d.weakened)):
        section(label, [f"- **{f.title}** {f.value} ({f.target}, {c:.0%} → {f.confidence:.0%})" for c, f in changes])
    section("Evidence changes", [_support_line(o, n) for o, n in d.support])
    section("No longer found", [f"- **{f.category}** {f.title}: {f.value} ({f.target})" for f in d.gone])
    section("New identifiers searched", [f"- {e}" for e in d.entities])
    if d.not_checked:
        section("Not checked again in full", [f"- **{f.title}** {f.value} ({f.target}, {', '.join(sorted(f.sources))})"
                                      for f in d.not_checked])
    return "\n".join(out)
