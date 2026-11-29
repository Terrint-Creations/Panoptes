from panoptes.sources.peoplesearch import parse_records, us_phone
from panoptes.sources.registries import _is_month, bare, parse_is_company, registered_in, same_company
from panoptes.sources.whitepages import business_listing, local_number


def test_legal_form_says_which_register():
    assert registered_in("GUSK ehf") == "IS"
    assert registered_in("Equinor ASA") == "NO"
    assert registered_in("Novo Nordisk A/S") == "DK"
    assert registered_in("Nokia Oyj") == "FI"
    assert registered_in("Free Mobile SAS") == "FR"
    assert registered_in("Bunker Studio") is None


def test_register_names_match_exactly():
    assert bare("Novo Nordisk A/S") == "Novo Nordisk"
    assert same_company("GuSk ehf.", "GUSK ehf")
    assert not same_company("GusKat ehf.", "GUSK ehf")       # a longer name isn't the same company


def test_icelandic_company_page():
    page = """<td>Póstfang</td><td>Lögheimili</td><td>Sveitarfélag</td><td>Rekstrarform</td>
    <td>Pósthólf 49<br>270 Mosfellsbær</td><td>Skildingatanga 6<br>102 Reykjavík</td><td>0000<br>Reykjavík</td>
    <td>E1<br>Einkahlutafélag (ehf)</td><h3>Forráðamaður</h3><p>Jane Doe Smith - stjórnarmaður</p>
    <p>Ársreikningur</p><p>Ársreikningur</p>
    <h3>Raunverulegir eigendur</h3><p>Jane Doe Smith</p><th>Fæðingarár/mán</th><th>Búsetuland</th><th>Ríkisfang</th>
    <th>Eignarhlutur</th><th>Tegund eignahalds</th><td>1973-JÚNÍ</td><td>Ísland.</td><td>Ísland</td><td>100%</td>
    <td>Óbeint eignarhald</td>"""
    info = parse_is_company(page)
    assert info["legal_address"] == "Skildingatanga 6, 102 Reykjavík"
    assert info["accounts"] == 2
    (p,) = info["people"]
    assert p["name"] == "Jane Doe Smith" and p["born"] == "1973-06" and p["share"] == "100%"
    assert p["role"] == "board member and beneficial owner"
    assert _is_month("1990-OKT") == "1990-10"


def test_directory_skips_business_listings():
    assert not business_listing("Schmidt Thomas", "Thomas Schmidt")
    assert not business_listing("Maria José García López", "Maria Garcia")
    assert business_listing("Allianz Hauptvertretung Thomas Schmidt", "Thomas Schmidt")
    assert business_listing("allfinanz Regionaldirektion Thomas Schmidt", "Thomas Schmidt")


def test_number_as_dialled_at_home():
    assert local_number("+354 861 6000", "IS") == "8616000"
    assert local_number("+49 30 1234567", "DE") == "0301234567"
    assert local_number("+1 416 555 0100", "CA") == "4165550100"


def test_people_search_cards():
    page = """<div class="record x"><h2><span>Jane Q. Doe</span></h2><span>Known as:</span><span>Jane Quinn Doe</span>
    <span>•</span><span>Jane Smith</span><span>Lives in Boise, ID</span><span>Born June 1976 (50 years old)</span>
    <h3>Phone Numbers:</h3><span>208-699-</span><span>208-353-1000</span><h3>Current Address:</h3>
    <div>1 Main St</div><div>Boise, ID 83702</div><h3>Email Addresses:</h3><span>j</span><span>@yahoo.com</span>
    <span>jane@example.org</span><h3>Family:</h3><span>John Doe</span><span>View Profile Details</span></div>"""
    (r,) = parse_records(page)
    assert r["name"] == "Jane Q. Doe" and r["aliases"] == ["Jane Quinn Doe", "Jane Smith"]
    assert r["born"] == "June 1976" and r["age"] == 50 and r["lives_in"] == "Boise, ID"
    assert r["phones"] == ["208-353-1000"] and r["emails"] == ["jane@example.org"]
    assert r["address"] == "1 Main St, Boise, ID 83702" and r["family"] == ["John Doe"]
    assert us_phone("+1 208 353 1000") == "2083531000" and us_phone("+354 861 6000") is None
