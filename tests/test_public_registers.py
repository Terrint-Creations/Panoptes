"""Offline, invented registry rows. Exercise the registered sources through their real HTTP boundary."""
import asyncio
import io
import zipfile

import httpx
import pytest

from panoptes.detect import parse_all, parse_target
from panoptes.health import OWN_PROBES
from panoptes.models import Entity
from panoptes.sources import Context, get_source
from panoptes.sources.address_registers import country_query
from panoptes.sources.iceland_open import LICENCES, TOUR, city_rows
from panoptes.sources.uk_fleet import PAGE, latest


class Fixture:
    once = Context.once
    knowledge = None

    def __init__(self, respond):
        self.respond, self.requests = respond, []
        self.shared, self._locks, self.partial = {}, {}, set()

    async def get(self, url, **kwargs):
        params = kwargs.get("params", {})
        self.requests.append((url, params))
        result = self.respond(url, params)
        data = {"json": result} if isinstance(result, dict) else {"content": result}
        return httpx.Response(200, request=httpx.Request("GET", url), **data)

    def progress(self, *args):
        pass

    def log(self, *args):
        pass


async def read(ctx, source, kind, value):
    assert source in OWN_PROBES
    return [f async for f in get_source(source).search(Entity(kind, value), ctx)]


def run(ctx, source, kind, value):
    return asyncio.run(read(ctx, source, kind, value))


def tr(*cells):
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


def test_explicit_targets_survive_clue_detection():
    for prefix in ("address", "place", "location"):
        value = f"{prefix}:Prófgata 17, 101 Reykjavík"
        assert parse_target(value) == Entity("location", "Prófgata 17, 101 Reykjavík")
        assert parse_all(value) == [parse_target(value)]
    assert parse_target("company:Test Travel ehf.").kind == "company"
    assert parse_target("ship:GB:TEST 42").value == "GB:TEST 42"
    assert parse_target("landnr:123456") == Entity("parcel", "123456")
    assert parse_target("license:IS-901") == Entity("licence", "IS-901")


def test_licence_history_alias_domain_and_no_identifier():
    def response(url, params):
        if "nidurfelld" in url:
            return tr("Test Tours ehf.", "Example Tours", "private-id", "Change", "12.04.2020", "TEST1")
        return tr("TEST2", "private-id", '<a href="https://www.example.is">Test Tours ehf.</a>',
                  "Example Tours", "Testgata 7", "101 Testvík", "14.04.2020")
    ctx = Fixture(response)
    hits = run(ctx, "is-tourism", "company", "Example Tours")
    assert len(hits) == 4 and {f.data["status"] for f in hits} == {"cancelled", "listed as valid"}
    assert {f.data["date"] for f in hits} == {"2020-04-12", "2020-04-14"}
    assert "private-id" not in str(hits)
    assert len(run(ctx, "is-tourism", "domain", "example.is")) == 2
    assert not run(ctx, "is-tourism", "domain", "otherexample.is")
    assert not run(ctx, "is-tourism", "company", "Test")
    assert len(run(ctx, "is-tourism", "licence", "TEST2")) == 2
    assert not run(ctx, "is-tourism", "licence", "TEST")
    assert len(ctx.requests) == len(LICENCES)
    assert all(url.startswith(TOUR) and not params for url, params in ctx.requests)


def test_race_name_not_sent_and_swapped_middle_excluded():
    def result(name):
        return tr("2", "02:10:00", "", "101", name, "1980", "F", "IS")
    ctx = Fixture(lambda *_: result("Anna Dóra Testsdóttir") + result("Anna María Testsdóttir"))
    rows = run(ctx, "reykjavik-races", "name", "Anna Dóra Testsdóttir")
    assert len(rows) == 3 and all("María" not in f.value and f.confidence < .5 for f in rows)
    assert all(not f.pivots and f.category == "record" for f in rows)
    assert "Anna" not in str(ctx.requests)


def test_transport_multiple_roles_and_partial_failure():
    def response(url, params):
        if "flugrekenda" in url:
            return tr("IS-901", "Testair ehf.", "Freight", "Testvík", "000")
        if "oekuskolar" in url:
            return tr("Testair ehf.", "www.example.is")
        if "declared" in url:
            return "Unavailable"
        return tr("Testair ehf.", "IS.ATO-901")
    ctx = Fixture(response)
    rows = run(ctx, "is-transport", "company", "Testair ehf.")
    assert len(rows) == 3 and ctx.partial
    from panoptes.profile import data_facts
    assert not any(data_facts(f) for f in rows)
    assert len(run(ctx, "is-transport", "domain", "example.is")) == 1
    assert len(run(ctx, "is-transport", "licence", "is.ato-901")) == 1


def test_city_pages_indexed_once_when_concurrent():
    def response(url, params):
        n = params["resultOffset"]
        row = {"OBJECTID": n + 1, "HEITI": "Testskóli", "HEIMILISFANG": f"Testgata {n + 1}"}
        return {"features": [{"attributes": row}], "exceededTransferLimit": n == 0}
    ctx = Fixture(response)

    async def go():
        return await asyncio.gather(*(read(ctx, "reykjavik-records", "company", "Testskoli") for _ in range(3)))
    hits = asyncio.run(go())
    assert all(len(rows) == 4 for rows in hits)
    assert len(ctx.requests) == 4
    assert all("Testskoli" not in str(call) for call in ctx.requests)


def test_city_pagination_guard():
    ctx = Fixture(lambda *_: {"features": [{"attributes": {"OBJECTID": 1}}], "exceededTransferLimit": True})

    async def go():
        return [r async for r in city_rows(ctx, "test", "HEITI")]
    with pytest.raises(ValueError, match="same page"):
        asyncio.run(go())


def test_parcel_join_uses_number_suffix_postcode_and_land_id():
    def response(url, p):
        if "MapServer" in url:
            assert p["where"] == "LANDNR=123"
            return {"features": [{"attributes": {"OBJECTID": 1, "LANDNR": 123, "TNRM": "A"}}]}
        if "Landeignaskra" in p["typeNames"]:
            assert p["cql_filter"] == "LANDEIGN_NR=123"
            return {"features": [{"properties": {"LANDEIGN_NR": 123, "LANDEIGN_SKRAD_STAERD": 500,
                                                  "LANDEIGN_MAELD_STAERD": 510}},
                                 {"properties": {"LANDEIGN_NR": 456}}]}
        row = dict(HEITI_NF="Testgata", HUSNR=5, BOKST="A", LANDNR=123, POSTNR=101, SVFNR="0000", HNITNUM=1)
        return {"features": [{"properties": dict(row, **change)} for change in (
            {}, {"HUSNR": 50}, {"BOKST": "B"}, {"POSTNR": 102}, {"SVFNR": "1000"})]}
    ctx = Fixture(response)
    hits = run(ctx, "is-land", "location", "Testgata 5A, 101 Reykjavík")
    assert len(hits) == 4
    assert any("registered 500" in f.value and "measured 510" in f.value for f in hits)
    from panoptes.models import Report
    from panoptes.correlate import correlate
    report = Report([hits[0].target])
    for hit in hits:
        report.add(hit)
    assert not any(f.title == "Address" for f in correlate(report))
    assert not any("456" in f.value for f in hits)
    assert not run(ctx, "is-land", "location", "Test%gata 5A, Iceland")
    assert len(ctx.requests) == 4


def test_land_number_with_and_without_a_street_address():
    def response(url, p):
        if "MapServer" in url:
            return {"features": []}
        if "Landeignaskra" in p["typeNames"]:
            return {"features": [{"properties": {"LANDEIGN_NR": 123}}]}
        assert p["cql_filter"] == "LANDNR=123"
        return {"features": [{"properties": dict(LANDNR=123, HNITNUM=n, HEITI_NF="Testgata", HUSNR=n)}
                             for n in (1, 2)]}
    ctx = Fixture(response)
    rows = run(ctx, "is-land", "parcel", "123")
    assert len(rows) == 3 and sum(f.category == "geo" for f in rows) == 2
    with pytest.raises(ValueError):
        run(ctx, "is-land", "parcel", "123 or 456")
    assert len(ctx.requests) == 4


@pytest.mark.parametrize("text,cc", [("Testgata 5", "IS"), ("Testgate 5, Norway", "NO"),
                                      ("12 rue du Test, France", "FR"), ("SW1A 2AA", "GB"),
                                      ("Test 12, Netherlands", "NL"), ("Test Road 12", "")])
def test_country_selection(text, cc):
    assert country_query(text)[0] == cc


def test_address_search_disallows_fuzzy_house_number_and_handles_missing_fields():
    def response(url, params):
        if "pdok" in url:
            row = dict(straatnaam="Dam", huis_nlt="1", woonplaatsnaam="Teststad", weergavenaam="Dam 1",
                       gekoppeld_perceel=["Test-123"])
            return {"response": {"docs": [dict(row, huis_nlt="10"), row]}}
        if "geopf" in url:
            p = dict(type="housenumber", city="Testville", postcode="00000", label="5 Avenue Test", id="X")
            return {"features": [{"properties": dict(p, name=name)} for name in ["50 Avenue Test", "5 Avenue Test"]]}
        raise AssertionError(url)
    ctx = Fixture(response)
    nl = run(ctx, "address-registers", "location", "Dam 1, Teststad, Netherlands")
    assert len(nl) == 1 and "Test-123" in nl[0].value
    assert len(run(ctx, "address-registers", "location", "5 Avenue Test, Testville, France")) == 1
    assert not run(ctx, "address-registers", "location", "5 Avenue Test, Other, France")


def test_vessel_publication_order_and_multiple_licences():
    base = "https://assets.publishing.service.gov.uk/media/abc/"
    page = " ".join(base + k + ".xlsx" for k in ("New_Under_10m", "New_Over_10m", "Old_under_10m"))
    assert latest(page)["under"] == base + "New_Under_10m.xlsx"
    def response(url, params):
        if url == PAGE:
            return page
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("xl/sharedStrings.xml", "<sst><si><t>Vessel name</t></si><si><t>Port letters and number</t></si>"
                       "<si><t>Test Ship</t></si><si><t>TT42</t></si></sst>")
            z.writestr("xl/worksheets/sheet1.xml", '<sheet xmlns="urn:test"><row><c r="D5" t="s"><v>1</v></c>'
                       '<c r="E5" t="s"><v>0</v></c></row>' + "".join(
                       f'<row><c r="D{i}" t="s"><v>3</v></c><c r="E{i}" t="s"><v>2</v></c>'
                       f'<c r="Q{i}"><v>{i}</v></c></row>' for i in (6, 7)) + '</sheet>')
        return out.getvalue()
    ctx = Fixture(response)
    found = run(ctx, "uk-fleet", "ship", "GB:TT 42")
    assert {f.data["category"] for f in found} == {"6", "7"}
    assert all(f.confidence < .8 for f in run(ctx, "uk-fleet", "ship", "Test Ship"))
    assert not run(ctx, "uk-fleet", "ship", "Test")
    assert not run(ctx, "uk-fleet", "ship", "IS:TT42")
    assert len(ctx.requests) == 3


def test_land_and_licence_brief():
    from panoptes.brief import build_brief
    from panoptes.models import Finding, Report
    from panoptes.profile import build_profile
    target = Entity("licence", "IS-901")
    r = Report([target])
    r.entities[target.key()] = target, 0, None
    r.add(Finding("record", "Air operator (Iceland)", "Testair", "is-transport", target, .95))
    brief = build_brief(build_profile(r))
    assert brief.who == "Licence IS-901" and brief.facts[0][1] == "Testair"
    assert not brief.missing


def test_locked_log_keeps_current_record_and_retries_later(tmp_path, monkeypatch):
    import logging
    from panoptes.engine import _SearchLog
    log = tmp_path / "test.log"
    handler = _SearchLog(log, maxBytes=5, backupCount=1)
    calls = []

    def locked(*args):
        calls.append(1)
        raise PermissionError("In use")

    monkeypatch.setattr(handler, "rotate", locked)
    try:
        for text in ("first", "second", "third"):
            handler.emit(logging.makeLogRecord({"msg": text}))
    finally:
        handler.close()
    assert log.read_text().splitlines() == ["first", "second", "third"]
    assert len(calls) == 1
