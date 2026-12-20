"""How a search spends its time.

Without a limit nothing is ever held back. With one, the planner decides what goes first, what gets cut short and when to
stop asking, so that the search ends on time with a finished summary instead of being chopped off."""
from __future__ import annotations

import time

MIN_MINUTES, MAX_MINUTES = 2, 35          # above the maximum: no limit
# what the app offers: (label, minutes); 0 = no limit
PRESETS = [("Quick · 2 min", 2), ("Short · 5 min", 5), ("Standard · 10 min", 10), ("Extended · 15 min", 15), ("Long · 20 min", 20),
           ("Thorough · 35 min", 35), ("Unlimited", 0)]


def limit_seconds(minutes: float | None) -> float:
    """What a chosen number of minutes means: at least 5, and above 35 (or none) no limit at all (0)."""
    if not minutes or minutes > MAX_MINUTES:
        return 0.0
    return max(float(minutes), MIN_MINUTES) * 60


# ----------------------------------------------------------------------------- what each source costs

COSTS_FILE = "source-costs-2.json"        # the first one counted every guess like the person asked about, and talked itself out of good sources


class Costs:
    """How long each source usually takes on each kind of target, and how often it finds something. Starts from the
    figures that ship with Panoptes and learns from every search on this computer. The person searched for ('news|name|subject')
    and the leads met on the way ('news|name') are counted apart: a source that finds nothing about ten guesses may still find a
    page full about the subject."""

    def __init__(self):
        import json
        from pathlib import Path
        self.table: dict[str, dict] = {}
        try:
            self.table = json.loads((Path(__file__).parent / "assets" / "source_costs.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        try:
            self.table.update(json.loads(self._own().read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass

    @staticmethod
    def _own():
        from panoptes.config import CACHE_DIR
        return CACHE_DIR / COSTS_FILE

    def get(self, source: str, kind: str, subject: bool = False) -> dict | None:
        return subject and self.table.get(f"{source}|{kind}|subject") or self.table.get(f"{source}|{kind}")

    def learn(self, runs: list[tuple[str, str, float, int, str, bool]]) -> None:
        """(source, kind, seconds, findings, entity, is it the subject) of a finished search, folded into what is known. A search
        counts once, however many guesses it followed, and a source that was asked twice about the same thing counts as one run."""
        import json
        if not runs:
            return
        asked: dict[tuple, dict[str, tuple[float, int]]] = {}
        for source, kind, secs, found, entity, subject in runs:
            group = asked.setdefault((source, kind, subject), {})
            s, n = group.get(entity, (0.0, 0))
            group[entity] = max(s, secs), max(n, found)
        for (source, kind, subject), group in asked.items():
            key, size = f"{source}|{kind}" + ("|subject" if subject else ""), len(group)
            secs, found = (sum(x[i] for x in group.values()) / size for i in (0, 1))
            hit = sum(x[1] > 0 for x in group.values()) / size
            old = self.table.get(key)
            if old is None:
                self.table[key] = {"seconds": round(secs, 1), "findings": round(found, 2), "hit": round(hit, 2), "runs": 1}
                continue
            w = 0.1 if old.get("runs", 0) >= 10 else 1 / (old.get("runs", 0) + 1)
            self.table[key] = {"seconds": round(old["seconds"] * (1 - w) + secs * w, 1),
                               "findings": round(old["findings"] * (1 - w) + found * w, 2),
                               "hit": round(old["hit"] * (1 - w) + hit * w, 2), "runs": old.get("runs", 0) + 1}
        try:
            f = self._own()
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(self.table, sort_keys=True), encoding="utf-8")
        except OSError:
            pass

    def value(self, source: str, kind: str, subject: bool = False) -> float:
        """Findings a source brings per second of the search's time, as far as is known (unknown: middling)."""
        c = self.get(source, kind, subject)
        if not c:
            return 0.1
        return c["findings"] * max(c["hit"], 0.05) / max(c["seconds"], 2.0)

    def choose(self, sources: list, kind: str, clock: "Clock", subject: bool = False) -> tuple[list, list[tuple[object, str]]]:
        """With a time limit: the sources that fit, the most finding per second first, and why the others don't run.
        A short search drops sources that take long and seldom find anything about a lead; what was searched for is asked
        everywhere unless the search is a very short one. Nothing is dropped without a limit."""
        keep, drop = [], []
        left, short = clock.left, clock.limit <= 6 * 60
        for s in sources:
            c = self.get(s.name, kind, subject)
            if not c or c.get("runs", 0) < 3:
                keep.append(s)                     # never measured: it gets its chance
            elif c["seconds"] > left * 0.9:
                drop.append((s, f"usually takes {c['seconds']:.0f} s; {left:.0f} s are left"))
            elif short and c["seconds"] > 15 and c["hit"] < (0.15 if clock.limit <= 3 * 60 else 0.05) - 0.1 * subject:
                drop.append((s, f"seldom finds anything ({c['hit']:.0%} of searches) and takes {c['seconds']:.0f} s"))
            else:
                keep.append(s)
        keep.sort(key=lambda s: -self.value(s.name, kind, subject))
        return keep, drop


class Clock:
    """The time a search was given. `left` excludes what the summary at the end needs."""

    def __init__(self, limit: float):
        self.limit = limit
        self.start = time.monotonic()
        self.reserve = min(60.0, max(limit * 0.06, min(15.0, limit * 0.2)))

    @property
    def used(self) -> float:
        return time.monotonic() - self.start

    @property
    def hard_left(self) -> float:
        return max(0.0, self.limit - self.used)

    @property
    def left(self) -> float:
        return max(0.0, self.limit - self.reserve - self.used)

    @property
    def share_left(self) -> float:
        return self.left / max(self.limit - self.reserve, 0.001)

    def up(self) -> bool:
        return self.left <= 0

    def gate(self) -> float:
        """How long a stage waits for its slow sources before the next one starts beside them."""
        return min(90.0, self.left * 0.2)

    def turn(self) -> float:
        """How long one handle's account check may run while another one is waiting for its turn."""
        return min(240.0, self.left * 0.35)

    def wait(self, usual: float, share: float = 0.15) -> float:
        """A wait (a captcha, a queue), scaled to what is left."""
        return min(usual, self.left * share)

    def admit(self, guess: bool) -> bool:
        """Is there time for another lead? One that may be somebody else's needs more of it: it is worth less."""
        return self.share_left > (0.25 if guess else 0.08)
