"""Terminal interface."""
from __future__ import annotations

import asyncio
import datetime as dt
import re
from pathlib import Path
from typing import List, Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.progress import BarColumn, MofNCompleteColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.table import Table
from rich.text import Text

from panoptes import __version__
from panoptes.breachintel import display
from panoptes.config import CONFIG_FILE, KNOWN_KEYS, Config
from panoptes.detect import parse_target
from panoptes.engine import Engine, Events, investigation_options, make_client
from panoptes.models import KINDS, Entity, Finding, Report
from panoptes.planner import MAX_MINUTES, MIN_MINUTES, limit_seconds
from panoptes.report import category_rank, export
from panoptes.sources import SOURCES, SearchOptions
from panoptes.sources import sitedb

app = typer.Typer(add_completion=False, no_args_is_help=True, rich_markup_mode="rich",
                  help="[bold yellow]◉ PANOPTES[/] - the all-seeing OSINT super tool.\n\n"
                       "One search fans out to every relevant source, merges duplicate results, "
                       "and follows what it finds.")
config_app = typer.Typer(help="View or change API keys and settings.", no_args_is_help=True)
app.add_typer(config_app, name="config")
console = Console(highlight=False)
TIME_HELP = (f"Minutes the search may take ({MIN_MINUTES}-{MAX_MINUTES}; the app's presets are 2, 5, 10, 15, 20 and 35). The "
             "sources that find the most per second run first and short searches leave out slow ones that seldom find "
             "anything; it ends with a finished summary. 0 or more than 35: as long as it needs")

BANNER = r"""[bold yellow]
   ___  ___   _  ______  ____  ______________
  / _ \/ _ | / |/ / __ \/ _ \/_  __/ __/ __/
 / ___/ __ |/    / /_/ / ___/ / / / _/_\ \
/_/  /_/ |_/_/|_/\____/_/    /_/ /___/___/  [/][dim]v{v} · the all-seeing OSINT tool[/]
"""
CATEGORY_STYLE = {"account": "green", "profile": "cyan", "email": "magenta", "breach": "red", "exposure": "red",
                  "registration": "blue", "dns": "blue", "geolocation": "yellow", "network": "yellow",
                  "subdomain": "dim", "lead": "dim", "web": "cyan", "phone": "cyan", "key": "magenta",
                  "threat": "red", "lookalike": "yellow", "person": "cyan", "location": "yellow", "wallet": "magenta", "vehicle": "green",
                  "url": "dim", "metadata": "dim", "tls": "blue", "summary": "bold yellow", "insight": "bold red"}
QUIET_STREAM = {"subdomain", "lead", "url", "metadata", "summary", "insight", "lookalike"}
SEV_STYLE = {"high": "bold red", "medium": "yellow", "low": "cyan", "info": "dim"}  # too many to stream; summarised at the end


class CLIEvents(Events):
    def __init__(self, progress: Progress, verbose: bool, quiet: bool):
        self.progress = progress
        self.verbose = verbose
        self.quiet = quiet
        self.tasks: dict[tuple, int] = {}

    def _task(self, source: str, entity: Entity):
        key = (source, entity.key())
        if key not in self.tasks:
            self.tasks[key] = self.progress.add_task(f"{source} [dim]{entity.value}[/]", total=None)
        return self.tasks[key]

    def on_entity(self, entity, depth, via):
        if depth:
            self.progress.console.print(f"[bold yellow]↳ pivot[/] {entity.kind} [bold]{entity.value}[/] "
                                        f"[dim](from {via})[/]")
        else:
            self.progress.console.print(f"[bold yellow]◉ target[/] {entity.kind} [bold]{entity.value}[/]")

    def on_source_start(self, source, entity):
        self._task(source, entity)

    def on_progress(self, source, entity, done, total):
        self.progress.update(self._task(source, entity), completed=done, total=total)

    def on_source_done(self, source, entity, count, error):
        tid = self.tasks.pop((source, entity.key()), None)
        if tid is not None:
            self.progress.remove_task(tid)
        if self.verbose:
            self.progress.console.print(f"  [dim]✓ {source} on {entity.value}: {count} findings"
                                        f"{' - ' + error if error else ''}[/]")

    def on_finding(self, f: Finding, is_new):
        if not is_new or self.quiet or f.category in QUIET_STREAM:
            return
        style = CATEGORY_STYLE.get(f.category, "white")
        line = Text("  [+] ", style=style)
        line.append(f"{f.category:<12}", style=style)
        line.append(f"{f.title[:32]:<33}", style="bold")
        line.append(display(f) if f.category == "breach" else f.value[:110])
        if f.category == "account" and len(f.sources) > 1:
            line.append(f"  ({', '.join(sorted(f.sources))})", style="dim")
        self.progress.console.print(line)

    def on_log(self, level, message):
        if level == "debug" and not self.verbose:
            return
        style = {"error": "red", "warning": "yellow", "debug": "dim"}.get(level, "dim cyan")
        self.progress.console.print(f"  [{style}]» {message}[/]")


def print_profile(report: Report, limit: int = 8, sections: set[str] | None = None) -> None:
    """The merged subject profile: every finding across every entity, sorted into one dossier."""
    from panoptes.profile import build_profile
    p = build_profile(report, final=True)
    h = p.headline
    head = " · ".join(x for x in (h.get("place"), h.get("time_zone")) if x)
    console.print(Panel(f"[bold yellow]{h.get('name') or 'Unknown subject'}[/]" + (f"\n{head}" if head else "")
                        + f"\n[dim]{h.get('accounts', 0)} accounts · {h.get('emails', 0)} emails · {h.get('phones', 0)} "
                        f"phones · {h.get('confirmed', 0)} confirmed facts"
                        + (f" · exposure {h['exposure']}" if h.get("exposure") else "") + "[/]",
                        title="[bold]◉ Profile[/]", title_align="left", border_style="yellow", expand=True))
    from panoptes.brief import brief_text, build_brief
    console.print(Panel(Text(brief_text(build_brief(p))), title="[bold]Brief[/]", title_align="left",
                        border_style="grey37", expand=True))
    status_style = {"given": "yellow", "confirmed": "green", "likely": "yellow", "possible": "dark_orange",
                    "unverified": "dim", "rejected": "red"}
    for sec in p.sections:
        if sections is not None and sec.key not in sections:
            continue
        if sec.key == "insights":
            continue                      # printed with severities by print_overview
        t = Table(title=f"[bold]{sec.title}[/] [dim]{sec.total}[/]", title_justify="left", expand=True,
                  border_style="grey37", show_header=False)
        t.add_column("Field", no_wrap=True, max_width=34)
        t.add_column("Value", ratio=3, overflow="fold")
        t.add_column("Sources", style="dim", ratio=1, overflow="fold")
        t.add_column("Conf", justify="right", no_wrap=True)
        items = sec.items[-limit:] if sec.key == "timeline" else sec.items[:limit]
        for it in items:
            t.add_row(it.label, it.value, ", ".join(sorted(it.sources - {"correlation"})),
                      Text(f"{it.confidence_label} {it.status}", style=status_style.get(it.status, "")))
        if sec.total > len(items):
            t.add_row("[dim]…[/]", f"[dim]{sec.total - len(items)} more - `panoptes cases profile <id> --all`[/]", "", "")
        console.print(t)


def print_overview(report: Report) -> None:
    """Insights with severities (the identity summary is part of print_profile)."""
    insights = sorted((f for f in report.findings.values() if f.category == "insight"),
                      key=lambda f: ["high", "medium", "low", "info"].index(f.data.get("severity", "info")))
    if insights:
        t = Table(title="[bold red]Insights[/]", title_justify="left", border_style="red", expand=True)
        t.add_column("Severity", no_wrap=True)
        t.add_column("Insight", style="bold", max_width=26)
        t.add_column("Detail", ratio=3, overflow="fold")
        t.add_column("About", style="dim", max_width=24, overflow="fold")
        for f in insights:
            sev = f.data.get("severity", "info")
            t.add_row(Text(sev.upper(), style=SEV_STYLE[sev]), f.title, f.value, str(f.target))
        console.print(t)


def print_summary(report: Report, show_all: bool) -> None:
    print_profile(report, limit=1000 if show_all else 8,
                  sections=None if show_all else {"identity", "contact", "places", "social", "gaming", "dev", "accounts",
                                                  "family", "associates", "work", "education", "legal", "travel",
                                                  "exposure", "activity", "timeline"})
    print_overview(report)
    print_breaches(report, 1000 if show_all else 60)
    for target, cats in report.by_entity().items():
        cats = {k: v for k, v in cats.items() if k not in ("summary", "insight")}
        if not cats:
            continue
        table = Table(title=f"[bold]{target}[/]", title_justify="left", expand=True, show_lines=False,
                      border_style="grey37", header_style="bold yellow")
        table.add_column("Category", style="dim", no_wrap=True)
        table.add_column("Title", no_wrap=True, max_width=34)
        table.add_column("Value", overflow="fold", ratio=3)
        table.add_column("Sources", style="dim", ratio=1)
        table.add_column("Conf", justify="right", no_wrap=True)
        for cat in sorted(cats, key=category_rank):
            items = cats[cat]
            limit = len(items) if show_all or cat not in QUIET_STREAM else 40
            for f in items[:limit]:
                conf = int(f.confidence * 100)
                cstyle = "green" if conf >= 80 else "yellow" if conf >= 60 else "red"
                table.add_row(Text(cat, style=CATEGORY_STYLE.get(cat, "")), f.title, display(f),
                              ", ".join(sorted(f.sources)), Text(f.confidence_label, style="dim" if f.is_check else cstyle))
            if len(items) > limit:
                table.add_row("", f"[dim]… {len(items) - limit} more[/]", "[dim]use --all or export a report[/]", "", "")
        console.print(table)
    elapsed = (report.finished or report.started) - report.started
    counts = {}
    for f in report.findings.values():
        counts[f.category] = counts.get(f.category, 0) + 1
    breakdown = " · ".join(f"{n} {c}" for c, n in sorted(counts.items(), key=lambda kv: category_rank(kv[0])))
    checks = sum(f.is_check for f in report.findings.values())
    console.print(Panel(f"[bold]{len(report.findings) - checks}[/] findings and [bold]{checks}[/] places to check across [bold]{len(report.entities)}[/] "
                        f"entities in {elapsed:.1f}s\n[dim]{breakdown}[/]", border_style="yellow", expand=False))


def print_breaches(report: Report, limit: int = 60) -> None:
    """What leaked, where and when - one line per breach, worst first."""
    from panoptes.breachintel import listed, rows
    found = rows(report)              # unverified ones too: the Certainty column says so
    if not found:
        return
    t = Table(title=f"[bold red]Breaches & exposure[/] [dim]{len(found)}[/]", title_justify="left", border_style="red",
              expand=True)
    t.add_column("Certainty", no_wrap=True)
    t.add_column("Where", ratio=2, overflow="fold")
    t.add_column("When", no_wrap=True)
    t.add_column("What leaked", ratio=4, overflow="fold")
    t.add_column("About", style="dim", ratio=1, overflow="fold")
    color = {"confirmed": "bold red", "likely": "dark_orange", "possible": "yellow"}
    for r in found[:limit]:
        what = [listed(r["confirmed"], r["passwords"])] if r["confirmed"] else []
        if r["likely"]:
            what.append(("also likely " if what else "") + listed(r["likely"], r["passwords"]))
        if not what and r["possible"]:
            what.append("may include " + listed(r["possible"], r["passwords"]))
        where = r["where"] if r["title"] == "Possible exposure" or r["where"] else f"{r['title']}: {r['breach']}"
        t.add_row(Text(r["certainty"] + (", unverified lead" if r["doubtful"] else ""), style=color.get(r["certainty"], "dim")), where, r["when"],
                  "; ".join(what) or r["note"] or "not documented", r["target"])
    if len(found) > limit:
        t.add_row("", f"[dim]… {len(found) - limit} more in the exported report[/]", "", "", "")
    console.print(t)


def _split(value: Optional[str]) -> Optional[set[str]]:
    return {v.strip() for v in value.split(",") if v.strip()} if value else None


@app.command()
def search(
    targets: Optional[List[str]] = typer.Argument(None, help="Username, email, phone, domain, IP, URL, wallet, VIN, CVE, AS number, file hash or \"Full Name\" (add --exact for that name only). Several allowed."),
    file: Optional[Path] = typer.Option(None, "--file", "-f", help="Read targets from a text file, one per line (# starts a comment)"),
    type: str = typer.Option("auto", "--type", "-t", help=f"Force target type: auto, all, {', '.join(KINDS)}"),
    depth: int = typer.Option(1, "--depth", "-d", min=0, max=4, help="Pivot hops to follow (0 = target only)"),
    scope: str = typer.Option("standard", "--scope", "-s", help="Username site scope: quick | standard | full"),
    nsfw: bool = typer.Option(True, "--nsfw/--no-nsfw", help="Adult sites in username search (included by default)"),
    no_verify: bool = typer.Option(False, "--no-verify", help="Skip false-positive re-check of account hits (faster)"),
    disputed: bool = typer.Option(False, "--disputed", help="Also report account hits where databases disagree 50/50"),
    only: Optional[str] = typer.Option(None, "--only", help="Comma-separated sources to run exclusively"),
    skip: Optional[str] = typer.Option(None, "--skip", help="Comma-separated sources to skip"),
    pivot: Optional[str] = typer.Option(None, "--pivot", help="Entity kinds to pivot into (default: username,email,domain,ip,phone)"),
    output: List[Path] = typer.Option([], "--output", "-o", help="Write report (.html, .md, .json, .csv, .graphml, .stix.json). Repeatable."),
    passive: bool = typer.Option(False, "--passive", help="No active DNS (brute force, zone transfer, lookalike resolution)"),
    perms: bool = typer.Option(False, "--name-perms", help="Turn full names into candidate usernames and search them"),
    no_save: bool = typer.Option(False, "--no-save", help="Don't save this search as a case"),
    case: Optional[str] = typer.Option(None, "--case", help="Case name to save under"),
    exact: bool = typer.Option(False, "--exact", "-x", help='Names exactly as typed: nobody with another name in between. The same as typing the name in quotation marks in the app'),
    leave_out: List[str] = typer.Option([], "--leave-out", "-L", help='Leave out results that name this (a username, a name, a site). Repeatable. The same as typing -"term" with a target'),
    no_coop: bool = typer.Option(False, "--no-coop", help="Don't let sources cross-verify each other with shared facts"),
    no_faces: bool = typer.Option(False, "--no-faces", help="Skip local face detection/matching"),
    no_reverse: bool = typer.Option(False, "--no-reverse-image", help="Skip automated reverse image search (it uploads local photos to Yandex)"),
    no_alts: bool = typer.Option(False, "--no-alts", help="Skip the alternate-account finder"),
    no_discovery: bool = typer.Option(False, "--no-discovery", help="Don't learn/check new sites from profile links"),
    no_darkweb: bool = typer.Option(False, "--no-darkweb", help="Skip dark-web index lookups"),
    no_websearch: bool = typer.Option(False, "--no-websearch", help="Skip search engines, news and public records"),
    profile: str = typer.Option("balanced", "--profile", "-P", help="Resources: feather | light | balanced | heavy | ultra. Same checks and results, different speed (feather: barely noticeable; ultra: as fast as possible)"),
    max_time: float = typer.Option(0, "--time", help=TIME_HELP),
    timeout: float = typer.Option(15.0, "--timeout", help="Per-request timeout in seconds"),
    concurrency: int = typer.Option(50, "--concurrency", "-c", min=1, max=500, help="Parallel HTTP requests"),
    show_all: bool = typer.Option(False, "--all", "-a", help="Show every finding in the summary"),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Don't stream findings; just print the summary"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Show per-source status and debug messages"),
):
    """Investigate one or more targets across every relevant source."""
    targets = list(targets or [])
    if file:
        try:
            lines = file.read_text(encoding="utf-8-sig").splitlines()
        except (OSError, UnicodeDecodeError) as exc:
            raise typer.BadParameter(f"can't read {file}: {exc}")
        from panoptes.morsel import is_headers
        if is_headers("\n".join(lines)):
            targets.append("\n".join(lines))         # a saved email's headers: one target, read as a whole
        else:
            targets += [x.strip() for x in lines if x.strip() and not x.strip().startswith("#")]
    if not targets:
        raise typer.BadParameter("give at least one target, or a --file of them")
    if scope not in ("quick", "standard", "full"):
        raise typer.BadParameter("scope must be quick, standard or full")
    from panoptes.exclude import split as minus_terms
    minus = list(leave_out)
    split_targets = []
    for t in targets:
        rest, terms = minus_terms(t) if "\n" not in t else (t, [])
        minus += terms
        if rest:
            split_targets.append(rest)
    targets = split_targets
    if not targets:
        raise typer.BadParameter("give at least one target to search besides what is left out")
    try:
        from panoptes.detect import parse_all
        entities = [e for t in targets for e in (parse_all(t) if type == "all" else [parse_target(t, type)])]
        from panoptes.morsel import expand
        entities = expand(entities)            # a description's exact identifiers are searched as typed
        if exact:
            entities = [Entity("name", e.value, exact=True) if e.kind == "name" else e for e in entities]
    except ValueError as exc:
        raise typer.BadParameter(str(exc))
    options = SearchOptions(depth=depth, scope=scope, nsfw=nsfw, verify=not no_verify, include_disputed=disputed, timeout=timeout,
                            concurrency=concurrency, include=_split(only), exclude=_split(skip) or set(),
                            active_dns=not passive, name_permutations=perms, cooperative=not no_coop, faces=not no_faces,
                            reverse_image=not no_reverse, alt_accounts=not no_alts, discover_sites=not no_discovery,
                            darkweb=not no_darkweb, websearch=not no_websearch, leave_out=list(dict.fromkeys(minus)))
    from panoptes.sources.base import PROFILES, apply_profile
    if profile not in PROFILES:
        raise typer.BadParameter(f"profile must be one of: {', '.join(PROFILES)}")
    apply_profile(options, profile)
    options.time_limit = limit_seconds(max_time)
    if pivot:
        options.pivot_kinds = _split(pivot)
    run_search(entities, options, output, show_all, quiet, verbose, save=not no_save, meta={"case": case} if case else {})


def run_search(entities, options, output, show_all, quiet, verbose, save=True, meta=None, resume=None):
    console.print(BANNER.format(v=__version__))

    progress = Progress(SpinnerColumn(style="yellow"), TextColumn("{task.description}"), BarColumn(bar_width=30),
                        MofNCompleteColumn(), TimeElapsedColumn(), console=console, transient=True)
    engine = Engine(Config.load(), options, CLIEvents(progress, verbose, quiet))
    engine.autosave = save        # without it nothing about the search stays behind
    if resume:
        engine.case_id = resume[0]
    interrupted = False
    with progress:
        try:
            asyncio.run(engine.run(entities, report=resume[1] if resume else None, resume=bool(resume)))
        except KeyboardInterrupt:
            interrupted = True
    report = engine.report
    if report is None:
        raise typer.Exit(1)
    report.meta.update(meta or {})
    if interrupted:
        console.print("[yellow]Interrupted - showing partial results.[/]")
        report.finished = report.finished or dt.datetime.now().timestamp()
    console.print()
    print_summary(report, show_all)
    for path in output:
        try:
            console.print(f"[green]Report written:[/] {export(report, path).resolve()}")
        except ValueError as exc:
            console.print(f"[red]{exc}[/]")
    if save and report.findings:
        cid = engine.save()
        if interrupted or "journal" in report.meta:
            console.print(f"[yellow]Continue later with[/] panoptes cases resume {cid}")
        console.print(f"[dim]Saved as case #{cid} - `panoptes cases show {cid}` / `panoptes cases export {cid} out.html`[/]")
    return report


@app.command()
def investigate(
    name: Optional[str] = typer.Option(None, "--name", help="Full name of the person / organisation"),
    username: List[str] = typer.Option([], "--username", "-u", help="Known username (repeatable)"),
    email: List[str] = typer.Option([], "--email", "-e", help="Known email (repeatable)"),
    phone: List[str] = typer.Option([], "--phone", "-p", help="Known phone number (repeatable)"),
    domain: List[str] = typer.Option([], "--domain", help="Website / domain (repeatable)"),
    ip: List[str] = typer.Option([], "--ip", help="IP address (repeatable)"),
    wallet: List[str] = typer.Option([], "--wallet", help="Crypto wallet address (repeatable)"),
    file: List[str] = typer.Option([], "--file", "-f", help="Image/document path or URL (repeatable)"),
    company: List[str] = typer.Option([], "--company", help="Company / organisation (repeatable)"),
    location: List[str] = typer.Option([], "--location", help="Place name or 'lat, lon' (repeatable)"),
    parcel: List[str] = typer.Option([], "--parcel", help="Icelandic land number (repeatable)"),
    licence: List[str] = typer.Option([], "--licence", "--license", help="Icelandic tourism or aviation licence (repeatable)"),
    onion: List[str] = typer.Option([], "--onion", help=".onion address (needs tor_proxy)"),
    vin: List[str] = typer.Option([], "--vin", help="Vehicle identification number (repeatable)"),
    plate: List[str] = typer.Option([], "--plate", help="Number plate, with the country if you know it: DK:AB12345 (repeatable)"),
    ship: List[str] = typer.Option([], "--ship", help="Boat or ship by name, number or call sign (repeatable)"),
    aircraft: List[str] = typer.Option([], "--aircraft", help="Aircraft registration or Mode S code (repeatable)"),
    flight: List[str] = typer.Option([], "--flight", help="Flight number (repeatable)"),
    link: List[str] = typer.Option([], "--link", help="Link to a post, page or invite (repeatable)"),
    tracker: List[str] = typer.Option([], "--tracker", help="Tracking or ad ID from a website: ca-pub-…, G-…, UA-… (repeatable)"),
    iban: List[str] = typer.Option([], "--iban", help="Bank account number (repeatable)"),
    id_number: List[str] = typer.Option([], "--id-number", help="National ID number, read on this computer only (repeatable)"),
    case: Optional[str] = typer.Option(None, "--case", help="Case name"),
    notes: str = typer.Option("", "--notes", help="Case notes / context"),
    leave_out: List[str] = typer.Option([], "--leave-out", "-L", help='Leave out results that name this (a username, a name, a site). Repeatable'),
    depth: int = typer.Option(2, "--depth", "-d", min=0, max=4, help="Pivot hops (default 2 for investigations)"),
    scope: str = typer.Option("full", "--scope", "-s", help="Username site scope (default full)"),
    nsfw: bool = typer.Option(True, "--nsfw/--no-nsfw"),
    passive: bool = typer.Option(False, "--passive", help="No active DNS techniques"),
    profile: str = typer.Option("balanced", "--profile", "-P", help="Resources: feather | light | balanced | heavy | ultra"),
    max_time: float = typer.Option(0, "--time", help=TIME_HELP),
    output: List[Path] = typer.Option([], "--output", "-o", help="Report files (.html .md .json .csv .graphml .stix.json)"),
    show_all: bool = typer.Option(False, "--all", "-a"),
    quiet: bool = typer.Option(False, "--quiet", "-q"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
):
    """Full investigation: everything you know about a subject, every capability, deep pivoting.

    Run with no options for an interactive form."""
    from rich.prompt import Prompt

    fields = {"name": [name] if name else [], "username": username, "email": email, "phone": phone,
              "domain": domain, "ip": ip, "crypto": wallet, "file": file, "company": company, "location": location,
              "onion": onion, "vin": vin, "plate": plate, "aircraft": aircraft, "flight": flight, "ship": ship,
              "parcel": parcel, "licence": licence, "link": link, "tracker": tracker, "iban": iban,
              "id-number": id_number}
    if not any(fields.values()):
        console.print(Panel("[bold yellow]◉ Full investigation[/]\nFill in whatever you know - leave blank to skip. "
                            "Separate multiple values with commas.", border_style="yellow"))
        case = Prompt.ask("Case name", default="Investigation") if case is None else case
        for key, label in (("name", "Full name"), ("username", "Usernames"), ("email", "Emails"), ("phone", "Phone numbers"),
                           ("domain", "Websites / domains"), ("ip", "IP addresses"), ("crypto", "Crypto wallets"),
                           ("file", "Images / documents (path or URL)"), ("company", "Companies / organisations"),
                           ("location", "Places or coordinates (separate with ;)"), ("onion", ".onion addresses"),
                           ("parcel", "Land numbers (Iceland)"), ("licence", "Tourism or aviation licences (Iceland)"),
                           ("plate", "Number plates"), ("aircraft", "Aircraft registrations"), ("flight", "Flight numbers"), ("ship", "Boats and ships"),
                           ("link", "Links to posts or pages"), ("tracker", "Tracking IDs (ca-pub-, G-, UA-)"),
                           ("iban", "Bank accounts (IBAN)"), ("id-number", "National ID numbers"),
                           ("clues", "Anything else you know, in your own words (town, school, hobbies, age...)")):
            raw = Prompt.ask(label, default="")
            if key in ("name", "clues"):
                fields[key] = [raw.strip()] if raw.strip() else []
            else:
                fields[key] = [v.strip() for v in raw.split(";" if key == "location" else ",") if v.strip()]
        notes = notes or Prompt.ask("Notes / context", default="")
    from panoptes.morsel import expand
    entities = expand([parse_target(v, kind) for kind, values in fields.items() for v in values])
    if not entities:
        console.print("[red]Nothing to investigate.[/]")
        raise typer.Exit(1)
    options = investigation_options(depth, scope, nsfw, passive, bool(fields["name"]))
    options.leave_out = list(dict.fromkeys(leave_out))
    from panoptes.sources.base import PROFILES, apply_profile
    if profile not in PROFILES:
        raise typer.BadParameter(f"profile must be one of: {', '.join(PROFILES)}")
    apply_profile(options, profile)
    options.time_limit = limit_seconds(max_time)
    if not output:
        slug = re.sub(r"[^A-Za-z0-9_-]+", "_", case or entities[0].value)[:60]
        output = [Path("reports") / f"{slug}_{dt.datetime.now():%Y%m%d_%H%M}.html"]
    run_search(entities, options, output, show_all, quiet, verbose, save=True,
               meta={"case": case or "Investigation", "notes": notes, "form": {k: v for k, v in fields.items() if v}})


@app.command("history")
def history_cmd(query: Optional[str] = typer.Argument(None, help="Open this entry: 'Jane Testman', or 'Jane Testman + +354...'"),
                limit: int = typer.Option(30, "--limit", "-n"),
                linked_to: Optional[str] = typer.Option(None, "--linked-to", help="What ties the query to this other entry"),
                show_all: bool = typer.Option(False, "--all", "-a", help="Every item in every section")):
    """Earlier searches, united by what was searched for."""
    from panoptes import history
    if not query:
        for title, entries in zip(("Individual", "Combined"), history.entries()):
            if not entries:
                continue
            t = Table(title=title, border_style="grey37", header_style="bold yellow")
            for col in ("Searched for", "Kind", "Searches", "Last"):
                t.add_column(col, overflow="fold")
            for e in entries[:limit]:
                t.add_row(e.label, e.kinds, ", ".join(f"#{c['id']}" for c in e.cases[:12]), history.when(e.last))
            console.print(t)
        return
    found = [history.find(q) for q in ([query, linked_to] if linked_to else [query])]
    for q, e in zip((query, linked_to), found):
        if e is None:
            console.print(f"[red]Nothing searched as {q}[/]")
            raise typer.Exit(1)
    reports = [history.united(e) for e in found]
    if linked_to:
        from rich.markdown import Markdown
        console.print(Markdown(history.links_text(found[0], found[1], history.links(*reports))))
        return
    print_profile(reports[0], limit=100000 if show_all else 15)


cases_app = typer.Typer(help="Saved investigations (every search is saved automatically).", no_args_is_help=True)
app.add_typer(cases_app, name="cases")


@cases_app.command("list")
def cases_list(limit: int = typer.Option(30, "--limit", "-n")):
    """List saved cases."""
    from panoptes.storage import list_cases
    t = Table(border_style="grey37", header_style="bold yellow")
    for col in ("ID", "Case", "Targets", "Findings", "Date"):
        t.add_column(col, overflow="fold")
    for c in list_cases(limit):
        t.add_row(str(c["id"]), c["name"] + (" (unfinished)" if c["open"] else ""), ", ".join(c["targets"])[:80], str(c["findings"]),
                  dt.datetime.fromtimestamp(c["created"]).strftime("%Y-%m-%d %H:%M"))
    console.print(t)


@cases_app.command("show")
def cases_show(case_id: int, show_all: bool = typer.Option(False, "--all", "-a")):
    """Print a saved case."""
    from panoptes.storage import load_case
    report = load_case(case_id)
    if not report:
        console.print(f"[red]No case #{case_id}[/]")
        raise typer.Exit(1)
    print_summary(report, show_all)


@cases_app.command("profile")
def cases_profile(case_id: int, show_all: bool = typer.Option(False, "--all", "-a", help="Every item in every section"),
                  as_json: bool = typer.Option(False, "--json", help="Print the profile as JSON")):
    """Print the merged subject profile of a saved case."""
    from panoptes.storage import load_case
    report = load_case(case_id)
    if not report:
        console.print(f"[red]No case #{case_id}[/]")
        raise typer.Exit(1)
    if as_json:
        import json
        from panoptes.profile import build_profile
        print(json.dumps(build_profile(report, final=True).to_dict(), indent=2, ensure_ascii=False, default=str))
        return
    print_profile(report, limit=100000 if show_all else 15)


@cases_app.command("export")
def cases_export(case_id: int, path: Path):
    """Export a saved case (.html .md .json .csv .graphml .stix.json)."""
    from panoptes.storage import load_case
    report = load_case(case_id)
    if not report:
        console.print(f"[red]No case #{case_id}[/]")
        raise typer.Exit(1)
    console.print(f"[green]Written:[/] {export(report, path).resolve()}")


@cases_app.command("delete")
def cases_delete(case_id: int):
    """Delete a saved case."""
    from panoptes.storage import delete_case
    console.print("[green]Deleted[/]" if delete_case(case_id) else f"[red]No case #{case_id}[/]")


def _load_or_exit(case_id: int) -> Report:
    from panoptes.storage import load_case
    report = load_case(case_id)
    if not report:
        console.print(f"[red]No case #{case_id}[/]")
        raise typer.Exit(1)
    return report


def _show_diff(old: Report, new: Report, output: Optional[Path]) -> bool:
    from rich.markdown import Markdown
    from panoptes.compare import compare, to_markdown
    diff = compare(old, new)
    text = to_markdown(diff)
    console.print(Markdown(text))
    if output:
        output.write_text(text, encoding="utf-8")
        console.print(f"[green]Written:[/] {output.resolve()}")
    return not diff.empty


@cases_app.command("diff")
def cases_diff(old: int, new: int, output: Optional[Path] = typer.Option(None, "--output", "-o", help="Also write it to a .md file")):
    """What is new, changed or gone between two saved cases."""
    _show_diff(_load_or_exit(old), _load_or_exit(new), output)


@cases_app.command("breaches")
def cases_breaches(case_id: int):
    """What leaked, where and when, for a saved case."""
    print_breaches(_load_or_exit(case_id), 1000)


@cases_app.command("recheck")
def cases_recheck(case_id: int, depth: int = typer.Option(1, "--depth", "-d", min=0, max=4),
                  scope: str = typer.Option("standard", "--scope", "-s", help="quick | standard | full"),
                  only: Optional[str] = typer.Option(None, "--only", help="Comma-separated sources to run exclusively"),
                  profile: str = typer.Option("balanced", "--profile", "-P"),
                  output: Optional[Path] = typer.Option(None, "--output", "-o", help="Also write the changes to a .md file")):
    """Search a saved case's targets again and show only what changed (exit code 3 when something did).

    Run it from Task Scheduler or cron to watch a subject."""
    from panoptes.sources.base import PROFILES, apply_profile
    if scope not in ("quick", "standard", "full"):
        raise typer.BadParameter("scope must be quick, standard or full")
    if profile not in PROFILES:
        raise typer.BadParameter(f"profile must be one of: {', '.join(PROFILES)}")
    old = _load_or_exit(case_id)
    # a recheck asks again: pages from the last day would hide the changes it looks for
    options = apply_profile(SearchOptions(depth=depth, scope=scope, include=_split(only), cache="refresh"), profile)
    engine = Engine(Config.load(), options)
    engine.autosave = True
    with console.status(f"Searching {', '.join(t.value for t in old.targets)} again…"):
        new = asyncio.run(engine.run(list(old.targets)))
    new.meta.update({k: v for k, v in old.meta.items() if k in ("case", "notes", "form")})
    cid = engine.save()
    changed = _show_diff(old, new, output)
    console.print(f"[dim]Saved as case #{cid}[/]")
    if changed:
        raise typer.Exit(3)


BREACH_SOURCES = {"xposedornot", "hibp", "leakcheck", "hudsonrock", "comb", "site-breaches", "ransomware", "dehashed",
                  "snusbase", "leakcheck-pro", "intelx"}


@app.command()
def breach(target: str = typer.Argument(..., help="An email, username, domain, or the name of a breach or company"),
           save: bool = typer.Option(False, "--save", help="Save the result as a case")):
    """What leaked, where and when: for an email, username or domain, or about one breach by name."""
    from rich.markup import escape
    from panoptes.breachintel import fold, listed, people, ready, when_text
    from panoptes.sources.base import Context
    async def load():
        cfg, opts = Config.load(), SearchOptions()
        async with make_client(cfg, opts) as client:
            return await ready(Context(client, cfg, opts, Events()))
    entity = parse_target(target)
    found = []
    if entity.kind in ("username", "name", "company"):       # also how a breach or service is named
        with console.status("Loading the breach catalogue…"):
            found = asyncio.run(load()).search(target)
        for b in found[:12]:
            console.print(Panel(
                f"[bold]{escape(b['title'])}[/]" + (f" ({b['domain']})" if b["domain"] else "")
                + f" · {when_text(b['date']) or 'date unknown'}"
                + (f" · {people(b['records'])} accounts" if people(b["records"]) else "")
                + f"\n[red]Leaked:[/] {escape(listed(b['types'], b['passwords'], 60))}\n[dim]{escape(b['about'][:700])}[/]"
                + f"\n[dim]{b['url']}[/]", border_style="red", expand=True))
        if len(found) > 12:
            console.print(f"[dim]… {len(found) - 12} more match; be more specific[/]")
    if found and fold(found[0]["title"]) == fold(target):
        return
    if entity.kind not in ("email", "username", "domain", "phone", "company"):
        if not found:
            console.print(f"No documented breach matches '{target}'.")
        return
    with console.status("Checking breach databases…"):
        report = asyncio.run(Engine(Config.load(), SearchOptions(depth=0, include=BREACH_SOURCES)).run([entity]))
    print_breaches(report, 1000)
    print_overview(report)
    if report.errors:
        console.print(f"[yellow]Some sources failed:[/] {'; '.join(report.errors)}")
    if not any(f.category == "breach" for f in report.findings.values()):
        console.print("No breach found in the databases that answered. That isn't proof there was none.")
    if save:
        from panoptes.storage import save_case
        console.print(f"[dim]Saved as case #{save_case(report)}[/]")


@app.command()
def password():
    """Check whether a password is in known breaches. It never leaves this computer: only the first 5 characters of its
    SHA-1 are sent (Pwned Passwords, k-anonymity), and nothing is saved."""
    import getpass
    import hashlib
    import httpx
    pw = getpass.getpass("Password (not shown, not saved): ")
    if not pw:
        raise typer.Exit(1)
    digest = hashlib.sha1(pw.encode("utf-8")).hexdigest().upper()
    del pw
    try:
        r = httpx.get(f"https://api.pwnedpasswords.com/range/{digest[:5]}", headers={"Add-Padding": "true"}, timeout=20,
                      proxy=Config.load().get("proxy") or None)
        r.raise_for_status()
    except httpx.HTTPError as exc:
        console.print(f"[red]Couldn't check ({exc.__class__.__name__}).[/]")
        raise typer.Exit(1)
    n = next((int(c) for s, _, c in (x.strip().partition(":") for x in r.text.splitlines()) if s == digest[5:]), 0)
    if n:
        console.print(f"[bold red]Seen {n:,} times in breaches.[/] Stop using it everywhere it is used.")
    else:
        console.print("[green]Not in the Pwned Passwords list.[/] That doesn't make a short or guessable one safe.")


@app.command("sources")
def list_sources(check: bool = typer.Option(False, "--check", help="Ask every source about a public test target and "
                                                                    "report which work, find nothing or fail"),
                 everything: bool = typer.Option(False, "--all", help="With --check: include the sources that check "
                                                                       "thousands of sites"),
                 only: Optional[str] = typer.Option(None, "--only", help="With --check: comma-separated sources")):
    """List every data source, what it searches, and whether it's ready."""
    if check:
        import asyncio
        from panoptes.health import check as run_check
        colours = {"working": "green", "empty": "yellow", "busy": "yellow", "failed": "red", "slow": "dark_orange",
                   "not set up": "grey50", "skipped": "grey50"}
        with console.status("Asking every source about a public test target…"):
            results = asyncio.run(run_check(_split(only), everything))
        t = Table(border_style="grey37", header_style="bold yellow")
        for col in ("Source", "Asked about", "Status", "Findings", "Seconds", "Note"):
            t.add_column(col, overflow="fold")
        for h in results:
            t.add_row(h.source, h.kind, f"[{colours.get(h.status, 'white')}]{h.status}[/]", str(h.findings),
                      str(h.seconds), h.note)
        console.print(t)
        counts = {}
        for h in results:
            counts[h.status] = counts.get(h.status, 0) + 1
        console.print(" · ".join(f"{n} {k}" for k, n in sorted(counts.items())))
        return
    cfg = Config.load()
    table = Table(border_style="grey37", header_style="bold yellow")
    for col in ("Source", "Targets", "Status", "Description"):
        table.add_column(col, overflow="fold")
    for s in SOURCES:
        ok, why = s.available(cfg)
        table.add_row(s.name, ", ".join(s.kinds), "[green]ready[/]" if ok else f"[yellow]{why}[/]", s.description)
    console.print(table)


@app.command()
def update(force: bool = typer.Option(True, help="Re-download even if the cache is fresh")):
    """Download the latest Sherlock / WhatsMyName / Maigret site databases and rebuild the catalog."""
    async def go():
        async with make_client(Config.load(), SearchOptions()) as client:
            return await sitedb.update_databases(client, force=force, log=lambda m: console.print(f"  {m}"))
    with console.status("Updating site databases…"):
        counts = asyncio.run(go())
    table = Table(title="Raw databases", border_style="grey37", header_style="bold yellow")
    table.add_column("Database"); table.add_column("Sites", justify="right"); table.add_column("Age")
    for db, n in counts.items():
        age = sitedb.cache_age(db)
        table.add_row(db, str(n), f"{age / 3600:.1f}h" if age is not None else "missing")
    console.print(table)
    with console.status("Merging catalog…"):
        stats = sitedb.catalog_stats()
    table = Table(title="Merged Panoptes catalog", border_style="grey37", header_style="bold yellow")
    for col in ("Scope", "Unique sites", "In 2+ databases", "Detection rules"):
        table.add_column(col, justify="right")
    for scope, s in stats.items():
        table.add_row(scope, str(s["sites"]), str(s["multi_source"]), str(s["rules"]))
    console.print(table)


login_app = typer.Typer(help="Site logins (browser sessions) for sites that block anonymous lookups.", no_args_is_help=True)
app.add_typer(login_app, name="login")


@login_app.command("add")
def login_add(site: str = typer.Argument(..., help="e.g. facebook.com"),
              cookie: str = typer.Argument(..., help="the Cookie header copied from your browser's DevTools")):
    """Save a session: log in with a burner account, copy the Cookie request header from DevTools > Network."""
    from panoptes import sessions
    data = dict(sessions.load())
    data[site] = cookie
    sessions.save(data)
    console.print(f"[green]Saved session for[/] {site} - checks on that site now run logged in")


@login_app.command("list")
def login_list():
    """Show sites with saved sessions."""
    from panoptes import sessions
    for site, cookie in sorted(sessions.load().items()):
        console.print(f"  {site}  [dim]({len(cookie)} characters)[/]")


@login_app.command("remove")
def login_remove(site: str):
    """Forget a site's session."""
    from panoptes import sessions
    data = dict(sessions.load())
    data.pop(site.lower().removeprefix("www."), None)
    sessions.save(data)
    console.print(f"[green]Removed[/] {site}")


components_app = typer.Typer(help="Optional add-ons: the Panoptes browser and GeoCLIP photo geolocation.",
                             no_args_is_help=True)
app.add_typer(components_app, name="components")


@components_app.command("list")
def components_list():
    """Show each component, whether it's installed and how much disk it uses."""
    from panoptes import components
    table = Table(border_style="grey37")
    for col in ("Component", "Name", "Status", "Size"):
        table.add_column(col)
    for key, comp in components.COMPONENTS.items():
        st = comp.status()
        size = (f"{components.human(st.on_disk)} on disk" + (f" (compressed from {components.human(st.size)})"
                                                              if st.compressed else "")) if st.installed else comp.size_hint
        table.add_row(key, comp.title, f"[green]installed {st.version}[/]" if st.installed else "[dim]not installed[/]",
                      size)
    console.print(table)


@components_app.command("install")
def components_install(name: str = typer.Argument(..., help="browser | geoclip | gpu | tor | exiftool")):
    """Download and set up a component (kept compressed on disk)."""
    import threading
    from panoptes import components
    if name not in components.COMPONENTS:
        raise typer.BadParameter(f"choose one of: {', '.join(components.COMPONENTS)}")
    last = [""]

    def progress(frac, msg):
        line = (f"{frac * 100:5.1f}% " if frac is not None else "") + msg
        if line != last[0]:
            last[0] = line
            console.print(f"[dim]{line}[/]")
    try:
        components.get(name).install(progress, threading.Event())
    except KeyboardInterrupt:
        console.print("[yellow]Cancelled[/]")
        raise typer.Exit(1)
    st = components.get(name).status()
    console.print(f"[green]Installed[/] {name}: {components.human(st.on_disk)} on disk")


@components_app.command("remove")
def components_remove(name: str = typer.Argument(..., help="browser | geoclip | gpu | tor | exiftool")):
    """Delete a component from this computer."""
    from panoptes import components
    if name not in components.COMPONENTS:
        raise typer.BadParameter(f"choose one of: {', '.join(components.COMPONENTS)}")
    components.get(name).remove()
    console.print(f"[green]Removed[/] {name}" if not components.get(name).installed() else
                  f"[yellow]Couldn't remove everything[/] - close anything using {name} and try again")


@config_app.command("show")
def config_show():
    """Show configured keys (values masked)."""
    cfg = Config.load()
    from panoptes.config import KEY_GROUPS, SECRET_KEYS
    for group, keys in KEY_GROUPS.items():
        table = Table(title=f"{group}  [dim]({CONFIG_FILE})[/]", title_justify="left", border_style="grey37",
                      header_style="bold yellow", expand=True)
        table.add_column("Key", no_wrap=True); table.add_column("Value", no_wrap=True)
        table.add_column("Purpose / how to get it", style="dim", ratio=1)
        for key, (desc, how) in keys.items():
            v = cfg.get(key)
            shown = "[dim]not set[/]" if not v else (v[:4] + "…" + v[-2:] if key in SECRET_KEYS else v)
            table.add_row(key, shown, f"{desc}\n[italic]{how}[/]")
        console.print(table)


@config_app.command("set")
def config_set(key: str, value: str):
    """Set a config value, e.g. `panoptes config set hibp_api_key XXXX`."""
    if key not in KNOWN_KEYS:
        console.print(f"[yellow]Note:[/] '{key}' isn't a known key ({', '.join(KNOWN_KEYS)})")
    cfg = Config.load()
    cfg.set(key, value)
    cfg.save()
    console.print(f"[green]Saved[/] {key}")


@config_app.command("unset")
def config_unset(key: str):
    """Remove a config value."""
    cfg = Config.load()
    cfg.set(key, None)
    cfg.save()
    console.print(f"[green]Removed[/] {key}")


@cases_app.command("resume")
def cases_resume(case_id: int, max_time: float = typer.Option(0, "--time", help=TIME_HELP),
                 show_all: bool = typer.Option(False, "--all", "-a"),
                 quiet: bool = typer.Option(False, "--quiet", "-q"), verbose: bool = typer.Option(False, "--verbose", "-v")):
    """Continue a search that was stopped or interrupted: only what hadn't finished is asked."""
    from panoptes.sources.base import options_from
    report = _load_or_exit(case_id)
    if "journal" not in report.meta:
        console.print("That search is complete. `panoptes cases recheck` searches it again.")
        raise typer.Exit(1)
    options = options_from(report.meta["journal"].get("options"))
    options.time_limit = limit_seconds(max_time)
    run_search(list(report.targets), options, [], show_all, quiet, verbose,
               resume=(case_id, report))


@cases_app.command("evidence")
def cases_evidence(case_id: int, output: Optional[Path] = typer.Option(None, "--export", "-o",
                                                                       help="Write the captured pages to a .zip")):
    """The pages a case's findings were read from: when, their SHA-256, and whether the stored copy is intact."""
    from panoptes.storage import get_blob, verify_captures
    rows = verify_captures(_load_or_exit(case_id))
    t = Table(border_style="grey37", header_style="bold yellow", expand=True)
    for col in ("Finding", "Fetched", "Page", "SHA-256", "Copy"):
        t.add_column(col, overflow="fold")
    for r in rows:
        t.add_row(Text(r["finding"]), dt.datetime.fromtimestamp(r["fetched"]).strftime("%Y-%m-%d %H:%M:%S"), Text(r["url"]),
                  r["sha256"], Text(r["state"], style="green" if r["state"] == "ok" else "bold red"))
    console.print(t if rows else "No captured pages in this case.")
    if output and rows:
        import json
        import zipfile
        with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as z:
            for sha in sorted({r["sha256"] for r in rows if r["state"] == "ok"}):
                z.writestr(f"pages/{sha}.bin", get_blob(sha))      # not .html: a saved page could run scripts when opened
            z.writestr("manifest.json", json.dumps(rows, indent=2, ensure_ascii=False))
        console.print(f"[green]Written:[/] {output.resolve()}")
    if any(r["state"] != "ok" for r in rows):
        raise typer.Exit(4)


memory_app = typer.Typer(help="What Panoptes remembers on this computer.", no_args_is_help=True)
app.add_typer(memory_app, name="memory")


@memory_app.command("show")
def memory_show():
    """How much is stored, and where."""
    from panoptes import storage
    from panoptes.webcache import WebCache
    s = storage.stats()
    cache = WebCache(Config.load())
    pages, size = cache.db.execute("SELECT COUNT(*), COALESCE(SUM(size), 0) FROM pages").fetchone()
    cache.close()
    console.print(f"{s['cases']} cases ({s['open']} unfinished), {s['findings']} findings, {s['identifiers']} identifiers, "
                  f"{s['blobs']} captured pages: {s['bytes'] / 1e6:.1f} MB in {storage.DB}")
    console.print(f"{pages} recently fetched pages: {size / 1e6:.1f} MB")


@memory_app.command("find")
def memory_find(value: str, kind: Optional[str] = typer.Option(None, "--kind", "-k",
                                                               help="e.g. username, email, phone, page, name")):
    """Which of your cases an identifier appears in."""
    from panoptes import storage
    from panoptes.detect import detect_kind
    if kind is None:
        kind = "page" if value.startswith("http") else detect_kind(value)
    rows = storage.find(kind, value)
    for r in rows:
        console.print(Text(f"case #{r['case']} {r['role']}: {r['value']} - {r['name']}"))
    if not rows:
        console.print(Text(f"No case has the {kind} {value}"))
        raise typer.Exit(1)


@memory_app.command("clear-cache")
def memory_clear():
    """Forget the recently fetched pages (cases and captures stay)."""
    from panoptes.webcache import WebCache
    cache = WebCache(Config.load())
    n = cache.clear()
    cache.close()
    console.print(f"[green]{n} page(s) forgotten[/]")


@cases_app.command("people")
def cases_people(case_id: int, answer_: Optional[str] = typer.Option(None, "--answer", help="NUMBER=yes | NUMBER=no | NUMBER=clear"),
                 as_json: bool = typer.Option(False, "--json")):
    """The people a case's pages belong to, how likely each is the subject and why. --answer 2=no says who it isn't."""
    import json
    from panoptes.identity import answer, resolve
    from panoptes.storage import update_case
    report = _load_or_exit(case_id)
    who = resolve(report)
    if answer_:
        m = re.fullmatch(r"(\d+)=(yes|no|clear)", answer_.strip().lower())
        if not m or not 1 <= int(m.group(1)) <= len(who.people):
            raise typer.BadParameter("use a number from the list, e.g. 2=no")
        answer(report, who.people[int(m.group(1)) - 1], {"yes": "right", "no": "wrong", "clear": None}[m.group(2)])
        update_case(case_id, report)
        who = resolve(report)
    if as_json:
        print(json.dumps([p.to_dict() for p in who.people], indent=2, ensure_ascii=False))
        return
    t = Table(border_style="grey37", header_style="bold yellow", expand=True)
    for col in ("#", "Subject?", "Who", "Pages", "Why"):
        t.add_column(col, overflow="fold")
    for i, p in enumerate(who.people, 1):
        t.add_row(str(i), f"{p.probability:.0%}", Text(p.summary), Text("\n".join(f"{x.title}: {x.url}" for x in p.pages)),
                  Text("; ".join(p.why)))
    console.print(t)
    if who.blank:
        console.print(f"[dim]{len(who.blank)} more page(s) say nothing about their owner[/]")
    q = who.question()
    if q:
        console.print(f"[bold yellow]Is this them?[/] ", Text(q.summary), f"  --answer {who.people.index(q) + 1}=yes|no")


@cases_app.command("brief")
def cases_brief(case_id: int):
    """One page: who this most likely is and how sure, how we know, who else it could be, and what's missing."""
    from panoptes.brief import brief_text, build_brief
    from panoptes.profile import build_profile
    console.print(Text(brief_text(build_brief(build_profile(_load_or_exit(case_id), final=True)))))


@cases_app.command("ask")
def cases_ask(case_id: int, question: str = typer.Argument(help='e.g. "where do they work?", "born?", "accounts in 2019"'),
              limit: int = typer.Option(10, "--limit", "-n")):
    """Answer a question from a case's findings, most certain first, each with its source. Nothing is looked up."""
    from panoptes.ask import ask
    from panoptes.profile import build_profile
    console.print(Text(ask(build_profile(_load_or_exit(case_id), final=True), question).text(limit)))


@cases_app.command("replay")
def cases_replay(case_id: int, per_step: int = typer.Option(3, "--per-step", "-n", help="Findings shown per identifier")):
    """How the case unfolded: each identifier in the order it was reached, what led there, and what it found when."""
    from panoptes.replay import replay_text
    console.print(Text(replay_text(_load_or_exit(case_id), per_step)))


@cases_app.command("verdict")
def cases_verdict(case_id: int, value: str = typer.Argument(help="The finding's value, as shown"),
                  verdict: str = typer.Argument(help="right | wrong | clear")):
    """Say whether a finding is right about the subject. It stays listed; `panoptes calibration` measures your verdicts."""
    from panoptes.calibration import mark
    from panoptes.profile import data_facts
    from panoptes.storage import update_case
    if verdict not in ("right", "wrong", "clear"):
        raise typer.BadParameter("verdict must be right, wrong or clear")
    report = _load_or_exit(case_id)
    everything = list(report.findings.values())
    everything += [x for f in everything for x in data_facts(f)]
    hits = [f for f in everything if f.value.strip().lower() == value.strip().lower()]
    n = mark(report, hits, None if verdict == "clear" else verdict)
    if not n:
        console.print("[red]No finding in that case has exactly that value[/]")
        raise typer.Exit(1)
    update_case(case_id, report)
    console.print(f"[green]{n} finding(s) marked:[/] {verdict}")


def _print_bands(rows: list[dict]) -> None:
    t = Table(border_style="grey37", header_style="bold yellow")
    for col in ("Confidence", "Items", "Panoptes said", "Were right"):
        t.add_column(col, justify="right")
    for b in rows:
        t.add_row(f"{b['from']:.0%}-{b['to']:.0%}", str(b["items"]), f"{b['said']:.0%}", f"{b['right']:.0%}")
    console.print(t)


@app.command()
def calibration(as_json: bool = typer.Option(False, "--json")):
    """How right Panoptes was on your own searches, from the verdicts you gave (nothing leaves this computer)."""
    import json
    from panoptes.calibration import ENOUGH, from_cases
    d = from_cases().to_dict()
    if as_json:
        print(json.dumps(d, indent=2, ensure_ascii=False))
        return
    if not d["verdicts"]:
        console.print("No verdicts yet. In the app, right-click a finding and choose 'This is right' or 'This is wrong', "
                      "or use `panoptes cases verdict`.")
        return
    _print_bands(d["bands"])
    console.print(f"{d['verdicts']} verdicts in {d['cases']} case(s) · average error {d['calibration_error']:.0%} · "
                  f"Brier {d['brier']:.3f}" + ("" if d["enough"] else f"\n[yellow]Fewer than {ENOUGH} verdicts: only a hint.[/]"))
    for name, s in list(d["sources"].items())[:30]:
        console.print(f"  {name}: {s['verdicts']} verdicts, said {s['said']:.0%}, right {s['right']:.0%}")


@app.command()
def benchmark(worlds: int = typer.Option(100, "--worlds", "-n", min=1), seed: int = typer.Option(1, "--seed"),
              hard: bool = typer.Option(False, "--hard", help="Contested handles, terse pages, people who moved"),
              answers: int = typer.Option(0, "--answers", help="How many 'Is this them?' questions get answered"),
              lookalike: bool = typer.Option(False, "--lookalike", help="Strangers share the first name or surname"),
              vague: bool = typer.Option(False, "--vague", help="Descriptions instead of identifiers: is the subject "
                                                                 "among the top candidates?"),
              as_json: bool = typer.Option(False, "--json")):
    """Test the reasoning on invented people with known answers (offline; for comparing versions)."""
    import json
    from panoptes.benchmark import run, run_vague
    if vague:
        rows = {k: run_vague(worlds, seed, k) for k in (1, 2, 3)}
        if as_json:
            print(json.dumps({k: {"worlds": n, "top3": t3, "top1": t1} for k, (n, t3, t1) in rows.items()}))
            return
        for k, (n, t3, t1) in rows.items():
            console.print(f"First name + {k} clue(s): subject in the top 3 in {t3 / n:.0%}, first in {t1 / n:.0%} "
                          f"({n} invented descriptions, six people of that first name each)")
        return
    res = run(worlds, seed, hard, answers, lookalike)
    d = res.to_dict()
    if as_json:
        print(json.dumps(d, indent=2))
        return
    _print_bands(d["bands"])
    for status, s in d["statuses"].items():
        console.print(f"  {status}: {s['right']} of {s['items']} right ({s['right'] / s['items']:.0%})")
    console.print(f"True facts shown: {d['recall']:.0%} · leads followed: {d['leads_followed']}, "
                  f"{d['wrong_leads_followed']} wrong ({d['wrong_leads_trusted']} of them not labelled unverified) · average confidence error {d['calibration_error']:.0%}")


@app.command()
def gui(targets: List[str] = typer.Argument(None, help="Optional targets to search immediately")):
    """Launch the desktop app."""
    try:
        from panoptes.gui.app import main as gui_main
    except ImportError as exc:
        console.print(f"[red]GUI unavailable ({exc}).[/] Install it with: pip install \"panoptes[gui]\"")
        raise typer.Exit(1)
    gui_main(targets or [])


@app.command()
def version():
    """Print the version."""
    console.print(f"panoptes {__version__}")


def main():
    import sys
    for stream in (sys.stdout, sys.stderr):  # legacy Windows consoles default to cp1252 and choke on ◉ / →
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    app()


if __name__ == "__main__":
    main()
