"""History: one united entry per thing searched, one entry per combination, and the merged report behind them."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from panoptes import history, storage
from panoptes.models import Entity, Finding, Report

NAME, PHONE = Entity("name", "Jane Testman"), Entity("phone", "+3545550100")


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "DATA_DIR", tmp_path)
    monkeypatch.setattr(storage, "DB", tmp_path / "memory.db")
    monkeypatch.setattr(storage, "LEGACY", tmp_path / "cases.db")
    monkeypatch.setattr(storage, "_legacy_seen", None)


def save(targets, *findings, entities=()):
    r = Report(targets=list(targets))
    for t in targets:
        r.entities[t.key()] = (t, 0, None)
    for e, via in entities:
        r.entities[e.key()] = (e, 1, via)
    for f in findings:
        r.add(f)
    r.finished = r.started + 1
    return storage.save_case(r)


def fact(target, value, title="Address", conf=0.6, source="x"):
    return Finding("address", title, value, source, target, conf)


def test_each_thing_and_each_combination_has_an_entry():
    a = save([NAME], fact(NAME, "1 Test Street"))
    b = save([NAME, PHONE], fact(NAME, "2 Test Street"), fact(PHONE, "3 Phone Street"))
    c = save([Entity("name", "jane  TESTMAN")], fact(Entity("name", "jane  TESTMAN"), "4 Test Street"))
    single, groups = history.entries()
    by = {e.targets[0].kind: e for e in single}
    assert sorted(x["id"] for x in by["name"].cases) == sorted([a, b, c])
    assert [x["id"] for x in by["phone"].cases] == [b]
    assert len(groups) == 1 and [x["id"] for x in groups[0].cases] == [b] and groups[0].group


def test_the_order_of_a_combination_does_not_matter():
    save([NAME, PHONE])
    save([PHONE, NAME])
    assert len(history.entries()[1]) == 1


def test_one_text_searched_as_several_kinds_is_not_a_combination():
    save([Entity("name", "Jane Testman"), Entity("username", "janetestman")])
    single, groups = history.entries()
    assert not groups and len(single) == 1


def test_united_takes_only_what_came_from_this_target():
    mail = Entity("email", "jane@example.com")
    other = Entity("email", "other@example.com")
    save([NAME], fact(NAME, "1 Test Street"))
    save([NAME, PHONE], fact(NAME, "2 Test Street"), fact(PHONE, "3 Phone Street"), fact(mail, "from her mail"),
         fact(other, "from the phone"), entities=[(mail, str(NAME)), (other, str(PHONE))])
    entry = next(e for e in history.entries()[0] if e.targets[0].kind == "name")
    values = {f.value for f in history.united(entry).findings.values() if f.category == "address"}
    assert values == {"1 Test Street", "2 Test Street", "from her mail"}
    both = history.united(history.entries()[1][0])
    assert {"3 Phone Street", "from the phone"} <= {f.value for f in both.findings.values()}


def test_the_same_finding_twice_is_one_and_no_more_certain():
    a, b = (save([NAME], fact(NAME, "1 Test Street", conf=0.6)) for _ in range(2))
    r = history.united(history.entries()[0][0])
    f = [f for f in r.findings.values() if f.category == "address"]
    assert len(f) == 1 and f[0].confidence == pytest.approx(0.6) and sorted(f[0].data["found_in_cases"]) == sorted([a, b])
    assert sorted(r.meta["united"]) == sorted([a, b])


def test_find_by_text():
    save([NAME, PHONE])
    assert history.find("jane testman").targets[0].kind == "name"
    assert history.find("Jane Testman + +354 555 0100").group
    assert history.find("Nobody Here") is None


def test_the_window_lists_filters_and_opens():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from panoptes.gui.history import HistoryDialog
    a = save([NAME], fact(NAME, "1 Test Street"))
    save([NAME, PHONE])
    d = HistoryDialog()
    assert d.single.topLevelItemCount() == 2 and d.groups.topLevelItemCount() == 1
    d.filter.setText("testman")
    shown = [d.single.topLevelItem(i) for i in range(2) if not d.single.topLevelItem(i).isHidden()]
    d.single.setCurrentItem(shown[0])
    assert d.open_btn.text() == "Open all 2 together"
    d._choose()
    assert isinstance(d.chosen, history.Entry) and not d.again
    kid = next(shown[0].child(i) for i in range(2) if shown[0].child(i).text(0).startswith(f"#{a} "))
    d.single.setCurrentItem(kid)
    d._choose()
    assert d.chosen == a


def test_the_window_shows_a_united_entry():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from panoptes.gui.app import MainWindow
    save([NAME], fact(NAME, "1 Test Street"))
    save([NAME], fact(NAME, "2 Test Street"))
    w = MainWindow()
    try:
        w._fill_history_menu()
        act = next(a for a in w.history_menu.actions() if "Jane Testman" in a.text())
        assert "(2 searches)" in act.text()
        titles = [a.text().replace("&", "") for a in w.menuBar().actions()]
        assert titles.index("History") == titles.index("Help") + 1
        act.trigger()
        assert {"1 Test Street", "2 Test Street"} <= {f.value for f in w.report.findings.values()} and w.case_id is None
    finally:
        w.close()


def person(name, *findings):
    e = Entity("name", name)
    r = Report(targets=[e])
    for cat, title, value, pivots in findings:
        r.add(Finding(cat, title, value, "x", e, 0.8, pivots=pivots))
    return r


def test_what_links_two_people():
    a = person("Jane Testman", ("address", "Address", "Testgata 5, 101 Testvík", []),
               ("phone", "Phone", "+354 555 0100", [Entity("phone", "+3545550100")]),
               ("relationship", "Sibling", "John Testman", []))
    b = person("John Testman", ("location", "Address (directory)", "Testgata 5, 101 Testvík", []),
               ("phone", "Phone", "+3545550100", []))
    c = person("Mary Other", ("address", "Address", "Testgata 55, 101 Testvík", []))
    found = {x.what for x in history.links(a, b)}
    assert {"the same address", "the same phone number", "one names the other"} <= found
    assert history.links(a, c) == []


def test_an_answer_about_a_person_stays_with_the_united_entry():
    cid = save([NAME], fact(NAME, "1 Test Street"))
    save([NAME], fact(NAME, "2 Test Street"))
    r = storage.load_case(cid)
    r.meta["people"] = {"right": ["k1"], "wrong": ["k2"]}
    storage.update_case(cid, r)
    assert history.united(history.entries()[0][0]).meta["people"] == {"right": ["k1"], "wrong": ["k2"]}
