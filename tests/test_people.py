"""The identity resolver: grouping, contradictions, answers, and nothing hidden."""
from panoptes import benchmark
from panoptes.identity import answer, fold, handle_prior, name_evidence, resolve
from panoptes.models import Entity, Finding, Report
from panoptes.profile import build_profile
from panoptes.report import people_html, to_html

U = Entity("username", "qz_marlowe7")


def case(*pages, given=()):
    r = Report(targets=[U, *given])
    for e in (U, *given):
        r.entities[e.key()] = (e, 0, None)
    for site, facts in pages:
        url = f"https://{site}.example/{U.value}"
        r.add(Finding("account", site, url, "accounts", U, 0.95, url))
        for cat, title, value in facts:
            r.add(Finding(cat, f"{site} {title}", value, "platform-intel", U, 0.9, url))
    return r


ANNA, OSLO = ("profile", "name", "Anna Smith"), ("location", "location", "Oslo, Norway")
PETER = ("profile", "name", "Peter Novak")


def own(r, site):
    return resolve(r).ownership[f"{site}.example/{U.value}"]


def test_two_people_on_one_handle_are_told_apart_and_both_shown():
    r = case(("a", [ANNA, OSLO]), ("b", [ANNA]), ("c", [PETER]), ("d", []), given=[Entity("name", "Anna Smith")])
    who = resolve(r)
    assert [p.label for p in who.people] == ["Anna Smith", "Peter Novak"] and len(who.blank) == 1
    assert own(r, "a") == own(r, "b") > 0.9 and own(r, "c") < 0.1 < own(r, "d")
    values = {i.value for s in build_profile(r).sections for i in s.items}
    assert {"Anna Smith", "Peter Novak", "https://c.example/qz_marlowe7"} <= values
    assert "Peter Novak" in people_html(who) and "Peter Novak" in to_html(r)


def test_hard_identifiers_join_what_names_do_not():
    mail = ("email", "email", "am@example.com")
    r = case(("a", [ANNA, mail]), ("b", [("profile", "name", "Annie Smith"), mail]))
    assert len(resolve(r).people) == 1
    r = case(("a", [ANNA]), ("b", [PETER]))
    assert len(resolve(r).people) == 2


def test_answers_settle_it_survive_saving_and_can_be_undone():
    r = case(("a", [ANNA]), ("b", [PETER]))
    q = resolve(r).question()
    assert q is not None
    answer(r, next(p for p in resolve(r).people if p.label == "Peter Novak"), "right")
    r = Report.from_dict(r.to_dict())
    assert own(r, "b") > 0.9 and own(r, "a") < 0.2
    person = next(p for p in resolve(r).people if p.label == "Peter Novak")
    assert person.answered == "right"
    answer(r, person, None)
    assert abs(own(r, "a") - own(r, "b")) < 0.01


def test_judging_an_account_settles_its_page():
    r = case(("a", [ANNA]), ("b", []))
    for f in r.findings.values():
        if f.title == "b":
            f.data["verdict"] = "wrong"
    assert own(r, "b") < 0.05


def test_names():
    assert name_evidence("anna smith", "anna smith", []) > name_evidence("anna smith", "anna smith", ["asmith"]) > 0
    assert name_evidence("anna smith", "anna maria smith", []) > 0 > name_evidence("anna smith", "peter novak", [])
    assert name_evidence("j doe", "jane doe", []) > 0
    assert fold("Анна Смирнова") == "анна смирнова" and fold("Jané") == "jane"   # every script counts
    assert handle_prior("qz_marlowe7") > handle_prior("anna")


def test_resolving_changes_nothing():
    r = case(("a", [ANNA]), ("b", [PETER]))
    before = r.to_dict()
    build_profile(r)
    assert r.to_dict() == before


def test_empty():
    assert resolve(Report(targets=[U])).people == []


def test_benchmark_floor():
    res = benchmark.run(40, seed=21)
    assert benchmark.calibration_error(res.pairs) <= 0.12
    assert res.precision("confirmed") >= 0.88 and res.found / res.facts >= 0.99
    hard, asked = benchmark.run(30, 22, hard=True), benchmark.run(30, 22, hard=True, answers=1)
    assert benchmark.brier(asked.pairs) < benchmark.brier(hard.pairs)


def test_answer_links_carry_the_page():
    from urllib.parse import parse_qs, urlparse
    import re
    who = resolve(case(("a", [ANNA]), ("b", [PETER])))
    links = re.findall(r"href='(panoptes://person[^']+)'", people_html(who, links=True))
    assert links and all({"key", "answer"} <= set(parse_qs(urlparse(x).query)) for x in links)


def test_a_page_with_only_a_place_is_not_a_rival():
    r = case(("a", [ANNA, OSLO]), ("b", [("location", "location", "Bergen")]), given=[Entity("name", "Anna Smith")])
    assert own(r, "a") > 0.8 and 0.3 < own(r, "b") < 0.9          # people move; nothing says it is somebody else
    r = case(("a", [("location", "location", "Oslo")]), ("b", [("location", "location", "Porto")]))
    assert own(r, "a") > 0.4 and own(r, "b") > 0.4


def test_sharing_one_part_of_a_name_is_not_the_same_person():
    # a first name, or a surname, is what strangers share
    assert name_evidence("gunnar jonsson", "gunnar sigurdsson", []) < 0
    assert name_evidence("peter levy", "piotr denshank", []) < 0
    assert name_evidence("bjarki jonsson", "hlynur jonsson", []) < 0
    assert name_evidence("helgi", "helgi sighvatur", []) < 0.5            # a single word proves next to nothing
    # different middle names: two people, even with the same first name and surname
    assert name_evidence("hlynur orn jonsson", "hlynur ingi jonsson", []) < 0
    # a missing middle name, an initial, or an extra surname still fit
    assert name_evidence("hlynur jonsson", "hlynur ingi jonsson", []) > 0
    assert name_evidence("j doe", "jane doe", []) > 0 and name_evidence("jane doe smith", "jane smith", []) > 0


def test_a_name_found_by_searching_that_name_proves_little():
    made = frozenset({"janedoe"})
    assert 0 < name_evidence("jane doe", "jane doe", ["janedoe"], made) < 1.0 < name_evidence("jane doe", "jane doe", [])


def test_broad_places_and_workplaces():
    from panoptes.identity import place_relation, work_relation
    assert place_relation("reykjavik iceland", "akureyri iceland") <= 0 < place_relation("iceland", "reykjavik iceland")
    assert place_relation("reykjavik iceland", "reykjavik") > 0.5
    assert place_relation("portland oregon united states", "iceland") < 0
    assert place_relation("se", "is") < 0 and place_relation("earth", "internet") is None
    assert work_relation("reykjavik university", "university of oslo") < 0 < work_relation("northwind", "northwind labs")


def _named_case(name, pages):
    """A name search: pages found through handles made from the name, each showing a name (or nothing)."""
    root = Entity("name", name)
    r = Report(targets=[root])
    r.entities[root.key()] = (root, 0, None)
    for handle, site, shown, extra in pages:
        h = Entity("username", handle)
        r.entities[h.key()] = (h, 1, f"name:{name} → Username candidate")
        r.meta.setdefault("trust", {})[str(h)] = 0.6
        url = f"https://{site}.example/{handle}"
        r.add(Finding("account", site, url, "accounts", h, 0.95, url))
        if shown:
            r.add(Finding("profile", f"{site} name", shown, "platform-intel", h, 0.9, url))
        for cat, title, value in extra:
            r.add(Finding(cat, f"{site} {title}", value, "platform-intel", h, 0.9, url))
    return r


def test_namesakes_found_through_the_name_are_not_piled_onto_one_person():
    r = _named_case("Hlynur Ingi Jonsson", [
        ("hlynurjonsson", "a", "Hlynur Jonsson", []), ("hlynurjonsson", "b", "Hlynur Jonsson", []),
        ("hlynurjonsson", "c", "Hlynur Jonsson", []), ("hlynurjonsson", "d", "Hlynur Jonsson", []),
        ("hlynur.jonsson", "e", "Hlynur Orn Jonsson", []), ("hlynur_jonsson", "f", "Hlynur Jakob Jonsson", []),
        ("bjonsson", "g", "Bjarki Jonsson", []), ("bjonsson", "h", "Bradley Jonsson", []),
        ("bjonsson", "i", "", [("location", "location", "Sweden")])])
    who = resolve(r)
    plain = next(p for p in who.people if p.label == "Hlynur Jonsson")
    assert plain.tied == 1 and plain.loose == 3 and plain.probability < 0.6     # four pages of a name, not proof
    assert next(p for p in who.people if p.label == "Hlynur Orn Jonsson").probability < 0.1
    assert all(p.probability < 0.1 for p in who.people if p.label in ("Bjarki Jonsson", "Bradley Jonsson"))
    assert own_url(who, "i.example/bjonsson") < 0.2          # an initial + surname handle with nothing to say
    labels = [p.label for p in who.people]
    assert labels.count("Hlynur Jonsson") == 1 and "Bradley Jonsson" in labels       # everyone is still listed


def own_url(who, key):
    return who.ownership[key]


def test_a_number_you_gave_says_which_country():
    r = _named_case("Jane Doe", [("janedoe", "a", "", [("location", "location", "Portland, Oregon, United States")])])
    phone = Entity("phone", "+354 555 1234")
    r.entities[phone.key()] = (phone, 0, None)
    assert "iceland" in str(resolve(r).people[0].why) or resolve(r).people[0].probability < 0.3


def test_benchmark_with_lookalike_strangers():
    res = benchmark.run(20, seed=31, lookalike=True)         # strangers share the first name or the surname
    assert res.precision("confirmed") >= 0.9 and benchmark.calibration_error(res.pairs) <= 0.15


def test_a_shorter_form_of_a_name_rules_nothing_out():
    assert name_evidence("helgi sighvatur arnason", "helgi sighvatur", []) > 0
    from panoptes.identity import compare
    group = {"name": {"helgi arnason": 1, "helgi sighvatur arnason": 1}}
    assert compare(group, {"name": {"helgi sighvatur": 1}}, [])[0] > 0
    fuller = {"name": {"hlynur jonsson": 1, "hlynur orn jonsson": 1}}
    assert compare(fuller, {"name": {"hlynur ingi jonsson": 1}}, [])[0] < 0


def test_a_swapped_middle_name_is_someone_else_an_added_one_is_not():
    from panoptes.identity import middle_swapped
    g = "helgi sighvatur arnasson"
    assert name_evidence("helgi arnasson", g, []) > 0                      # left out: fine
    assert name_evidence("helgi sighvatur jon arnasson", g, []) > 0         # added: fine
    assert name_evidence("helgi s arnasson", g, []) > 0                    # an initial of it: fine
    assert name_evidence("helgi jon arnasson", g, []) < 0                  # swapped: someone else
    assert name_evidence("helgi j arnasson", g, []) < 0
    assert middle_swapped(["maria", "bjork"], ["maria", "osk"]) and not middle_swapped(["maria"], ["maria", "osk"])
    r = _named_case("Helgi Sighvatur Árnasson", [
        ("helgiarnasson", "a", "Helgi Jón Árnasson", [("location", "location", "Reykjavik")]),
        ("helgiarnasson", "b", "Helgi Jón Árnasson", []),
        ("garnasson", "c", "Helgi Árnasson", []),
        ("helgisighvatur", "d", "Helgi Sighvatur Jón Árnasson", [])])
    who = resolve(r)
    jon = next(p for p in who.people if p.label == "Helgi Jón Árnasson")
    assert jon.probability < 0.05 and jon.why[0].startswith("a different middle name from the name you gave")
    assert max(who.people, key=lambda p: p.probability).label != "Helgi Jón Árnasson"
    assert any(p.label == "Helgi Sighvatur Jón Árnasson" and p.probability > jon.probability for p in who.people)


def test_letters_and_nicknames():
    from panoptes.sources.phone import username_candidates
    assert fold("Hallsteinn Þór Ólason") == "hallsteinn thor olason"
    assert name_evidence(fold("Hallsteinn Thor Olason"), fold("Hallsteinn Þór Ólason"), []) > 0
    assert "aegirgudmundsson" in username_candidates("Ægir Guðmundsson")
    assert 0 < name_evidence("bill smith", "william smith", []) < name_evidence("william smith", "william smith", [])
    assert name_evidence("siggi jonsson", "sigurdur jonsson", []) > 0
    assert name_evidence("bill smith", "bob smith", []) < 0
