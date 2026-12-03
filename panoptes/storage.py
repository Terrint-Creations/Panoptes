"""Memory: every investigation in one local SQLite file, with an index of every identifier and a vault of page captures.

`memory.db` replaces `cases.db` (Panoptes 1.5 and older). The old file is imported, each case once, and otherwise left as
it is, except that deleting a case deletes it there too."""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import sqlite3
import time
import zlib

from panoptes.config import DATA_DIR
from panoptes.models import Entity, Report

DB = DATA_DIR / "memory.db"
LEGACY = DATA_DIR / "cases.db"
ORPHAN_AGE = 2 * 24 * 3600          # a capture no case refers to (its search may still be running) is kept this long
SCHEMA = """
CREATE TABLE IF NOT EXISTS cases (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, targets TEXT, notes TEXT, created REAL,
    updated REAL, findings INTEGER, open INTEGER DEFAULT 0, head TEXT);
CREATE TABLE IF NOT EXISTS findings (case_id INTEGER REFERENCES cases(id) ON DELETE CASCADE, seq INTEGER, data TEXT,
    PRIMARY KEY (case_id, seq)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS identifiers (case_id INTEGER REFERENCES cases(id) ON DELETE CASCADE, kind TEXT, key TEXT,
    value TEXT, role TEXT, PRIMARY KEY (kind, key, case_id)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS identifiers_case ON identifiers(case_id);
CREATE TABLE IF NOT EXISTS blobs (sha256 TEXT PRIMARY KEY, created REAL, size INTEGER, data BLOB);
CREATE TABLE IF NOT EXISTS captures (case_id INTEGER REFERENCES cases(id) ON DELETE CASCADE, sha256 TEXT,
    PRIMARY KEY (case_id, sha256)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS imported (legacy_id INTEGER PRIMARY KEY, case_id INTEGER);
"""
ROLES = {"target": 3, "searched": 2, "found": 1, "guess": 0}


@contextlib.contextmanager
def _conn():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB, timeout=30)
    try:
        c.execute("PRAGMA foreign_keys = ON")
        c.execute("PRAGMA secure_delete = ON")       # a deleted case is overwritten, not just unlisted
        c.execute("PRAGMA journal_mode = WAL")
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name = 'imported'").fetchone():
            c.executescript(SCHEMA)
        _import_legacy(c)
        with c:
            yield c
    finally:
        c.close()


# ------------------------------------------------------------------------------------------- the old cases.db
_legacy_seen: tuple | None = None


def _import_legacy(c: sqlite3.Connection) -> None:
    """Cases of the old file that aren't here yet. Looked at again only when that file changes."""
    global _legacy_seen
    try:
        st = LEGACY.stat()
    except OSError:
        return
    stamp = (str(DB), str(LEGACY), st.st_mtime, st.st_size)
    if stamp == _legacy_seen:
        return
    old = None
    try:
        old = sqlite3.connect(LEGACY.resolve().as_uri() + "?mode=ro", uri=True, timeout=30)
        have = {r[0] for r in c.execute("SELECT legacy_id FROM imported")}
        for i in [i for (i,) in old.execute("SELECT id FROM cases ORDER BY id") if i not in have]:
            name, notes, created, text = old.execute("SELECT name, notes, created, report FROM cases WHERE id = ?",
                                                     (i,)).fetchone()
            try:
                report = Report.from_dict(json.loads(text))
            except (ValueError, KeyError, TypeError):
                continue                              # unreadable there as well: left alone
            with c:
                c.execute("BEGIN IMMEDIATE")
                if c.execute("SELECT 1 FROM imported WHERE legacy_id = ?", (i,)).fetchone():
                    continue
                taken = c.execute("SELECT 1 FROM cases WHERE id = ?", (i,)).fetchone()
                cid = _insert(c, report, name, notes or "", created, None if taken else i)
                c.execute("INSERT INTO imported VALUES (?, ?)", (i, cid))
        _legacy_seen = stamp
    except sqlite3.DatabaseError:
        return
    finally:
        if old is not None:
            old.close()


# ------------------------------------------------------------------------------------------- the identifier index
def identifier(kind: str, value: str) -> tuple[str, str]:
    """How an identifier is looked up: the same phone number or page however it was written."""
    if kind == "phone":
        return "phone", re.sub(r"\D", "", value)[-9:]
    if kind == "page":
        from panoptes.identity import page_key
        return "page", page_key(value) or value.lower()
    return Entity(kind, value).key()


def identifiers(report: Report) -> dict[tuple[str, str], tuple[str, str]]:
    """{(kind, key): (as written, role)} of everything in a report that identifies somebody or something."""
    out: dict[tuple[str, str], tuple[str, str]] = {}
    spec = set(report.meta.get("speculative", []))

    def add(kind, value, role):
        value = str(value).strip()
        k = identifier(kind, value)
        if len(k[1]) >= 3 and len(value) <= 300 and (k not in out or ROLES[out[k][1]] < ROLES[role]):
            out[k] = (value, role)
    for e, depth, _ in list(report.entities.values()):
        add(e.kind, e.value, "target" if depth == 0 else "guess" if str(e) in spec else "searched")
    for e in report.targets:
        add(e.kind, e.value, "target")
    for f in list(report.findings.values()):
        role = "guess" if str(f.target) in spec or f.kind == "candidate" or f.confidence < 0.5 else "found"
        if f.category in ("account", "alt-account") and (f.url or "").startswith("http"):
            add("page", f.url, role)
        elif f.category == "email" and "@" in f.value:
            add("email", f.value, role)
        elif f.category == "phone" and re.fullmatch(r"\+[\d\s().\-]{7,20}", f.value.strip()):
            add("phone", f.value, role)
        for p in f.pivots:
            add(p.kind, p.value, role)
    return out


def _write(c: sqlite3.Connection, cid: int, report: Report) -> None:
    d = report.to_dict()
    rows = d.pop("findings")
    c.execute("DELETE FROM findings WHERE case_id = ?", (cid,))
    c.executemany("INSERT INTO findings VALUES (?, ?, ?)",
                  ((cid, i, json.dumps(f, default=str)) for i, f in enumerate(rows)))
    c.execute("UPDATE cases SET head = ?, findings = ?, targets = ?, updated = ?, open = ? WHERE id = ?",
              (json.dumps(d, default=str), len(rows), json.dumps(d["targets"]), time.time(),
               int("journal" in report.meta), cid))
    c.execute("DELETE FROM identifiers WHERE case_id = ?", (cid,))
    c.executemany("INSERT OR REPLACE INTO identifiers VALUES (?, ?, ?, ?, ?)",
                  ((cid, kind, key, v, role) for (kind, key), (v, role) in identifiers(report).items()))
    shas = {s for f in rows if (s := ((f.get("data") or {}).get("capture") or {}).get("sha256"))}
    c.execute("DELETE FROM captures WHERE case_id = ?", (cid,))
    c.executemany("INSERT INTO captures VALUES (?, ?)", ((cid, s) for s in shas))


def _insert(c: sqlite3.Connection, report: Report, name: str, notes: str, created: float, cid: int | None = None) -> int:
    new = c.execute("INSERT INTO cases (id, name, notes, created) VALUES (?, ?, ?, ?)", (cid, name, notes, created)).lastrowid
    _write(c, new, report)
    return new


# ------------------------------------------------------------------------------------------- cases
def save_case(report: Report, name: str | None = None, notes: str = "") -> int:
    name = name or report.meta.get("case") or ", ".join(t.value for t in report.targets)[:120]
    with _conn() as c:
        return _insert(c, report, name, notes or report.meta.get("notes", ""), time.time())


def update_case(case_id: int, report: Report) -> bool:
    """Rewrite a saved case after it was extended, judged or continued. False: there is no such case (any more)."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM cases WHERE id = ?", (case_id,)).fetchone():
            return False
        _write(c, case_id, report)
        for key, column in (("case", "name"), ("notes", "notes")):
            if report.meta.get(key):
                c.execute(f"UPDATE cases SET {column} = ? WHERE id = ?", (report.meta[key], case_id))
        return True


def list_cases(limit: int = 100) -> list[dict]:
    with _conn() as c:
        rows = c.execute("SELECT id, name, targets, notes, created, findings, open FROM cases ORDER BY id DESC LIMIT ?",
                         (limit,)).fetchall()
    return [{"id": r[0], "name": r[1], "targets": json.loads(r[2]), "notes": r[3], "created": r[4], "findings": r[5],
             "open": bool(r[6])} for r in rows]


def load_case(case_id: int) -> Report | None:
    with _conn() as c:
        row = c.execute("SELECT head FROM cases WHERE id = ?", (case_id,)).fetchone()
        if not row:
            return None
        d = json.loads(row[0])
        d["findings"] = [json.loads(x) for (x,) in
                         c.execute("SELECT data FROM findings WHERE case_id = ? ORDER BY seq", (case_id,))]
    return Report.from_dict(d)


def delete_case(case_id: int) -> bool:
    """Delete a case with its index, the captures no other case uses, and its copy in the old file."""
    with _conn() as c:
        legacy = [r[0] for r in c.execute("SELECT legacy_id FROM imported WHERE case_id = ?", (case_id,))]
        mine = [r[0] for r in c.execute("SELECT sha256 FROM captures WHERE case_id = ?", (case_id,))]
        gone = c.execute("DELETE FROM cases WHERE id = ?", (case_id,)).rowcount > 0
        unused = "sha256 NOT IN (SELECT sha256 FROM captures)"
        c.executemany(f"DELETE FROM blobs WHERE sha256 = ? AND {unused}", ((s,) for s in mine))
        c.execute(f"DELETE FROM blobs WHERE {unused} AND created < ?", (time.time() - ORPHAN_AGE,))
    if legacy and LEGACY.exists():
        old = sqlite3.connect(LEGACY, timeout=30)
        try:
            old.execute("PRAGMA secure_delete = ON")
            with old:
                old.executemany("DELETE FROM cases WHERE id = ?", ((i,) for i in legacy))
        finally:
            old.close()
    return gone


# ------------------------------------------------------------------------------------------- across cases
def find(kind: str, value: str) -> list[dict]:
    """Every case an identifier appears in."""
    with _conn() as c:
        rows = c.execute("SELECT c.id, c.name, c.created, i.value, i.role FROM identifiers i JOIN cases c ON c.id = i.case_id "
                         "WHERE i.kind = ? AND i.key = ? ORDER BY c.id DESC", identifier(kind, value)).fetchall()
    return [{"case": r[0], "name": r[1], "created": r[2], "value": r[3], "role": r[4]} for r in rows]


def linked(report: Report, exclude: int | None = None) -> list[dict]:
    """Identifiers of a report that also appear in cases about something else. Guesses don't link anything."""
    mine = {k: v for k, v in identifiers(report).items()
            if v[1] != "guess" and k[0] in ("username", "email", "phone", "domain", "page", "crypto", "name")}
    targets = {identifier(t.kind, t.value) for t in report.targets}
    out, about = [], {}
    with _conn() as c:
        for (kind, key), (value, _) in sorted(mine.items()):
            for cid, name in c.execute("SELECT c.id, c.name FROM identifiers i JOIN cases c ON c.id = i.case_id WHERE "
                                       "i.kind = ? AND i.key = ? AND i.role != 'guess'", (kind, key)).fetchall():
                if cid == exclude:
                    continue
                if cid not in about:
                    about[cid] = {tuple(r) for r in c.execute("SELECT kind, key FROM identifiers WHERE case_id = ? AND "
                                                              "role = 'target'", (cid,))}
                if not about[cid] & targets:          # another search of the same subject is no link
                    out.append({"case": cid, "name": name, "kind": kind, "value": value})
    return out


# ------------------------------------------------------------------------------------------- evidence vault
def put_blobs(items: list[tuple[str, bytes]]) -> None:
    with _conn() as c:
        c.executemany("INSERT OR IGNORE INTO blobs VALUES (?, ?, ?, ?)",
                      ((sha, time.time(), len(data), zlib.compress(data, 6)) for sha, data in items))


def get_blob(sha: str) -> bytes | None:
    with _conn() as c:
        row = c.execute("SELECT data FROM blobs WHERE sha256 = ?", (sha,)).fetchone()
    return zlib.decompress(row[0]) if row else None


def verify_captures(report: Report) -> list[dict]:
    """Every capture of a report, and whether the stored bytes still have the hash that was recorded."""
    out = []
    for f in report.findings.values():
        cap = f.data.get("capture")
        if not cap:
            continue
        try:
            data = get_blob(cap["sha256"])
            state = "missing" if data is None else "ok" if hashlib.sha256(data).hexdigest() == cap["sha256"] else "altered"
        except zlib.error:
            state = "altered"
        out.append({**cap, "finding": f"{f.category}: {f.title}", "state": state})
    return out


def stats() -> dict:
    with _conn() as c:
        n = {t: c.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("cases", "findings", "identifiers", "blobs")}
        n["open"] = c.execute("SELECT COUNT(*) FROM cases WHERE open").fetchone()[0]
    n["bytes"] = sum(os.path.getsize(p) for p in (DB, f"{DB}-wal") if os.path.exists(p))
    return n
