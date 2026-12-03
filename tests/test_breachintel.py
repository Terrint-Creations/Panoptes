"""Offline tests: breach explanations, exposure inference, new target types, comparison and exports."""
import asyncio
import xml.etree.ElementTree as ET
from types import SimpleNamespace

import pytest

from panoptes import breachintel as bi
from panoptes.compare import compare, to_markdown as diff_markdown
from panoptes.correlate import correlate
from panoptes.detect import detect_kind, parse_target, valid_vin, wallet_chain
from panoptes.models import Entity, Finding, Report
from panoptes.profile import build_profile
from panoptes.report import breach_html, to_csv, to_graphml, to_html, to_markdown
from panoptes.sources import SOURCES
from panoptes.sources.exposure import ExposureInferenceSource, claimed_data, hudson_domain
from panoptes.sources.leakdb import record_findings

E = Entity("email", "jane@example.com")
U = Entity("username", "jdoe")
HIBP = [
    {"Name": "Examplr", "Title": "Examplr", "Domain": "examplr.com", "BreachDate": "2012-05-05", "PwnCount": 164611595,
     "Description": "In May 2012, <b>Examplr</b> had data exposed. Passwords were stored as SHA1 hashes without salt.",
     "DataClasses": ["Email addresses", "Passwords"], "IsVerified": True},
    {"Name": "ExamplrScrape", "Title": "Examplr Scraped Data (2021)", "Domain": "examplr.com", "BreachDate": "2021-04-08",
     "PwnCount": 125698496, "Description": "Scraped.", "DataClasses": ["Email addresses", "Names", "Job titles"],
     "IsVerified": True},
    {"Name": "BigStealer", "Title": "Big Stealer Logs", "Domain": "", "BreachDate": "2024-02-01", "PwnCount": 5,
     "Description": "", "DataClasses": ["Email addresses", "Passwords"], "IsVerified": True, "IsStealerLog": True},
    {"Name": "Hoax", "Title": "Hoax", "Domain": "hoax.com", "BreachDate": "2020-01-01", "DataClasses": ["Passwords"],
     "IsFabricated": True}]
XON = [{"breachID": "Examplr-2012", "breachedDate": "2012-06-01T00:00:00+00:00", "domain": "examplr.com",
        "exposedData": ["Usernames", "Passwords"], "passwordRisk": "easytocrack", "exposedRecords": 1, "verified": True,
        "industry": "Social", "exposureDescription": "x"},
       {"breachID": "Shoply", "breachedDate": "2019-01-01T00:00:00+00:00", "domain": "shoply.net", "verified": True,
        "exposedData": ["Phone numbers", "Email addresses"], "exposedRecords": 20000, "exposureDescription": "y"}]


@pytest.fixture(autouse=True)
def catalogue():
    before = bi._catalogue
    cat = bi.use(bi.build(HIBP, XON))
    yield cat
    bi._catalogue = before


def breach(value, target=E, source="a", conf=0.9, **data):
    return Finding(category="breach", title="Data breach", value=value, source=source, target=target, confidence=conf,
                   data=data)


def report(*findings, target=E):
    r = Report(targets=[target])
    r.entities[target.key()] = (target, 0, None)
    for f in findings:
        r.add(f)
    return r


def test_catalogue_merges_lists_and_picks_the_right_breach(catalogue):
    assert len(catalogue.entries) == 4                              # hoax dropped, XON's copy merged
    assert catalogue.lookup("Examplr.com", "2012-06")["name"] == "Examplr"
    assert catalogue.lookup("examplr.com", "2021-05")["name"] == "ExamplrScrape"
    assert catalogue.lookup("examplr.com", "2016-01") is None       # years from either: a different, unknown breach
    assert catalogue.lookup("Examplr-2012")["name"] == "Examplr" and catalogue.lookup("Nowhere.org", "2020") is None
    e = catalogue.lookup("Examplr")
    assert e["types"][0] == "passwords" and "usernames" in e["types"] and e["passwords"] == "unsalted SHA-1, crackable"


def test_explains_what_where_when_and_how_sure():
    r = report(breach("Examplr", date="2012"))
    f = next(iter(r.findings.values()))
    assert f.data["certainty"] == "likely" and f.data["when"] == "May 2012" and "examplr.com" in f.data["where"]
    assert "likely leaked: passwords (unsalted SHA-1, crackable), usernames, email addresses" in f.data["summary"]
    assert "164.6 million accounts" in f.data["summary"] and f.data["severity"] == "high"
    r.add(breach("Examplr", source="b", leaked_fields=["email", "phone"]))     # a leaked record: now confirmed
    assert len(r.findings) == 1 and f.data["certainty"] == "confirmed"
    assert f.data["leaked"] == ["phone numbers", "email addresses"] and "passwords" in f.data["likely_leaked"]


def test_undocumented_leaks_say_so_and_never_invent_contents():
    f = next(iter(report(breach("Tinyforum", provider_fields=["password", "dob"])).findings.values()))
    assert f.data["certainty"] == "unknown" and "likely_leaked" not in f.data
    assert "isn't documented" in f.data["summary"] and "dates of birth" in f.data["summary"]
    s = next(iter(report(breach("Big Stealer Logs")).findings.values()))
    assert "infected with password-stealing malware" in s.data["where"]


@pytest.mark.parametrize("text,expected", [
    ("accompanied by plain text passwords", "in plain text"), ("passwords stored in plain text", "in plain text"),
    ("an encrypted password and a password hint in plain text", None),
    ("the password cryptography was poor and many were resolved back to plain text", None),
    ("passwords stored as bcrypt hashes", "hashed with bcrypt, slow to crack"),
    ("passwords stored as salted MD5 hashes", "salted MD5, crackable"), ("names and phone numbers", None)])
def test_password_storage(text, expected):
    assert bi.password_storage(text) == expected


def test_leaked_records_name_fields_but_never_keep_secrets():
    rec = {"email": "jane@example.com", "name": "Jane Doe", "password": "hunter2", "phone": "", "id": 4}
    fs = record_findings("dehashed", E, "Examplr.com", rec, "2012-06")
    assert fs[0].value == "Examplr" and set(fs[0].data["leaked_fields"]) == {"email", "name", "password"}
    assert "hunter2" not in repr([f.to_dict() for f in fs])


def test_saved_cases_keep_the_explanation_without_the_catalogue():
    r = report(breach("Examplr", date="2012"))
    before = next(iter(r.findings.values())).data["summary"]
    bi.use([])
    again = next(iter(Report.from_dict(r.to_dict()).findings.values()))
    assert again.data["summary"] == before


def test_insights_profile_and_reports_carry_the_explanation():
    r = report(breach("Examplr", date="2012-05-05"), breach("Shoply", source="b"))
    texts = {f.title: f.value for f in correlate(r) if f.category == "insight"}
    assert "passwords: Examplr (2012)" in texts["What was leaked"] and "phone numbers: Shoply" in texts["What was leaked"]
    assert "Examplr" in texts["Passwords to consider compromised"]
    items = [i for s in build_profile(r, final=True).sections if s.key == "exposure" for i in s.items]
    assert any("likely leaked: passwords" in i.value for i in items)
    for text in (breach_html(r), to_html(r), to_markdown(r), to_csv(r)):
        assert "Examplr" in text and "phone numbers" in text and "unsalted SHA-1" in text
    assert breach_html(report()) == ""
    nasty = breach("<script>alert(1)</script>")
    assert "<script>" not in breach_html(report(nasty))


def test_username_leaks_stay_unconfirmed():
    r = report(breach("Examplr", target=U, conf=0.6), target=U)
    ins = [f for f in correlate(r) if f.category == "insight"]
    assert any(f.title == "What was leaked (unconfirmed)" and f.data["severity"] == "low" for f in ins)
    assert not any(f.title == "Passwords to consider compromised" for f in ins)


def infer(r, **shared):
    ctx = SimpleNamespace(shared=shared)

    async def once(_k, factory):
        return bi.catalogue()
    ctx.once = once
    return asyncio.run(ExposureInferenceSource().finalize(ctx, r))


def account(url, target=U, **data):
    return Finding(category="account", title="Site", value=url, url=url, source="accounts", target=target, confidence=0.9,
                   data=data)


def test_possible_exposure_respects_dates_and_negative_answers():
    assert {f.value for f in infer(report(account("https://www.examplr.com/jdoe", created="2015-01-01"), target=U))} == \
        {"Examplr Scraped Data (2021)"}                             # made after the 2012 breach
    r = report(account("shoply.net", target=E))
    out = infer(r)
    assert [f.value for f in out] == ["Shoply"] and out[0].confidence <= 0.5
    assert infer(r, **{"xon-checked": {E.value}}) == []             # that database was asked and said no
    assert infer(report(account("shoply.net", target=E), breach("Shoply", catalogue="Shoply"))) == []
    kept = r.add(out[0])[0]
    assert kept.data["certainty"] == "possible" and "likely_leaked" not in kept.data


def test_ransom_statements_and_stealer_report():
    assert claimed_data("We provide financial records and employee benefits software to patients.") == []
    assert "employee records" in claimed_data("120 GB of data was exfiltrated: employee files, passports.")
    f = hudson_domain(Entity("domain", "example.com"), {"employees": 2, "users": 9, "data": {
        "employees_urls": [{"occurrence": 3, "url": "https://sso.example.com"}]}}, "hudsonrock")
    assert "sso.example.com" in f.data["summary"] and hudson_domain(E, {}, "x") is None


def test_new_target_types():
    assert detect_kind("CVE-2021-44228") == "cve" and parse_target("cve-2021-44228").value == "CVE-2021-44228"
    assert parse_target("as13335") == Entity("asn", "AS13335") and parse_target("ASN 13335") == Entity("asn", "AS13335")
    assert detect_kind("d41d8cd98f00b204e9800998ecf8427e") == "hash"
    assert detect_kind("1HGCM82633A004352") == "vin" and not valid_vin("1HGCM82633A004353")
    assert detect_kind("verylongusername1") == "username" and detect_kind("assassin99") == "username"
    assert wallet_chain("TJRyWwFs9wTFGZg3JbrVriFbNfCug5tDeC") == "Tron" and detect_kind("jane.eth") == "crypto"
    assert wallet_chain("thisisaverylongplainusernamewithoutdigitsorcaps") is None
    for kind in ("hash", "cve", "asn", "vin"):
        assert any(kind in s.kinds for s in SOURCES), kind
    assert len({s.name for s in SOURCES}) == len(SOURCES)


def test_compare_tells_new_from_unchecked():
    old = report(account("https://a.com/x", target=E), breach("Shoply"),
                 Finding("profile", "GitHub bio", "old", "github", E))
    new = report(account("https://a.com/x", target=E), breach("Examplr"),
                 Finding("profile", "GitHub bio", "new", "github", E))
    d = compare(old, new)
    assert [f.value for f in d.added] == ["Examplr"] and [f.value for f in d.gone] == ["Shoply"]
    assert [(o.value, n.value) for o, n in d.changed] == [("old", "new")]
    assert "likely leaked: passwords" in diff_markdown(d)
    quiet = compare(old, report(account("https://a.com/x", target=E)))
    assert [f.value for f in quiet.not_checked] and not quiet.gone
    assert compare(old, old).empty


def test_graphml_is_wellformed():
    r = report(breach("A & <B> \x01"), account('https://a.com/"x"', target=E))
    assert ET.fromstring(to_graphml(r).encode("utf-8")).tag.endswith("graphml")
