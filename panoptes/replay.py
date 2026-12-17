"""Investigation replay: how a case unfolded. Each identifier in the order it was reached, what led to it, and the
strongest things found about it, with the time since the search began. It answers "why did Panoptes look there?"
and "when did it learn that?" from what the case already holds."""
from __future__ import annotations

from dataclasses import dataclass, field

SKIP = ("summary", "insight")


@dataclass
class Step:
    seconds: float
    entity: str
    depth: int
    via: str | None
    findings: list = field(default_factory=list)       # the strongest, as (seconds, Finding)
    total: int = 0


def replay(report, per_step: int = 3) -> list[Step]:
    findings = [f for f in report.findings.values() if f.category not in SKIP]
    if not findings:
        return []
    start = min(f.timestamp for f in findings)
    by_target: dict[str, list] = {}
    for f in findings:
        by_target.setdefault(f.target.key(), []).append(f)
    steps = []
    for e, depth, via in report.entities.values():
        mine = by_target.get(e.key(), [])
        first = min((f.timestamp for f in mine), default=None)
        best = sorted(mine, key=lambda f: (-f.confidence, f.timestamp))[:per_step]
        steps.append(Step(round((first - start) if first else 0.0, 1), str(e), depth, via,
                          [(round(f.timestamp - start, 1), f) for f in sorted(best, key=lambda f: f.timestamp)],
                          len(mine)))
    # in the order things were learned; identifiers that found nothing go where their depth puts them
    steps.sort(key=lambda s: (s.depth if not s.total else 0, s.seconds if s.total else 1e9, s.entity))
    return steps


def replay_text(report, per_step: int = 3) -> str:
    out = []
    for s in replay(report, per_step):
        how = "you gave it" if s.depth == 0 else f"from {s.via}" if s.via else f"depth {s.depth}"
        when = f"+{s.seconds:>6.1f}s" if s.total else "      - "
        out.append(f"{when}  {s.entity}  ({how}; {s.total} finding(s))")
        for t, f in s.findings:
            out.append(f"           +{t:.1f}s  {f.title}: {str(f.value)[:90]}  [{f.confidence:.0%}, {f.source}]")
    return "\n".join(out) or "Nothing to replay: this case has no findings."
