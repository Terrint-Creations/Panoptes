"""Morsels: a description read into clues, searched together, and every candidate scored against all of them."""
from panoptes.detect import parse_all, parse_target
from panoptes.identity import resolve
from panoptes.models import Entity, Finding, Report
from panoptes.morsel import expand, handle_guesses, is_morsel, masked_match, queries, read


def test_a_description_is_read_into_clues():
    c = read("Anna, climbs, around Bergen, went to NTNU, maybe annak_92, born about 1992", year=2026)
    assert c.first == ["Anna"] and c.places == ["Bergen"] and c.schools == ["NTNU"] and c.handles == ["annak_92"]
    assert "climbing" in c.hobbies and c.born == (1990, 1994)
    assert ('Clues: name + hobby', '"Anna" climbing "Bergen"') in queries(c) and "anna1992" in handle_guesses(c)
    c = read("Jonas Weber works at Northwind in Leeds, plays chess, email j***@g***.com, phone +44 20 7946 0958")
    assert c.names == ["Jonas Weber"] and c.work == ["Northwind"] and c.places == ["Leeds"]
    assert c.masked == ["j***@g***.com"] and c.phones and "chess" in c.hobbies
    assert {e.kind for e in c.entities()} == {"name", "phone"}


def test_names_and_companies_are_not_descriptions():
    for v in ("Jane Mary Doe", "Bank of America", "jane@example.com", "https://x.com/jdoe", "Peter Novak"):
        assert not is_morsel(v) and parse_target(v).kind != "clues"
    v = "she is a nurse in Porto, about 30, handle clara.runs"
    assert parse_target(v).kind == "clues"
    assert {str(e) for e in parse_all(v)} >= {"username:clara.runs"} and parse_all(v)[0].kind == "clues"
    assert [e.kind for e in expand([Entity("clues", "maybe jdoe_77 from Oslo")])] == ["clues", "username"]


def test_partial_emails():
    assert masked_match("j***@g***.com", "jane@gmail.com") and not masked_match("j***@g***.com", "jane@yahoo.com")


def test_candidates_are_ranked_against_every_clue():
    clues = Entity("clues", "Anna, around Bergen, born about 1992")
    r = Report(targets=[clues])
    r.entities[clues.key()] = (clues, 0, None)
    r.meta["clues"] = read(clues.value, year=2026).to_dict()
    people = {"a": [("profile", "name", "Anna Kvalheim"), ("location", "location", "Bergen, Norway"),
                    ("profile", "born", "1992")],
              "b": [("profile", "name", "Anna Berg"), ("location", "location", "Lisbon, Portugal")],
              "c": [("profile", "name", "Maria Holm"), ("location", "location", "Bergen")]}
    for site, facts in people.items():
        h = Entity("name", facts[0][2])
        r.entities[h.key()] = (h, 1, "clues → Candidate from the clues")
        url = f"https://{site}.example/{site}"
        r.add(Finding("account", site, url, "accounts", h, 0.9, url))
        for cat, title, value in facts:
            r.add(Finding(cat, f"{site} {title}", value, "platform-intel", h, 0.9, url))
    order = [p.label for p in resolve(r).people]
    assert order[0] == "Anna Kvalheim" and order.index("Anna Berg") < order.index("Maria Holm")
    assert len(order) == 3                                       # nobody is dropped: all are ranked


def test_descriptions_in_other_languages():
    c = read("Anna, býr í Reykjavík, vinnur hjá Marel, fædd um 1990, spilar handbolta", year=2026)
    assert c.places == ["Reykjavík"] and c.work == ["Marel"] and c.born == (1988, 1992) and "handball" in c.hobbies
    c = read("Lars, bor i Bergen, studerer ved NTNU, født 1995, klatring", year=2026)
    assert c.places == ["Bergen"] and c.schools == ["NTNU"] and c.born == (1995, 1995) and "climbing" in c.hobbies


def test_vague_benchmark_floor():
    from panoptes.benchmark import run_vague
    n, top3, top1 = run_vague(20, seed=41, clues=2)
    assert top3 / n >= 0.75 and top1 / n >= 0.5


def test_pasted_email_headers():
    from panoptes.morsel import is_morsel
    h = ("Delivered-To: me@example.org Received: by 2002:a05:6400:1234 with SMTP id abc; Thu, 17 Dec 2026 06:11:58 "
         "Received: from mail.acme-widgets.example (mail.acme-widgets.example [93.184.215.14]) by mx.google.com; "
         "Received: from [192.168.1.20] (unknown [81.19.104.7]) by mail.acme-widgets.example; Thu, 17 Dec 2026 "
         "Return-Path: <jane.roe@acme-widgets.example> From: \"Jane Roe\" <jane.roe@acme-widgets.example> "
         "To: Me <me@example.org> Subject: Invoice 2026-0042 Message-ID: <CAF1234567@mail.acme-widgets.example> "
         "X-Mailer: Thunderbird 128")
    assert is_morsel(h)
    c = read(h)
    assert c.names == ["Jane Roe"] and c.emails == ["jane.roe@acme-widgets.example"]      # not the To: address
    assert c.ips == ["81.19.104.7", "93.184.215.14"]               # nearest the sender first; private ones left out
    assert c.domains == ["acme-widgets.example"] and not c.phones


def test_reading_a_candidate_page_quotes_the_clues_beside_their_name():
    from panoptes.sources.clues import quotes
    c = read("Anna, lives in Tromsø, plays chess, born around 1992", year=2026)
    q = quotes("Anna Kvalheim is a Chess player from Tromso. Born 1991.", "Anna Kvalheim", c)
    assert set(q) == {"chess", "born 1991", "Tromsø"} and "Kvalheim" in q["chess"]
    assert quotes("Tromsø is a city. Chess is a game.", "Anna Kvalheim", c) == {}       # not about her


def test_a_screenshot_bio_is_offered_as_clues():
    from panoptes.sources.imageanalysis import description_lead
    text, said = description_lead("Anna\nLives in Bergen\nClimber · went to NTNU\nborn 1994")
    assert text.startswith("Anna, Lives in Bergen") and "place Bergen" in said and "school NTNU" in said
    assert description_lead("STOP\nMain Street\nNo parking 8-18") is None
    assert "first name" not in description_lead("Jane Roe\nworks at Acme Widgets\nOslo")[1]
