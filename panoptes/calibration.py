"""How right Panoptes is on your real searches, measured from your own verdicts. Everything stays on this computer."""
from __future__ import annotations

from dataclasses import dataclass, field

from panoptes.benchmark import bands, brier, calibration_error
from panoptes.models import Finding, Report

ENOUGH = 50          # verdicts below which the numbers are only a hint


def set_verdict(f: Finding, verdict: str | None, stated: float | None = None) -> None:
    """Mark a finding right or wrong about the subject. Its confidence at that moment is kept and never changed by the
    verdict: otherwise the measurement would be grading itself."""
    if verdict not in ("right", "wrong", None):
        raise ValueError("a verdict is right, wrong or None")
    if verdict is None:
        f.data.pop("verdict", None)
        f.data.pop("verdict_confidence", None)
        return
    f.data.setdefault("verdict_confidence", round(f.confidence if stated is None else stated, 3))
    f.data["verdict"] = verdict


def mark(report: Report, findings: list[Finding], verdict: str | None) -> int:
    """Records the confidence Panoptes stated: that the fact exists times that the page is the subject's.
    Set a verdict on findings of a report (facts read out of a finding's data become findings of their own)."""
    done = 0
    from panoptes.identity import resolve
    who = resolve(report)
    for f in findings:
        if f.kind in ("check", "conclusion"):
            continue
        kept = report.findings.get(f.key())
        if kept is None:
            kept, _ = report.add(f)
        stated = kept.confidence * (o if (o := who.of(kept)) is not None else 1)
        for x in {id(kept): kept, id(f): f}.values():
            set_verdict(x, verdict, stated)
        done += 1
    return done


@dataclass
class Calibration:
    pairs: list[tuple[float, bool]] = field(default_factory=list)
    sources: dict[str, list[tuple[float, bool]]] = field(default_factory=dict)
    cases: int = 0

    def to_dict(self) -> dict:
        return {"verdicts": len(self.pairs), "cases": self.cases, "enough": len(self.pairs) >= ENOUGH,
                "brier": round(brier(self.pairs), 4), "calibration_error": round(calibration_error(self.pairs), 4),
                "bands": bands(self.pairs),
                "sources": {s: {"verdicts": len(v), "said": round(sum(c for c, _ in v) / len(v), 3),
                                "right": round(sum(ok for _, ok in v) / len(v), 3)}
                            for s, v in sorted(self.sources.items(), key=lambda kv: -len(kv[1]))}}


def measure(reports) -> Calibration:
    """The same finding judged in several searches of one subject counts once (the newest, given newest first)."""
    out, seen = Calibration(), set()
    for report in reports:
        any_here = False
        for f in report.findings.values():
            v = f.data.get("verdict")
            if v not in ("right", "wrong") or f.kind in ("check", "conclusion") or f.key() in seen:
                continue
            seen.add(f.key())
            any_here = True
            pair = (float(f.data.get("verdict_confidence", f.confidence)), v == "right")
            out.pairs.append(pair)
            for s in f.sources - {"cross-check"}:
                out.sources.setdefault(s, []).append(pair)
        out.cases += any_here
    return out


def from_cases() -> Calibration:
    from panoptes.storage import list_cases, load_case
    return measure(r for c in list_cases(100_000) if (r := load_case(c["id"])))
