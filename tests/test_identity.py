"""Reading identity from addresses, websites and search results - and keeping infrastructure apart from people."""
from panoptes.models import Entity
from panoptes.sources.domain import _proxy_contact
from panoptes.sources.email import identity_from_address
from panoptes.sources.sitereader import describe, phones
from panoptes.sources.websearch import companies_in, company_site

BASE = dict(source="t", target=Entity("email", "x@example.org"))


def _leads(local, domain):
    return {(f.title, f.value) for f in identity_from_address(local, domain, BASE)}


def test_personal_domain_addresses():
    assert _leads("jane", "janedoe.com") == {("Username from a personal domain", "janedoe"),
                                             ("Name from a personal domain", "Jane Doe")}
    assert ("Name from a personal domain", "Jane Doe") in _leads("doe", "janedoe.com")
    assert _leads("jane.doe", "gmail.com") == {("Name from the address (first.last)", "Jane Doe")}
    assert _leads("info", "acme.com") == set() and _leads("jane", "acme.com") == set()


def test_own_words_on_a_website():
    text = ("I'm a freelance product designer based in Oslo. I run the best little print shop in town, Nordic Press. "
            "Before that I was co-founder of Paper Lab.")
    facts = describe(text)
    assert ("Occupation (own words)", "freelance product designer", "profile") in facts
    assert ("Based in (own words)", "Oslo", "location") in facts
    assert ("Runs / founded (own words)", "Nordic Press", "company") in facts
    assert ("Runs / founded (own words)", "Paper Lab", "company") in facts
    assert phones('<a href="tel:+47 22 33 44 55">call</a>', "Tel: 22 33 44 55") == {"+4722334455"}


def test_companies_named_with_a_person():
    assert companies_in("Jane Doe, managing director of Nordic Press AS and board member at Paper Lab AB", "Jane Doe") \
        == ["Nordic Press AS", "Paper Lab AB"]
    assert companies_in("Nordic Press AS is hiring", "Jane Doe") == []          # the person isn't on the page
    assert company_site("https://nordic-press.no/about", "Nordic Press AS") == "nordic-press.no"
    assert company_site("https://www.instagram.com/nordicpress/", "Nordic Press") is None


def test_registrar_and_host_contacts_are_not_the_owner():
    t = Entity("domain", "janedoe.com")
    assert _proxy_contact({"email": "domains@bighost.net", "org": "BigHost"}, t, {"bighost.net"})
    assert _proxy_contact({"org": "Example Hosting ehf."}, t, set())
    assert not _proxy_contact({"fn": "Jane Doe", "email": "jane@janedoe.com"}, t, {"bighost.net"})


def test_fuller_names_are_the_same_person():
    from panoptes.knowledge import Knowledge, country_of
    kb = Knowledge(0.85)
    kb.add_entity(Entity("name", "Jane Doe"), confidence=0.9)
    assert kb.name_conflict("Jane Doe Smith") is None            # a further surname / patronymic
    assert kb.name_conflict("Jane Mary Doe") is None             # a middle name
    assert kb.name_conflict("Jane Doe S.") is None               # an initial
    assert kb.name_conflict("Jane Doe Photography") is None      # same first two names
    assert kb.name_conflict("John Smith") == "John Smith"        # someone else
    assert country_of("Reykjavik, Iceland") == "IS" and country_of("Oslo") is None


def test_a_site_showing_the_subjects_email_is_tied_to_them():
    from panoptes.knowledge import Knowledge, crosscheck, doubtful_entities
    from panoptes.models import Finding, Report
    me, site = Entity("email", "jane@janedoe.com"), Entity("domain", "acme-studio.com")
    r = Report(targets=[me])
    r.entities = {me.key(): (me, 0, None), site.key(): (site, 2, "x")}
    r.meta["speculative"] = [str(site)]
    r.add(Finding(category="email", title="Email on website", value="jane@janedoe.com", source="site-reader",
                  target=site, confidence=0.85))
    kb = Knowledge(0.85)
    kb.add_entity(me, user_supplied=True)
    crosscheck(r, kb)
    assert str(site) not in doubtful_entities(r)


def test_directory_entries_and_name_origin():
    from panoptes.sources.synthesis import _name_origin
    from panoptes.sources.whitepages import international, parse_entry
    entry = "AD\n\nJane Doe engineer\n555 1234\n555 9876\njane@janedoe.com\nCard\nMain Street 8, 101 Springfield\n"
    info = parse_entry(entry, "Jane Doe")
    assert info["phones"] == ["555 1234", "555 9876"] and info["emails"] == ["jane@janedoe.com"]
    assert info["address"] == "Main Street 8, 101 Springfield" and info["title"] == "engineer"
    assert international("861 6000", "IS") == "+354 861 6000"
    assert _name_origin("Jón Skúlason")[0] == "IS" and _name_origin("Anna Andersson")[0] == "SE"
    assert _name_origin("Mike Johnson") is None


def test_directory_namesakes_with_another_fuller_name():
    from panoptes.knowledge import Knowledge
    from panoptes.sources.whitepages import WhitePagesSource

    class Ctx:
        knowledge = Knowledge(0.85)
    Ctx.knowledge.add_entity(Entity("name", "Jane Doe Brown"), user_supplied=True)
    other = WhitePagesSource._other_fuller_name
    assert other(Ctx, "Jane Doe Smith", "Jane Doe")             # extends the search differently: someone else
    assert not other(Ctx, "Jane Doe Brown", "Jane Doe")         # the subject's own fuller name
    assert not other(Ctx, "Jane Doe", "Jane Doe")


def test_facebook_intro_as_a_visitor_sees_it():
    from panoptes.sources.social_direct import SocialPageReaderSource, facebook_intro
    text = ("Log In\nForgot Account?\nJane Doe Studio\n1.2K followers • 3 following\nPosts\nAbout\nIntro\n"
            "Portraits and product photography for small brands\nPage · Photographer\nOslo, Norway\n+47 22 33 44 55\n"
            "hello@janedoe.com\njanedoe.com\nPhotos\nSee all photos\n")
    info = facebook_intro(text)
    assert info["name"] == "Jane Doe Studio" and info["category"] == "Photographer" and info["place"] == "Oslo, Norway"
    assert info["phones"] == ["+47 22 33 44 55"] and info["emails"] == ["hello@janedoe.com"]
    assert info["sites"] == ["janedoe.com"] and info["followers"] == "1.2K"
    clean = SocialPageReaderSource._clean
    assert clean("https://www.facebook.com/janedoestudio/") == "https://www.facebook.com/janedoestudio/"
    assert clean("https://www.facebook.com/janedoestudio/posts/1") is None
    assert clean("https://www.facebook.com/public/Jane-Doe") is None


def test_directory_namesakes_are_re_judged_later():
    from panoptes.knowledge import Knowledge, crosscheck, doubtful_entities
    from panoptes.models import Finding, Report
    from panoptes.profile import route
    short = Entity("name", "Jane Doe")
    r = Report(targets=[short])
    r.entities = {short.key(): (short, 1, "x")}
    mine = Finding(category="phone", title="Phone (dir listing)", value="+47 1", source="white-pages", target=short,
                   confidence=0.6, data={"listed_name": "Jane Doe Brown"})
    other = Finding(category="phone", title="Phone (dir listing)", value="+47 2", source="white-pages", target=short,
                    confidence=0.6, data={"listed_name": "Jane Doe Smith"})
    r.add(mine)
    r.add(other)
    kb = Knowledge(0.85)
    kb.add_entity(Entity("name", "Jane Doe Brown"), user_supplied=True)
    crosscheck(r, kb)
    assert other.data.get("namesake") and not mine.data.get("namesake")
    assert str(short) not in doubtful_entities(r)               # the searched name itself stays the subject's
    assert route(other, set()) == "unverified" and route(mine, set()) != "unverified"
