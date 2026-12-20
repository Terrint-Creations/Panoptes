"""The search engine: runs every relevant source concurrently, merges duplicate findings,
and follows pivots (an email found on a domain becomes the next search) up to a depth."""
from __future__ import annotations

import asyncio
import logging
import re
import logging.handlers
import time
from dataclasses import dataclass

import httpx

from panoptes.config import DATA_DIR, Config
from panoptes.knowledge import Knowledge, crosscheck
from panoptes.names import untitled
from panoptes.models import Entity, Finding, Report
from panoptes.planner import Clock
from panoptes.sources import SOURCES, Context, SearchOptions, Source
from panoptes.sources.base import USER_AGENT, current_run

STAGES = ("primary", "enrich", "late")
# Leads produced by guessing rather than by a profile stating something - they start with low trust.
GUESS_SOURCES = ("Alias", "alt on", "Username candidate", "Likely email", "Domain named after", "Same/similar image",
                 "Frequently mentions", "Tagged / mentioned", "Network:", "@handle in image", "name match",
                 "Co-hosted domain", "Close associate", "Leaked ", "using this handle")
SAME_NAME = ("Name in Latin letters", "Name in Cyrillic", "Name as written at home")          # the searched name in another alphabet
LOG_FILE = DATA_DIR / "logs" / "panoptes.log"
EARLY_PIVOT = 0.85        # leads this strong are followed while their entity is still being searched


class _SearchLog(logging.handlers.RotatingFileHandler):
    """A second open window can temporarily prevent Windows from renaming the log."""
    retry_at = 0.0

    def shouldRollover(self, record):
        return time.monotonic() >= self.retry_at and super().shouldRollover(record)

    def doRollover(self):
        try:
            super().doRollover()
        except PermissionError:
            # FileHandler.emit reopens the current log for appending after a failed rename.
            self.retry_at = time.monotonic() + 30


def file_logger() -> logging.Logger:
    log = logging.getLogger("panoptes")
    if not log.handlers:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        h = _SearchLog(LOG_FILE, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s"))
        log.addHandler(h)
        log.setLevel(logging.INFO)
    return log


@dataclass
class Snapshot:
    """A consistent copy of the live case for another thread: the merged profile and a frozen report view."""
    profile: object                 # panoptes.profile.Profile
    report: Report                  # shallow copy: its dicts never change after the snapshot is taken
    final: bool


class Events:
    """Callback sink. The CLI and GUI subclass this to render progress live."""

    wants_snapshots = False         # set True to receive live profile/graph snapshots while searching

    def on_entity(self, entity: Entity, depth: int, via: str | None) -> None: ...
    def on_finding(self, finding: Finding, is_new: bool) -> None: ...
    def on_progress(self, source: str, entity: Entity, done: int, total: int) -> None: ...
    def on_source_start(self, source: str, entity: Entity) -> None: ...
    def on_source_done(self, source: str, entity: Entity, count: int, error: str | None) -> None: ...
    def on_log(self, level: str, message: str) -> None: ...
    def on_snapshot(self, snapshot: Snapshot) -> None: ...

    def ask_captcha(self, engine: str, timeout: float, ws_url: str | None = None,
                    target: str | None = None) -> bool | None:
        """A search engine wants a captcha. True: the app shows that browser tab (`target` on the browser at
        `ws_url`) for the person to solve; False: skip it. None (the default, e.g. the terminal): no way to ask -
        the browser window is shown straight away. Called from a worker thread; may block up to `timeout` s."""
        return None


class _Logged(Events):
    """Forwards events and mirrors log lines / source outcomes into the rotating log file."""

    def __init__(self, inner: Events):
        self.inner = inner
        self.log = file_logger()
        self.wants_snapshots = getattr(inner, "wants_snapshots", False)

    def on_snapshot(self, snapshot):
        self.inner.on_snapshot(snapshot)

    def ask_captcha(self, engine, timeout, ws_url=None, target=None):
        return self.inner.ask_captcha(engine, timeout, ws_url, target)

    def on_entity(self, entity, depth, via):
        self.log.info("entity %s depth=%s via=%s", entity, depth, via)
        self.inner.on_entity(entity, depth, via)

    def on_finding(self, finding, is_new):
        self.inner.on_finding(finding, is_new)

    def on_progress(self, source, entity, done, total):
        self.inner.on_progress(source, entity, done, total)

    def on_source_start(self, source, entity):
        self.inner.on_source_start(source, entity)

    def on_source_done(self, source, entity, count, error):
        (self.log.warning if error else self.log.info)("source %s on %s: %s findings%s", source, entity, count,
                                                       f" ({error})" if error else "")
        self.inner.on_source_done(source, entity, count, error)

    def on_log(self, level, message):
        self.log.log({"error": logging.ERROR, "warning": logging.WARNING, "debug": logging.DEBUG}.get(level, logging.INFO),
                     message)
        self.inner.on_log(level, message)


def make_client(config: Config, options: SearchOptions) -> httpx.AsyncClient:
    from panoptes.http import client
    return client(
        options.concurrency, config.get("proxy") or None,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9",
                 "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7"},
        follow_redirects=True,
        timeout=httpx.Timeout(options.timeout, connect=min(options.timeout, 10)),
    )


AUTOSAVE = 20.0             # seconds between saves of a running search
# sources that do less, or nothing, for a handle that is only a guess
GUESS_LIGHT = {"accounts", "walled-accounts", "site-discovery", "alt-accounts", "darkweb-index", "darkweb-search", "web-search",
               "web-correlate", "social-discovery", "social-pages", "facebook-search", "linkedin-search", "instagram-search",
               "us-people", "email-discovery", "link-pages", "aliases", "profile-history", "profile-metadata"}
ROUNDS = 2                  # how many times a finished search may go back to sources whose facts have changed
UNVERIFIED_NOTE = "about an unverified lead - may be a different person"


def same_letters(name: str) -> str:
    """One key for the ways a name is put together: 'Son Heung-min', 'Heungmin Son' and 'Heung Min Son'."""
    from panoptes.knowledge import norm_text
    return "".join(sorted(re.sub(r"[^\w]", "", norm_text(name))))


class Engine:
    def __init__(self, config: Config | None = None, options: SearchOptions | None = None,
                 events: Events | None = None, sources: list[Source] | None = None):
        self.config = config or Config.load()
        self.options = options or SearchOptions()
        self.events = _Logged(events or Events())
        self.sources = sources or SOURCES
        self.report: Report | None = None  # live report, readable even if the run is interrupted
        self.knowledge = Knowledge(self.options.hint_min_confidence)
        self._used: dict[str, Source] = {}
        self._changes = 0               # bumps on every new/changed finding or entity (drives live snapshots)
        self._needs_key: dict[str, tuple[str, str]] = {}   # sources that would have run with a key
        self._ran: dict[str, int] = {}                     # source -> runs (one per entity)
        self._failed: dict[str, str] = {}                  # source -> last error
        self.autosave = False           # save the case while the search runs, so that it can be continued
        self.case_id: int | None = None
        self._done: set[tuple[str, str]] = set()           # (source, entity) finished without a problem
        self._blobs: dict[str, bytes] = {}                 # page captures not written yet
        self._ctx: Context | None = None
        self._clock: Clock | None = None
        from panoptes.planner import Costs
        self._costs = Costs()
        self._timings: list[tuple[str, str, float, int, str, bool]] = []
        self._began = time.time()
        self._early: set[tuple[str, str]] = set()          # started before everything they build on had finished
        self._read: dict[tuple[str, str], dict[str, frozenset]] = {}    # the facts each run asked for, as they were
        self._unfinished: set[tuple[str, str]] = set()     # (source, entity) launched and not yet done
        self._missed: list[str] = []                       # what the time limit left undone

    # ---- live snapshots
    def snapshot(self, final: bool = False) -> Snapshot | None:
        """Build the merged profile and a frozen copy of the report. Runs on the engine's own thread, between
        awaits, so the report can't change underneath it."""
        report = self.report
        if report is None:
            return None
        from panoptes.profile import build_profile
        frozen = Report(targets=list(report.targets), findings=dict(report.findings), entities=dict(report.entities),
                        errors=list(report.errors), started=report.started, finished=report.finished,
                        meta=dict(report.meta))
        return Snapshot(build_profile(frozen, final=final), frozen, final)

    def _emit_snapshot(self, final: bool = False) -> float:
        if not self.events.wants_snapshots:
            return 0.0
        t0 = time.perf_counter()
        try:
            snap = self.snapshot(final)
        except Exception as exc:          # a preview must never break the search
            self.events.on_log("debug", f"live profile failed: {exc.__class__.__name__}: {exc}")
            return time.perf_counter() - t0
        if snap is not None:
            self.events.on_snapshot(snap)
        return time.perf_counter() - t0

    async def _live(self) -> None:
        """Re-build the profile and graph every few seconds while there's something new."""
        interval, seen = self.options.live_interval, -1
        while True:
            await asyncio.sleep(interval)
            if self._changes == seen:
                continue
            seen = self._changes
            cost = self._emit_snapshot()
            # Never spend more than ~10% of the engine's time on previews, however big the case gets.
            interval = max(self.options.live_interval, cost * 10)

    def plan(self, entity: Entity, report: Report | None = None) -> tuple[list[Source], list[tuple[Source, str]]]:
        """Sources that will run for an entity, and those skipped (with reason)."""
        run, skipped = [], []
        for s in self.sources:
            if entity.kind not in s.kinds:
                continue
            if self.options.include and s.name not in self.options.include:
                continue
            if s.name in self.options.exclude:
                continue
            if s.option and not getattr(self.options, s.option, True):
                skipped.append((s, f"option '{s.option}' is off"))
                continue
            ok, why = s.available(self.config)
            if ok:
                run.append(s)
            else:
                skipped.append((s, why))
        if self._clock and run:
            run, dropped = self._costs.choose(run, entity.kind, self._clock, self._is_subject(entity, report))
            skipped += [(s, f"time limit: {why}") for s, why in dropped]
            self._missed.extend(f"{s.name} on {entity}" for s, _ in dropped)
        return run, skipped

    @staticmethod
    def _is_subject(entity: Entity, report: Report | None) -> bool:
        """Something that was searched for, or the same name in another alphabet - not a lead met on the way."""
        if report is None:
            return False
        return any(entity == t for t in report.targets) or entity.value in report.meta.get("same_name", [])

    async def run(self, targets: list[Entity], report: Report | None = None, via: str | None = None,
                  resume: bool = False) -> Report:
        """Search `targets`. Passing an existing `report` extends that case (Maltego-style transforms):
        new findings merge into it and what it already knows seeds the cooperative knowledge base.
        `resume` continues an interrupted search: only what hadn't finished is asked."""
        if report is None:
            report = Report(targets=list(targets))
        else:
            if resume:
                self._reopen(report)
            else:                          # extending a case: if this is stopped, only the new part is left to do
                again = {str(t) for t in targets}
                done = (report.meta.get("journal") or {}).get("done")
                if done is None:
                    done = [(s.name, str(e)) for e, _, _ in report.entities.values() for s in self.sources]
                self._done = {tuple(x) for x in done if x[1] not in again}
            spec = set(report.meta.get("speculative", []))
            for f in report.findings.values():
                if str(f.target) not in spec:
                    self.knowledge.observe(f)
            for e, d, _ in report.entities.values():
                self.knowledge.add_entity(e, user_supplied=d == 0)
            report.finished = None
        self.report = report
        self._quoted(report, targets)
        self._minus(report, targets)
        unfinished = None if resume else report.meta.get("journal")      # extending a stopped case doesn't finish it
        report.meta["journal"] = {"done": sorted(map(list, self._done)),
                                  "options": unfinished["options"] if unfinished else self._saved_options()}
        self._began = time.time()
        self._clock = Clock(self.options.time_limit) if self.options.time_limit > 0 else None
        self.knowledge.on_read = self._note_read if self.options.investigate else None
        from panoptes.sources.base import set_process_priority
        set_process_priority(self.options.profile)
        self.events.on_log("info", f"Search started: {', '.join(map(str, targets))} (resource profile: {self.options.profile})")
        for t in targets:
            self.knowledge.add_entity(t, user_supplied=via is None)
        async with make_client(self.config, self.options) as client:
            ctx = Context(client, self.config, self.options, self.events)
            ctx.report = report
            ctx.knowledge = self.knowledge
            ctx.clock = self._clock
            ctx.heavy = {s.name for s in self.sources if s.heavy}
            self._open_memory(ctx)
            live = asyncio.ensure_future(self._live()) if self.events.wants_snapshots else None
            saving = asyncio.ensure_future(self._autosave()) if self.autosave else None
            try:
                await self._pivot_stream(ctx, report, targets, via, resume)
                await self._finalize(ctx, report)
                self._leave_out(report)
                self._crosscheck(report)
                self._discount_untrusted(report)
                self._search_note(ctx, report)
                if self.options.correlate:
                    from panoptes.correlate import correlate
                    for finding in correlate(report):
                        self._add(report, finding)
                self._across_cases(report)
                if not unfinished and not self._missed:
                    report.meta.pop("journal", None)       # complete: nothing left to continue
            finally:
                if saving is not None:
                    saving.cancel()
                if "journal" in report.meta:
                    report.meta["journal"]["done"] = sorted(map(list, self._done))
                self._close_memory(ctx)
                if live is not None:
                    live.cancel()
                from panoptes import browser
                await browser.release(ctx)
                self._costs.learn(self._timings)
                report.finished = time.time()
                self.events.on_log("info", f"Search finished: {len(report.findings)} findings, "
                                           f"{len(report.entities)} entities, {report.finished - self._began:.0f}s")
        self._emit_snapshot(final=True)
        return report

    def _quoted(self, report: Report, targets: list[Entity]) -> None:
        """Names typed in quotation marks mean exactly that name: nobody with another name in between."""
        from panoptes.names import only_these
        exact = list(dict.fromkeys(report.meta.get("exact_names", []) + [t.value for t in targets if t.kind == "name" and t.exact]))
        if exact:
            report.meta["exact_names"] = exact
            self.events.on_log("info", f"Only the name exactly as quoted: {', '.join(exact)}")
        only_these(exact)

    def _minus(self, report: Report, targets: list[Entity]) -> None:
        """Terms typed as -"term": nothing that names them is searched, followed or shown. A term that is part of what
        is searched would leave out everything, so that one is not used."""
        from panoptes.exclude import leave_out, plain
        terms = list(dict.fromkeys(report.meta.get("excluded", []) + list(self.options.leave_out or [])))
        searched = [plain(t.value) for t in targets + list(report.targets)]
        kept = [t for t in terms if not any(plain(t) in s for s in searched)]
        for t in terms:
            if t not in kept:
                self.events.on_log("warning", f'Not leaving out "{t}": it is part of what is searched')
        if kept:
            report.meta["excluded"] = kept
            self.events.on_log("info", "Leaving out: " + ", ".join(f'"{t}"' for t in kept))
        leave_out(kept)

    def _someone_else(self, report: Report, f: Finding) -> bool:
        """With a name in quotation marks: is this about somebody with a longer name? What you typed yourself (an email, a
        username) stays yours whatever name its pages show."""
        from panoptes.names import about_another, not_the_quoted
        if not report.meta.get("exact_names"):
            return False
        f.pivots = [p for p in f.pivots if p.kind != "name" or not not_the_quoted(p.value)]
        typed = {t.key() for t in report.targets if t.kind != "name"}
        return f.target.key() not in typed and about_another(f)

    def _leave_out(self, report: Report) -> None:
        """An account's page is often read after the account was found: with a name in quotation marks, or a term
        typed with a minus, look again. A case extended with a new minus term loses what names it."""
        from panoptes.exclude import entity_left_out, finding_left_out
        if not report.meta.get("exact_names") and not report.meta.get("excluded"):
            return
        for key, f in list(report.findings.items()):
            if finding_left_out(f):
                del report.findings[key]
                report.meta["excluded_out"] = report.meta.get("excluded_out", 0) + 1
            elif self._someone_else(report, f):
                del report.findings[key]
                report.meta["left_out"] = report.meta.get("left_out", 0) + 1
            else:
                f.pivots = [p for p in f.pivots if not entity_left_out(p)]

    # ---- memory
    def _saved_options(self) -> dict:
        from dataclasses import asdict
        return {k: sorted(v) if isinstance(v, set) else v for k, v in asdict(self.options).items()}

    def _open_memory(self, ctx: Context) -> None:
        self._ctx = ctx
        ctx.modules = {s.name: type(s).__module__.rsplit(".", 1)[-1] for s in self.sources}
        if not self.autosave:            # a search that isn't kept leaves nothing behind
            return
        if self.options.cache != "off" and self.config.get("web_cache") != "off":
            from panoptes.webcache import WebCache
            try:
                ctx.cache = WebCache(self.config, refresh=self.options.cache == "refresh")
            except Exception as exc:     # a locked or broken cache must never stop a search
                self.events.on_log("debug", f"web cache unavailable: {exc}")
        if self.options.vault and ctx.cache is not None and self.config.get("evidence_vault") != "off":
            from panoptes.webcache import Recent
            ctx.recent = Recent()

    def _close_memory(self, ctx: Context) -> None:
        if ctx.cache is not None:
            if ctx.cache.hits:
                self.events.on_log("info", f"{ctx.cache.hits} page(s) reused from the last day, {ctx.requests} requests sent")
            ctx.cache.close()
            ctx.cache = None
        self._write_blobs()

    def _write_blobs(self) -> None:
        if self._blobs:
            from panoptes.storage import put_blobs
            try:
                put_blobs(list(self._blobs.items()))
                self._blobs = {}
            except Exception as exc:     # kept, and tried again with the next save
                self.events.on_log("warning", f"page captures could not be saved: {exc}")

    def _capture(self, f: Finding) -> None:
        """Keep the page a finding was read from."""
        recent = self._ctx.recent if self._ctx else None
        if recent is None or not f.url or f.kind != "finding" or "capture" in f.data:
            return
        got = recent.get(f.url)
        if got:
            import hashlib
            at, url, kind, body = got
            sha = hashlib.sha256(body).hexdigest()
            f.data["capture"] = {"sha256": sha, "fetched": round(at, 1), "url": url, "type": kind, "size": len(body)}
            self._blobs[sha] = body

    def save(self) -> int | None:
        """Save the case as it is now (created the first time). Returns its number."""
        if self.report is None or not self.report.findings:
            return self.case_id
        from panoptes import storage
        self._write_blobs()
        if "journal" in self.report.meta:
            self.report.meta["journal"]["done"] = sorted(map(list, self._done))
        if self.case_id is None or not storage.update_case(self.case_id, self.report):
            self.case_id = storage.save_case(self.report)
        return self.case_id

    async def _autosave(self) -> None:
        seen = -1
        while True:
            await asyncio.sleep(AUTOSAVE)
            if self._changes == seen:
                continue
            seen = self._changes
            try:
                self.save()
            except Exception as exc:
                self.events.on_log("warning", f"autosave failed: {exc}")

    def _reopen(self, report: Report) -> None:
        """Undo what stopping added, and remember which sources had finished for which entity."""
        self._done = {tuple(x) for x in (report.meta.get("journal") or {}).get("done", [])}
        for f in report.findings.values():
            if "trust_adjusted" in f.data:
                f.confidence = f.data.pop("trust_adjusted")
                if f.data.get("note") == UNVERIFIED_NOTE:
                    f.data.pop("note")
        report.findings = {k: f for k, f in report.findings.items() if f.kind != "conclusion"}

    def _across_cases(self, report: Report) -> None:
        if not self.autosave or self.config.get("memory_links") != "on":
            return
        from panoptes.storage import linked
        try:
            for x in linked(report, self.case_id):
                self._add(report, Finding(category="insight", title="Seen in another case",
                                          value=f"{x['kind']} {x['value']} also appears in case #{x['case']} ({x['name']})",
                                          source="memory", target=report.targets[0], confidence=0.9,
                                          data={"severity": "info", "case": x["case"]}))
        except Exception as exc:
            self.events.on_log("warning", f"other cases could not be checked: {exc}")

    def _discount_untrusted(self, report: Report) -> None:
        """Findings about entities we can't tie to the subject: keep them, but their confidence says so."""
        from panoptes.knowledge import doubtful_entities
        doubtful = doubtful_entities(report)
        for f in report.findings.values():
            if str(f.target) in doubtful and "trust_adjusted" not in f.data:
                f.data["trust_adjusted"] = round(f.confidence, 3)
                f.data["note"] = UNVERIFIED_NOTE
                f.confidence = round(f.confidence * 0.5, 3)
                self.events.on_finding(f, False)

    def _search_note(self, ctx: Context, report: Report) -> None:
        """Say so when search engines blocked us, instead of letting 'no web results' look like 'nothing exists'."""
        from panoptes.search import limited_note
        if self._needs_key and report.targets:
            listed = "; ".join(f"{name} ({key})" for name, (key, _) in sorted(self._needs_key.items()))
            self._add(report, Finding(category="insight", title="More sources available",
                                      value=f"{len(self._needs_key)} source(s) that apply to this search were skipped for "
                                            f"a missing key - add it in Settings to include them: {listed}",
                                      source="panoptes", target=report.targets[0], confidence=0.9,
                                      data={"severity": "info", "sources": sorted(self._needs_key)}))
        if report.targets:
            self._add(report, self._coverage(ctx, report))
        note = limited_note(ctx)
        if note and report.targets:
            self.events.on_log("warning", note)
            self._add(report, Finding(category="insight", title="Web search limited", value=note, source="panoptes",
                                      target=report.targets[0], confidence=0.9, data={"severity": "info"}))

    def _coverage(self, ctx: Context, report: Report) -> Finding:
        """A plain-language account of what this search did, what got in its way and what would find more."""
        from panoptes.search import status as search_status
        st = search_status(ctx)
        entities = len(report.entities)
        guesses = len(report.meta.get("speculative", []))
        lines = [f"{len(self._ran)} sources ran {sum(self._ran.values())} checks on {entities} identifiers"
                 + (f" ({guesses} of them guessed handles/leads, checked lightly)" if guesses else "")
                 + f" in {time.time() - self._began:.0f}s."]
        if self._missed:
            lines.append(f"The {self.options.time_limit / 60:.0f}-minute limit was reached with this still to do: "
                         f"{_listed(self._missed)}. Continue the case to finish it.")
        if report.meta.get("exact_names"):
            names = ", ".join(f'"{n}"' for n in report.meta["exact_names"])
            lines.append(f"Only {names}, as you put the name in quotation marks: {report.meta.get('left_out', 0)} result(s) about "
                         "people with another name in between were left out.")
            from panoptes.names import other_spelling, respelled
            also = [x for n in report.meta["exact_names"] for x in (respelled(n), other_spelling(respelled(n))) if x and x != n]
            if also:
                lines.append("The same name in its other spelling was looked for too: " + ", ".join(dict.fromkeys(also)) + ".")
        if report.meta.get("excluded"):
            terms = ", ".join(f'-"{t}"' for t in report.meta["excluded"])
            lines.append(f"Left out as you asked ({terms}): {report.meta.get('excluded_out', 0)} result(s) that named it were not kept, "
                         "and nothing naming it was searched.")
        used = st.get("used", {})
        if used:
            via = "the local browser" if st.get("local") else "a search API" if st.get("keyed") else "free search engines"
            lines.append(f"Web search: {sum(used.values())} queries through {via} ({', '.join(sorted(used))}).")
        if st.get("cached"):
            lines.append(f"{st['cached']} search(es) answered from the last few days' results, without asking an "
                         "engine again.")
        if st.get("blocked"):
            lines.append(f"Engines that asked for a captcha or blocked queries: {', '.join(st['blocked'])}.")
        walls = len(ctx.shared.get("walled-probes", ()))
        if walls:
            lines.append(f"{walls} site check(s) hit a bot wall; up to 12 per handle were re-checked in the local browser.")
        if self._failed:
            lines.append("Sources that failed or timed out: " + ", ".join(
                f"{k} ({v.split(':')[0][:40]})" for k, v in sorted(self._failed.items())[:10]) + ".")
        tips = []
        if self._needs_key:
            tips.append(f"add keys for {len(self._needs_key)} more source(s) (Settings)")
        if any(k in self._needs_key for k in ("facebook-search", "linkedin-search", "instagram-search")):
            tips.append("a burner Facebook / LinkedIn / Instagram login adds people search by name")
        if guesses:
            tips.append("guessed handles stay under Unverified leads until something ties them to the subject - "
                        "search one directly to confirm it")
        if tips:
            lines.append("To find more: " + "; ".join(tips) + ".")
        return Finding(category="insight", title="What Panoptes checked", value=" ".join(lines), source="panoptes",
                       target=report.targets[0], confidence=0.9,
                       data={"severity": "info", "sources_run": len(self._ran), "failed": sorted(self._failed),
                             "web_queries": sum(used.values()) if used else 0})

    async def wrap_up(self, budget: float = 25.0) -> None:
        """After a stop: cross-check, run the global passes briefly, and correlate - so a stopped search still
        gets a full overview of everything found so far."""
        report = self.report
        if report is None:
            return
        self._crosscheck(report)
        try:
            async with make_client(self.config, self.options) as client:
                ctx = Context(client, self.config, self.options, self.events)
                ctx.report, ctx.knowledge = report, self.knowledge
                ctx.shared["browser"] = None         # the search was stopped: don't open the browser again
                await asyncio.wait_for(self._finalize(ctx, report), budget)
        except (asyncio.TimeoutError, Exception):
            pass
        self._discount_untrusted(report)
        if self.options.correlate:
            from panoptes.correlate import correlate
            for finding in correlate(report):
                self._add(report, finding)
        report.finished = time.time()
        self._emit_snapshot(final=True)

    def _crosscheck(self, report: Report) -> None:
        if not self.options.cooperative:
            return
        for f in crosscheck(report, self.knowledge):
            self.events.on_finding(f, False)

    async def _finalize(self, ctx: Context, report: Report) -> None:
        """Global passes that need every entity's results (avatar/face clustering, etc.)."""
        for source in self._used.values():
            fin = getattr(source, "finalize", None)
            if not fin:
                continue
            try:
                limit = self.options.source_timeout
                if self._clock:
                    limit = max(1.0, min(limit, self._clock.hard_left * 0.6))
                for f in await asyncio.wait_for(fin(ctx, report), limit):
                    self._add(report, f)
            except Exception as exc:
                report.errors.append(f"{source.name} (finalize): {exc.__class__.__name__}: {exc}")
                self.events.on_log("error", f"{source.name} finalize failed: {exc}")

    def _add(self, report: Report, finding: Finding) -> bool:
        from panoptes.exclude import LEFT_OUT, entity_left_out, finding_left_out
        if LEFT_OUT.get():
            if finding_left_out(finding):
                report.meta["excluded_out"] = report.meta.get("excluded_out", 0) + 1
                return False
            finding.pivots = [p for p in finding.pivots if not entity_left_out(p)]
        if self._someone_else(report, finding):
            report.meta["left_out"] = report.meta.get("left_out", 0) + 1
            return False
        self._capture(finding)
        merged, is_new = report.add(finding)
        self._changes += 1
        # What a guessed handle's profiles say is not yet known to be about the subject: it doesn't become shared
        # knowledge (a namesake's name would otherwise "corroborate" other namesakes).
        if self.options.cooperative and str(merged.target) not in report.meta.get("speculative", []):
            self.knowledge.observe(merged)
        self.events.on_finding(merged, is_new)
        return is_new

    async def _pivot_stream(self, ctx: Context, report: Report, targets: list[Entity], via: str | None,
                            resume: bool = False) -> None:
        """Search the targets and follow pivots as soon as they're found.

        Each entity's pivots start the moment that entity's search is done - a slow entity (a username checked on
        thousands of sites) no longer holds back every other lead at the same depth. Whenever any search finishes,
        all finished entities are re-scanned, so a finding corroborated by a later search can still become a pivot."""
        running: dict[asyncio.Future, tuple[Entity, int]] = {}
        clock, rounds, before = self._clock, 0, -1
        finished: dict[int, set] = {}
        launched: dict[int, int] = {}

        def follow(ent: Entity, depth: int, why: str | None) -> None:
            spec = set(report.meta.get("speculative", []))
            if clock and not clock.admit(str(ent) in spec):
                self._missed.append(f"lead {ent}")
                return
            self.knowledge.add_entity(ent, confidence=report.meta.get("trust", {}).get(str(ent), 0.7))
            launch(ent, depth, why)

        confirmed: dict[tuple, str] = {}

        def confirm() -> None:
            """A username that turns out to be the subject's is searched like the ones you typed: on every site, by
            every source, and its own leads are followed. One already searched as a guess gets the rest now."""
            from panoptes.knowledge import confirmed_handles
            if not (self.options.cooperative and self.options.depth):
                return
            trust, spec = report.meta.setdefault("trust", {}), report.meta.setdefault("speculative", [])
            for key, (ent, why) in confirmed_handles(report).items():
                if key in confirmed or key not in report.entities:
                    continue
                ent, depth, _ = report.entities[key]
                confirmed[key] = why
                if depth == 0:
                    continue
                trust[str(ent)] = max(0.9, trust.get(str(ent), 0))
                self.knowledge.add_entity(ent, confidence=0.9)
                self.events.on_log("info", f"{ent} is the subject's ({why}): searching it in full")
                if str(ent) in spec:
                    spec.remove(str(ent))
                    again = [s for s in self.plan(ent, report)[0] if s.name in GUESS_LIGHT]
                    running[asyncio.ensure_future(self._again(ent, again, ctx, report))] = (ent, depth)

        def reach(depth: int) -> bool:
            """Leads are followed `depth` steps from what you typed, and as far again from a confirmed username."""
            return depth < self.options.depth

        def launch(ent: Entity, depth: int, why: str | None) -> None:
            self._changes += 1
            report.entities[ent.key()] = (ent, depth, why)
            self.events.on_entity(ent, depth, why)
            launched[depth] = launched.get(depth, 0) + 1
            running[asyncio.ensure_future(self._search_entity(ent, ctx, report))] = (ent, depth)

        seen: set = set()
        if resume:
            for ent, depth, why in list(report.entities.values()):     # sources that had finished are skipped
                seen.add(ent.key())
                launch(ent, depth, why)
        for t in targets:
            if t.key() not in seen:       # 'Jose Garcia' and 'José García' are one search, not two
                seen.add(t.key())
                launch(t, 0, via)
        def early() -> None:
            """Strong leads (85%+) of entities still being searched start right away: a slow source on the email
            (a search engine waiting on a captcha) must not hold back the name, handle and domain it revealed."""
            busy: dict[int, set] = {}
            for e, d in running.values():
                busy.setdefault(d, set()).add(e.key())
            for depth, keys in busy.items():
                room = self.options.max_entities_per_level - launched.get(depth + 1, 0)
                if not reach(depth):
                    keys &= set(confirmed)
                if not keys or depth > self.options.depth or room <= 0:
                    continue
                for ent, why in self._next_level(report, depth, only=keys, limit=room, min_conf=EARLY_PIVOT):
                    follow(ent, depth + 1, why)

        def levels() -> None:
            for depth in sorted(finished):
                room = self.options.max_entities_per_level - launched.get(depth + 1, 0)
                keys = finished[depth] if reach(depth) else finished[depth] & set(confirmed)
                if not keys or depth > self.options.depth or room <= 0:
                    continue
                for ent, why in self._next_level(report, depth, only=keys, limit=room):
                    follow(ent, depth + 1, why)

        ticks, asked_early = 0, -1
        try:
            while running:
                if clock and clock.up():
                    break
                done, _ = await asyncio.wait(list(running), timeout=min(3, clock.left) if clock else 3, return_when=asyncio.FIRST_COMPLETED)
                for fut in done:
                    ent, depth = running.pop(fut)
                    fut.result()
                    finished.setdefault(depth, set()).add(ent.key())
                if not done:
                    ticks += 1
                    if ticks % 3 == 0:
                        # cross-checks mid-search too: a fuller name on the subject's account becomes a lead now,
                        # not when the (long) handle search ends
                        self._crosscheck(report)
                    confirm()
                    early()
                    continue
                self._crosscheck(report)
                confirm()
                levels()
                early()
                slow = {x.name for x in self.sources if x.slow}
                if running and self._unfinished and all(n in slow for n, _ in self._unfinished) \
                        and not (clock and clock.up()) and asked_early != len(report.findings):
                    # only slow sources (search engines, the dark web, login-walled sites) are still at work: what was
                    # learned meanwhile is asked about now rather than after them. They still finish, and anything
                    # they turn up is asked about again at the end.
                    asked_early = len(report.findings)
                    for ent, depth, again in self._outdated(ctx, report, rounds < ROUNDS):
                        running[asyncio.ensure_future(self._again(ent, again, ctx, report))] = (ent, depth)
                if not running and not (clock and clock.up()):
                    # Everything asked has answered. What was learned on the way may change what to ask - as long as
                    # that keeps finding something. Checks that were cut short are always completed.
                    more = rounds < ROUNDS and before < len(report.findings)
                    rounds, before = rounds + 1, len(report.findings)
                    for ent, depth, again in self._outdated(ctx, report, more):
                        running[asyncio.ensure_future(self._again(ent, again, ctx, report))] = (ent, depth)
        finally:
            cut = [e for e, _ in running.values()]
            for fut in running:
                fut.cancel()
            if clock and clock.up() and running:
                await asyncio.wait(list(running), timeout=5)
                self._missed += [f"{n} on {e}" for n, e in sorted(self._unfinished | ctx.partial) if e in set(map(str, cut))]
            self._missed = [x for x in dict.fromkeys(self._missed)
                            if not any(x == f"lead {e}" for e, _, _ in report.entities.values())]

    # ---- asking again
    def _note_read(self, kind: str) -> None:
        run = current_run.get()
        if run is not None and kind not in self._read.setdefault(run, {}):
            self._read[run][kind] = self._facts(kind)

    def _facts(self, kind: str) -> frozenset:
        return frozenset(k[1] for k, f in self.knowledge.facts.items() if k[0] == kind and f.trusted(self.knowledge.threshold))

    def _outdated(self, ctx: Context, report: Report, learned: bool = True) -> list[tuple[Entity, int, list[Source]]]:
        """Sources that would ask something else now: a fact they built their questions on has become known since, or
        they stopped early to let others have a turn. Guessed leads aren't worth a second visit."""
        learned = learned and self.options.investigate
        spec = set(report.meta.get("speculative", []))
        out = []
        for ent, depth, _ in list(report.entities.values()):
            guess = str(ent) in spec
            again = []
            for s in self.plan(ent, report)[0]:
                key = (s.name, str(ent))
                read = self._read.get(key, {})
                new = [] if guess or not learned else [k for k, was in read.items() if self._facts(k) - was]
                if key in ctx.partial or (new and not s.heavy and key in self._done):
                    if new and key not in ctx.partial:
                        self.events.on_log("info", f"{s.name} on {ent}: asking again, knowing more ({', '.join(sorted(new))})")
                    again.append(s)
            if again:
                out.append((ent, depth, again))
        return out

    async def _again(self, entity: Entity, sources: list[Source], ctx: Context, report: Report) -> None:
        for stage in STAGES:
            for s in sources:
                key = (s.name, str(entity))
                if s.stage == stage:
                    self._read.pop(key, None)
                    ctx.partial.discard(key)
            await asyncio.gather(*(self._run_source(s, entity, ctx, report) for s in sources if s.stage == stage))

    def _next_level(self, report: Report, depth: int, only: set | None = None,
                    limit: int | None = None, min_conf: float | None = None) -> list[tuple[Entity, str | None]]:
        current = {k for k, (_, d, _) in report.entities.items() if d == depth}
        if only is not None:
            current &= only
        limit = self.options.max_entities_per_level if limit is None else limit
        candidates: dict[tuple, tuple[Entity, str, float]] = {}
        from panoptes.identity import resolve
        who = resolve(report) if self.options.cooperative else None
        doubtful, unsettled, settled, same = set(), set(), set(), set()
        from panoptes.knowledge import confirmed_handles
        sure = confirmed_handles(report) if self.options.cooperative else {}
        if self.options.cooperative:
            from panoptes.knowledge import doubtful_entities
            doubtful = doubtful_entities(report)
            told = report.meta.setdefault("told", [])     # each note once, however often this runs
            for key in sorted(doubtful):
                if f"doubt:{key}" in told:
                    continue
                told.append(f"doubt:{key}")
                self.events.on_log("info", f"not following leads from {key}: " + (
                    "it is a guess that nothing has tied to the subject yet" if key in report.meta.get("speculative", [])
                    else "its profiles name a different person"))
        name_leads = {p.value for f in report.findings.values() for p in f.pivots if p.kind == "name"}
        tied_names = {p.value for f in report.findings.values() for p in f.pivots if p.kind == "name"
                      and any("fuller name of" in str(x) for x in f.data.get("corroborated_by", []))}
        name_leads |= {e.value for e, _d, _v in report.entities.values() if e.kind == "name"}
        # display names already seen ('Jane Doe Smith (@jd) on Flipboard') show what a cut-short name stands for
        name_leads |= {re.split(r"\s\(@", f.value)[0] for f in report.findings.values()
                       if f.category in ("alias", "profile") and "name" in f.title.lower() + " display title"}
        from panoptes.sources.registries import registered_in
        from panoptes.sources.sitedb import platform_hosts
        for f in report.findings.values():
            floor = max(self.options.pivot_min_confidence, min_conf or 0)
            made = f.title == "Username candidate" and min_conf is not None and f.confidence >= self.options.pivot_min_confidence
            if f.target.key() not in current or f.confidence < floor and not made and not (f.title in SAME_NAME and f.confidence >= 0.45) and not (
                    # a company with a register we can ask: the register checks it against the subject's name
                    min_conf is None and f.confidence >= 0.45
                    and any(p.kind == "company" and registered_in(p.value) for p in f.pivots)):
                continue
            if str(f.target) in doubtful:
                continue
            if f.data.get("conflicts_with"):
                continue  # don't follow leads out of findings that look like a different person
            for p in f.pivots:
                if p.kind not in self.options.pivot_kinds or p.key() in report.entities:
                    continue
                if p.kind == "domain" and f.target.kind in ("username", "name", "email", "phone") \
                        and p.value.lower().removeprefix("www.") in platform_hosts():
                    continue              # a link to an account on a platform, not a website of their own
                if p.kind == "name" and f.title in SAME_NAME and any(f.target == t for t in report.targets):
                    letters = same_letters(p.value)
                    if any(same_letters(x) == letters for x in report.meta.get("same_name", [])):
                        continue                    # 'Heungmin Son' is being searched: 'Son Heung-min' would be the same again
                    # the searched name in the other alphabet is no lead to somebody new: searched first, and as much theirs
                    settled.add(p.key())
                    same.add(p.key())
                    if f.confidence >= 0.6:
                        self.knowledge.add_entity(p, confidence=0.9)       # a page that shows it shows the subject's name
                    if p.value not in report.meta.setdefault("same_name", []):
                        report.meta["same_name"].append(p.value)
                    if p.exact and p.value not in report.meta.setdefault("exact_names", []):
                        from panoptes.names import only_these
                        report.meta["exact_names"].append(p.value)
                        only_these(report.meta["exact_names"])
                    candidates[p.key()] = (p, f"{f.target} → {f.title}", f.confidence)
                    continue
                if f.confidence < floor and not made and not (p.kind == "company" and registered_in(p.value)):
                    continue
                if p.kind == "name" and (plain := untitled(p.value)) != p.value:
                    p = Entity("name", plain, exact=p.exact)
                    if p.key() in report.entities:
                        continue              # 'Dr. Jane Testman' is being searched already
                if p.kind == "name":
                    from panoptes.knowledge import looks_like_name
                    if not looks_like_name(p.value) or _truncated(p.value, name_leads):
                        continue          # 'Jane Doe Photographer' / 'Jane Doe Smi' aren't people to search
                whose = who.of(f) if who else None
                if whose is not None and whose < 0.6:      # probably somebody else's page: still searched, but labelled
                    unsettled.add(p.key())
                elif p.kind != "name" or f.confidence >= 0.9 or f.data.get("corroborated_by"):
                    settled.add(p.key())
                if p.kind == "name" and f.confidence < 0.9 and not f.data.get("corroborated_by"):
                    # a candidate a description points to is followed as an unverified lead: that is the search
                    if (f.confidence < 0.75 and not (f.source == "clue-search" and f.confidence >= 0.6))                             or min_conf is not None:
                        continue
                    unsettled.add(p.key())  # one page's word for it: searched, but as an unverified lead
                prev = candidates.get(p.key())
                if prev is None or f.confidence > prev[2]:
                    candidates[p.key()] = (p, f"{f.target} → {f.title}", f.confidence)
        ranked = sorted(candidates.values(), key=lambda c: (c[0].key() not in same, -c[2]))
        # Trust propagates down the pivot chain. Guess-type leads (aliases, alt candidates, name-generated handles,
        # guessed emails) start low. Low-trust entities are searched, but they don't feed the subject's profile or
        # spawn further leads until something independently ties them to the subject.
        trust = report.meta.setdefault("trust", {})
        spec = report.meta.setdefault("speculative", [])
        for e, via, conf in ranked[:limit]:
            parent = via.split(" → ")[0]
            t = conf * trust.get(parent, 1.0)
            if any(k in via for k in GUESS_SOURCES) or e.key() in unsettled - settled:
                t = min(t, 0.6)
            if e.key() in sure:
                t = max(t, 0.9)
            if e.key() in same:
                t = 0.9 if conf >= 0.6 else 0.8        # a reading that is one of several: theirs, if a little less sure
            if e.kind == "name" and e.value in tied_names:
                t = max(t, min(0.95, trust.get(parent, 1.0)))   # tied to the subject's known name: as trusted as
                                                                # the account it came from
            trust[str(e)] = round(t, 3)
            if t < 0.8 and str(e) not in spec:
                spec.append(str(e))
        if len(ranked) > limit and not report.meta.get(f"pivot-cap-{depth}"):
            report.meta[f"pivot-cap-{depth}"] = True
            self.events.on_log("warning", f"{len(ranked)} pivots found at depth {depth + 1}; following the top "
                                          f"{self.options.max_entities_per_level} by confidence")
        return [(e, via) for e, via, _ in ranked[:limit]]

    async def _search_entity(self, entity: Entity, ctx: Context, report: Report) -> None:
        run, skipped = self.plan(entity, report)
        for s, why in skipped:
            self.events.on_log("debug", f"{s.name}: skipped ({why})")
            if why.startswith("needs config key"):
                self._needs_key.setdefault(s.name, (why.split(": ", 1)[-1], s.description))
        for s in run:
            if (s.name, str(entity)) in self._done:
                self._used[s.name] = s               # its global pass at the end still runs
        run = [s for s in run if (s.name, str(entity)) not in self._done]
        self._unfinished |= {(s.name, str(entity)) for s in run}
        await self._search_staged(entity, run, ctx, report)

    async def _search_staged(self, entity: Entity, run: list[Source], ctx: Context, report: Report) -> None:
        """A stage doesn't wait for sources that queue at search engines or Tor (with a time limit: for any slow source).
        The next stage starts on what there is, and the sources that started too early look again once the slow ones
        have brought something new."""
        tasks: dict[asyncio.Task, Source] = {}
        started: dict[str, float] = {}
        brought: dict[str, float] = {}           # source -> when it finished, if it brought anything new

        async def one(s: Source) -> None:
            started[s.name] = time.monotonic()
            if await self._run_source(s, entity, ctx, report):
                brought[s.name] = time.monotonic()

        try:
            for stage in STAGES:
                # a source that starts beside unfinished ones isn't settled: a continued search asks it again
                early = any(not t.done() for t in tasks)
                stage_tasks = {}
                for s in run:
                    if s.stage == stage:
                        if early:
                            self._early.add((s.name, str(entity)))
                        stage_tasks[asyncio.ensure_future(one(s))] = s
                tasks.update(stage_tasks)
                if stage_tasks and stage != STAGES[-1]:
                    quick = [t for t, s in stage_tasks.items() if not s.slow]
                    if self._clock:
                        await asyncio.wait(list(stage_tasks), timeout=self._clock.gate())
                    elif quick:
                        await asyncio.wait(quick)
                if stage == "enrich":
                    self._crosscheck(report)
            if tasks:
                await asyncio.gather(*tasks)
            for stage in STAGES[1:]:
                again = []
                for s in run:
                    key = (s.name, str(entity))
                    if s.stage != stage or key not in self._early:
                        continue
                    self._early.discard(key)
                    before = [x.name for x in run if STAGES.index(x.stage) < STAGES.index(stage)]
                    if started[s.name] < max((brought.get(n, 0) for n in before), default=0) \
                            or f"walled-jobs:{entity.value.lower()}" in ctx.shared and s.name == "walled-accounts":
                        again.append(s)
                    else:
                        self._done.add(key)
                if again and not (self._clock and self._clock.up()):
                    await asyncio.gather(*(one(s) for s in again))
                self._crosscheck(report)
        finally:
            for t in tasks:
                t.cancel()

    async def _run_source(self, source: Source, entity: Entity, ctx: Context, report: Report) -> int:
        """Run one source with a watchdog: stopped if it goes quiet for idle_timeout or exceeds source_timeout.
        Returns how many new findings it brought."""
        self._used[source.name] = source
        self.events.on_source_start(source.name, entity)
        key = (source.name, str(entity))
        count, said, error = 0, 0, None
        start = time.monotonic()
        ctx.activity[key] = start
        ctx.turned_away.pop(key, None)

        from panoptes.sources.base import elsewhere
        foreign = bool(source.country) and entity.kind in ("name", "company") and elsewhere(ctx, source.country)

        async def consume():
            nonlocal count, said
            async for finding in source.search(entity, ctx):
                said += 1
                ctx.activity[key] = time.monotonic()
                if entity.kind == "company" and finding.category in ("news", "web", "record") and \
                        finding.title != "Company + place" and not _local(ctx, finding):
                    finding.confidence = round(min(finding.confidence, 0.35), 3)
                    finding.data.setdefault("note", "doesn't mention the subject's place - possibly a namesake company")
                if foreign:     # a name match in another country's registry is most likely a namesake
                    finding.confidence = round(finding.confidence * 0.4, 3)
                    finding.data.setdefault("note", f"a {source.country} registry, but the subject appears to be "
                                                    f"in {ctx.knowledge.country_code()} - probably a namesake")
                count += self._add(report, finding)

        token = current_run.set(key)
        task = asyncio.ensure_future(consume())  # inherits current_run, so its requests count as activity
        current_run.reset(token)
        stopped_by_watchdog = False
        try:
            while not task.done():
                await asyncio.wait({task}, timeout=5)
                if task.done():
                    break
                now = time.monotonic()
                idle = now - ctx.activity.get(key, start)
                patience = self.options.idle_timeout
                if self._clock:
                    patience = min(patience, max(30.0, self._clock.limit * 0.25))
                if idle > patience or now - start > self.options.source_timeout:
                    stopped_by_watchdog = True
                    error = (f"stopped: no activity for {idle:.0f}s" if idle > patience
                             else f"stopped: exceeded {self.options.source_timeout:.0f}s")
                    self.events.on_log("warning", f"{source.name} on {entity} {error} - keeping its {count} results")
                    task.cancel()
                    break
            try:
                await task
            except asyncio.CancelledError:
                if not stopped_by_watchdog:
                    raise
        except asyncio.CancelledError:
            task.cancel()
            error = error or "cancelled"
            raise
        except Exception as exc:  # one broken source must never sink the whole search
            error = f"{exc.__class__.__name__}: {exc}"
            report.errors.append(f"{source.name} ({entity}): {error}")
            self.events.on_log("error", f"{source.name} failed for {entity}: {error}")
        finally:
            ctx.activity.pop(key, None)
            self._ran[source.name] = self._ran.get(source.name, 0) + 1
            if not error and key not in ctx.turned_away:       # a site that refuses to answer says nothing about the source
                self._timings.append((source.name, entity.kind, time.monotonic() - start, said, str(entity), self._is_subject(entity, report)))
            if error and error != "cancelled":
                self._failed[source.name] = error
            elif not error:
                refused = ctx.turned_away.pop(key, None)
                if refused and not said and not source.heavy:
                    # "too many requests" isn't "nobody by that name": say so, and ask again once the rest is done
                    from panoptes.sources.archives import unfinished
                    unfinished(ctx, source.name, entity)
                    who = ", ".join(sorted(refused))
                    ctx.log(f"{source.name}: {who} answered 'too many requests', so nothing found there means little"
                            + (" - asking again at the end" if key in ctx.partial else ""), "warning")
                self._unfinished.discard(key)
                if key not in self._early and key not in ctx.partial:
                    self._done.add(key)
            self.events.on_source_done(source.name, entity, count, error)
        return count


def _listed(items: list[str], most: int = 12) -> str:
    return ", ".join(items[:most]) + (f" and {len(items) - most} more" if len(items) > most else "")


def _truncated(name: str, others: set[str]) -> bool:
    """'Jane Doe Smi' when 'Jane Doe Smith' is also known: a platform cut the name short."""
    from panoptes.knowledge import norm_text
    d = norm_text(name).split()
    for other in others:
        o = norm_text(other).split()
        if len(o) == len(d) and o[:-1] == d[:-1] and o[-1] != d[-1] and o[-1].startswith(d[-1]):
            return True
    return False


def _local(ctx: Context, f: Finding) -> bool:
    """Does a finding about a company mention the subject's place (or sit on that country's domain)? True when the
    place isn't known - then there is nothing to check against."""
    from urllib.parse import urlparse
    from panoptes.knowledge import COUNTRIES
    kb = ctx.knowledge
    cc = (kb.country_code() or "").lower() if kb else ""
    places = [p.split(",")[0].strip().lower() for p in (kb.trusted_values("location") if kb else [])]
    places += [n for n, c in COUNTRIES.items() if c.lower() == cc]
    if not places and not cc:
        return True
    text = f"{f.title} {f.value} {f.data.get('snippet', '')} {f.data.get('page_title', '')}".lower()
    host = (urlparse(f.url or "").hostname or "").lower()
    return (bool(cc) and host.endswith("." + cc)) or any(p and p in text for p in places)


def investigation_options(depth: int = 2, scope: str = "full", nsfw: bool = True, passive: bool = False,
                          has_name: bool = False) -> SearchOptions:
    """Full-investigation preset: every capability on, deep pivots, full site catalog, bigger crawl."""
    options = SearchOptions(depth=depth, scope=scope, nsfw=nsfw, active_dns=not passive, name_permutations=has_name,
                            max_entities_per_level=40, crawl_pages=60)
    options.pivot_kinds |= {"name", "location", "company"}
    return options


def search(targets: list[Entity], options: SearchOptions | None = None, events: Events | None = None,
           config: Config | None = None) -> Report:
    """Synchronous convenience wrapper."""
    return asyncio.run(Engine(config, options, events).run(targets))
