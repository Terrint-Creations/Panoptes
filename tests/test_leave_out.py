"""Terms typed with a minus, -"term": left out of the search, the leads it follows and what it shows."""
import asyncio

import pytest

from panoptes import exclude, storage, webcache
from panoptes.config import Config
from panoptes.engine import Engine
from panoptes.models import Entity, Finding
from panoptes.sources.base import SearchOptions, Source

JANE = Entity("name", "Jane Testman")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage, "DB", tmp_path / "memory.db")
    monkeypatch.setattr(storage, "LEGACY", tmp_path / "cases.db")
    monkeypatch.setattr(storage, "_legacy_seen", None)
    monkeypatch.setattr(webcache, "CACHE_DIR", tmp_path / "cache")
    exclude.leave_out([])
    yield
    exclude.leave_out([])


@pytest.mark.parametrize("typed, rest, terms", [
    ('Jane Testman -"jt_other"', "Jane Testman", ["jt_other"]),
    ('"Jane Testman" -"jt_other" -“Jane Ann Testman”', '"Jane Testman"', ["jt_other", "Jane Ann Testman"]),
    ('Jane Testman; -"jt_other"; jtestman', "Jane Testman; jtestman", ["jt_other"]),
    ("Jane Testman -@jt_other", "Jane Testman", ["jt_other"]),
    ("Jane Testman -https://example.com/jt", "Jane Testman", ["https://example.com/jt"]),
    ("Jean-Luc Testman", "Jean-Luc Testman", []),
    ("+1 555-010-0000", "+1 555-010-0000", []),
    ('-"jt_other" Jane Testman', "Jane Testman", ["jt_other"]),
])
def test_minus_terms_are_read_from_what_is_typed(typed, rest, terms):
    assert exclude.split(typed) == (rest, terms)


def test_a_whole_word_or_handle_only():
    exclude.leave_out(["jt_other", "Ann"])
    assert exclude.named("https://www.instagram.com/jt_other/")
    assert exclude.named("JT_Other on Instagram")
    assert not exclude.named("https://www.instagram.com/jt_other2/")
    assert not exclude.named("Anna Testman")
    assert exclude.named("Jane Ann Testman")
    exclude.leave_out(["Jóna Testdóttir"])
    assert exclude.named("Jona Testdottir runs")
    assert exclude.named("jona.testdottir@example.com")


def test_queries_and_results_leave_the_terms_out():
    exclude.leave_out(["jt_other"])
    assert exclude.with_minus('"Jane Testman"') == '"Jane Testman" -"jt_other"'
    assert exclude.with_minus('"Jane Testman" -"jt_other"') == '"Jane Testman" -"jt_other"'
    assert exclude.result_left_out({"title": "jt_other (@jt_other)", "url": "https://x.com/jt_other", "snippet": ""})
    assert not exclude.result_left_out({"title": "Jane Testman", "url": "https://x.com/jtestman", "snippet": ""})


class Pages(Source):
    name = "pages"
    kinds = ("name", "username")
    asked: list = []

    async def search(self, entity, ctx):
        Pages.asked.append(entity.value)
        if entity.kind == "name":
            yield Finding("account", "Instagram account", "https://instagram.com/jt_other", self.name, entity, 0.9,
                          "https://instagram.com/jt_other", pivots=[Entity("username", "jt_other")])
            yield Finding("account", "GitHub account", "https://github.com/jtestman", self.name, entity, 0.9,
                          "https://github.com/jtestman", pivots=[Entity("username", "jtestman")])
            yield Finding("web", "Web mention", "https://news.example/a", self.name, entity, 0.5, "https://news.example/a",
                          data={"snippet": "Jane Testman, also known as jt_other, said"})


def found(r):
    return {f.value for f in r.findings.values() if f.source == "pages"}


def run(options, report=None):
    Pages.asked = []
    e = Engine(Config({}), options, sources=[Pages()])
    return asyncio.run(e.run([JANE], report=report)), e


def test_a_left_out_term_is_not_shown_followed_or_searched():
    r, _ = run(SearchOptions(depth=1, leave_out=["jt_other"]))
    assert found(r) == {"https://github.com/jtestman"}
    assert "jt_other" not in Pages.asked and "jtestman" in Pages.asked
    assert r.meta["excluded"] == ["jt_other"] and r.meta["excluded_out"] == 2


def test_a_case_run_again_with_a_minus_loses_what_names_it():
    r, _ = run(SearchOptions(depth=0))
    assert len(found(r)) == 3
    r, _ = run(SearchOptions(depth=0, leave_out=["jt_other"]), report=r)
    assert found(r) == {"https://github.com/jtestman"}


def test_part_of_what_is_searched_is_not_left_out():
    r, _ = run(SearchOptions(depth=0, leave_out=["Testman"]))
    assert len(found(r)) == 3 and "excluded" not in r.meta
