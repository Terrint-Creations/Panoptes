"""How a search spends its time.

Without a limit nothing is ever held back. With one, the planner decides what goes first, what gets cut short and when to
stop asking, so that the search ends on time with a finished summary instead of being chopped off."""
from __future__ import annotations

import time

MIN_MINUTES, MAX_MINUTES = 5, 35          # above the maximum: no limit


def limit_seconds(minutes: float | None) -> float:
    """What a chosen number of minutes means: at least 5, and above 35 (or none) no limit at all (0)."""
    if not minutes or minutes > MAX_MINUTES:
        return 0.0
    return max(float(minutes), MIN_MINUTES) * 60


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
