"""Core data model: entities (things we search) and findings (things we learn)."""
from __future__ import annotations

import time
from functools import cached_property
from dataclasses import dataclass, field

from panoptes.evidence import Evidence, independent, witness

KINDS = ("username", "email", "phone", "domain", "ip", "name", "company", "location", "crypto", "file", "onion", "bssid",
         "hash", "cve", "asn", "vin", "plate", "aircraft", "flight", "ship", "parcel", "licence",
         "link", "tracker", "iban", "id-number", "clues")
# lists in a finding's data that grow when another source reports the same thing
UNION_KEYS = {"exposed", "leaked_fields", "secrets_leaked", "provider_fields"}


@dataclass(frozen=True)
class Entity:
    kind: str
    value: str
    exact: bool = field(default=False, compare=False, repr=False)     # a name typed in quotation marks: this name and no other

    def key(self) -> tuple[str, str]:
        return self._key

    @cached_property
    def _key(self) -> tuple[str, str]:
        v = " ".join(self.value.split()).lower()
        if self.kind in ("name", "company", "location"):
            # "Bjartmár Ásgeirsson" and "Bjartmar Asgeirsson" are the same person typed on different keyboards.
            import unicodedata
            v = v.replace("ð", "d").replace("þ", "th").replace("æ", "ae").replace("ø", "o")
            v = "".join(c for c in unicodedata.normalize("NFKD", v) if not unicodedata.combining(c))
        return (self.kind, v)

    def __str__(self) -> str:
        return f"{self.kind}:{self.value}"


def combine_confidence(a: float, b: float) -> float:
    """Two independent sources agreeing raise confidence (noisy-OR), capped below 1."""
    return min(0.99, 1 - (1 - a) * (1 - b))


def _base_domain(host: str) -> str:
    parts = host.removeprefix("www.").split(".")
    if len(parts) > 2 and len(parts[-2]) <= 3 and len(parts[-1]) == 2:  # example.co.uk
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def entity_from_str(s: str) -> Entity:
    kind, _, value = s.partition(":")
    return Entity(kind, value)


def _lineage(evidence: list[Evidence], category: str) -> set[tuple[str, str | None]]:
    return {w for e in evidence if (w := witness(e.source, e.url, category))}


@dataclass
class Finding:
    category: str               # account, profile, dns, subdomain, network, geolocation, breach, ...
    title: str                  # short label: site name, record type, field name
    value: str                  # the actual data
    source: str                 # module that produced it
    target: Entity              # entity that was searched
    confidence: float = 0.8
    url: str | None = None
    data: dict = field(default_factory=dict)
    pivots: list[Entity] = field(default_factory=list)
    sources: set[str] = field(default_factory=set)
    timestamp: float = field(default_factory=time.time)
    evidence: list[Evidence] = field(default_factory=list)   # what was merged in; read it through all_evidence()

    def __post_init__(self) -> None:
        if not self.sources:
            self.sources = {self.source}

    def key(self) -> tuple:
        value = self.value.strip().lower().rstrip("/")
        if self.category == "account" and "/" not in value and "." in value:
            # bare-domain account hits (email registration checks) merge across sources
            value = _base_domain(value)
        if self.category == "family":
            value = f"{value} {self.url}"          # each page's statement is weighed by itself (family.py)
        return (self.target.key(), self.category, self.title.strip().lower(), value)

    # ---- evidence
    def all_evidence(self) -> list[Evidence]:
        """Who said this and where they read it, one entry per source and page."""
        known = {e.source for e in self.evidence}
        return list(self.evidence) + [Evidence(s, self.url, self.confidence) for s in sorted(self.sources - known)]

    def lineage(self) -> set[tuple[str, str | None]]:
        # A fact taken out of a finding has the witness that finding had: it isn't a second one.
        return _lineage(self.all_evidence(), self.data.get("from_category") or self.category)

    @property
    def independent(self) -> int:
        """How many independent pieces of evidence back this: copies of one page count once."""
        return independent(self.lineage())

    @property
    def is_check(self) -> bool:
        """A place to look rather than something found: a ready-made link for you to open."""
        return (self.category == "lead" and not self.pivots and bool(self.url) and self.value.strip() == self.url.strip())

    @property
    def kind(self) -> str:
        """check (a link to open) | candidate (a guess to test) | conclusion (worked out from findings) | finding"""
        if self.is_check:
            return "check"
        if self.category == "lead" and self.pivots:
            return "candidate"
        return "conclusion" if self.category in ("summary", "insight") else "finding"

    @property
    def confidence_label(self) -> str:
        return "to check" if self.is_check else f"{int(self.confidence * 100)}%"

    def merge(self, other: "Finding") -> None:
        merged = self.all_evidence()
        lineage = _lineage(merged, self.category)
        have = {(e.source, e.url) for e in merged}
        extra = [e for e in other.all_evidence() if (e.source, e.url) not in have]
        merged += extra
        self.evidence = merged
        # Only evidence that is really independent adds up; another copy of the same page doesn't.
        added = _lineage(extra, self.category) - lineage
        if added and independent(lineage | added) > independent(lineage):
            self.confidence = combine_confidence(self.confidence, other.confidence)
        else:
            self.confidence = max(self.confidence, other.confidence)
        self.sources |= other.sources
        for k, v in other.data.items():
            if k in UNION_KEYS and isinstance(v, list) and isinstance(self.data.get(k), list):
                self.data[k] = list(dict.fromkeys([*self.data[k], *v]))   # each provider knows part of what leaked
            else:
                self.data.setdefault(k, v)
        if not self.url and other.url:
            self.url = other.url
        for p in other.pivots:
            if p not in self.pivots:
                self.pivots.append(p)

    @classmethod
    def from_dict(cls, d: dict) -> "Finding":
        return cls(category=d["category"], title=d["title"], value=d["value"], source=(d.get("sources") or ["?"])[0],
                   target=entity_from_str(d["target"]), confidence=d.get("confidence", 0.5), url=d.get("url"),
                   data=d.get("data") or {}, pivots=[entity_from_str(p) for p in d.get("pivots", [])],
                   sources=set(d.get("sources") or []), timestamp=d.get("timestamp", 0),
                   evidence=[Evidence(e["source"], e.get("url"), e.get("confidence", 0.0)) for e in d.get("evidence") or []])

    def to_dict(self) -> dict:
        evidence = self.all_evidence()
        return {
            "target": str(self.target),
            "category": self.category,
            "title": self.title,
            "value": self.value,
            "url": self.url,
            "confidence": round(self.confidence, 3),
            "sources": sorted(self.sources),
            "kind": self.kind,
            "independent": independent(_lineage(evidence, self.category)),
            "evidence": [e.to_dict() for e in evidence],
            "data": self.data,
            "pivots": [str(p) for p in self.pivots],
            "timestamp": self.timestamp,
        }


@dataclass
class Report:
    targets: list[Entity]
    findings: dict[tuple, Finding] = field(default_factory=dict)
    entities: dict[tuple, tuple[Entity, int, str | None]] = field(default_factory=dict)  # key -> (entity, depth, found_via)
    errors: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.time)
    finished: float | None = None
    meta: dict = field(default_factory=dict)   # case name, notes, investigation form

    def add(self, finding: Finding) -> tuple[Finding, bool]:
        key = finding.key()
        existing = self.findings.get(key)
        if existing is None:
            self.findings[key] = finding
        else:
            existing.merge(finding)
            finding = existing
        if finding.category == "breach":
            from panoptes.breachintel import explain
            explain(finding)
        return finding, existing is None

    @classmethod
    def from_dict(cls, d: dict) -> "Report":
        r = cls(targets=[entity_from_str(t) for t in d.get("targets", [])], errors=d.get("errors", []),
                started=d.get("started") or 0, finished=d.get("finished"))
        r.meta = d.get("meta", {})
        for e in d.get("entities", []):
            ent = entity_from_str(e["entity"])
            r.entities[ent.key()] = (ent, e.get("depth", 0), e.get("found_via"))
        for fd in d.get("findings", []):
            r.add(Finding.from_dict(fd))
        return r

    def by_entity(self) -> dict[str, dict[str, list[Finding]]]:
        out: dict[str, dict[str, list[Finding]]] = {}
        for f in self.findings.values():
            out.setdefault(str(f.target), {}).setdefault(f.category, []).append(f)
        for cats in out.values():
            for items in cats.values():
                items.sort(key=lambda f: (-f.confidence, f.title.lower()))
        return out

    def sorted_findings(self) -> list[Finding]:
        return sorted(self.findings.values(), key=lambda f: (str(f.target), f.category, -f.confidence))

    def to_dict(self) -> dict:
        return {
            "tool": "panoptes",
            "meta": self.meta,
            "targets": [str(t) for t in self.targets],
            "started": self.started,
            "finished": self.finished,
            "entities": [
                {"entity": str(e), "depth": d, "found_via": via}
                for e, d, via in self.entities.values()
            ],
            "findings": [f.to_dict() for f in self.sorted_findings()],
            "errors": self.errors,
        }


# Letters that don't break down into a base letter and an accent: written as people type them on a keyboard without
# them ('Þór' is 'Thor', 'Guðmundsson' 'Gudmundsson', 'Ægir' 'Aegir'), never dropped.
_LETTERS = str.maketrans({"þ": "th", "Þ": "Th", "ð": "d", "Ð": "D", "æ": "ae", "Æ": "Ae", "ø": "o", "Ø": "O",
                          "œ": "oe", "Œ": "Oe", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ı": "i", "ß": "ss"})


def translit(s: str) -> str:
    return (s or "").translate(_LETTERS)
