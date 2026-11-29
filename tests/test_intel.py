"""Offline tests for search parsing, name matching, account grouping and template detection."""
from panoptes.models import Entity, Finding
from panoptes.profile import account_kind
from panoptes.search import _decode, parse_links
from panoptes.sources.deep import _tnorm, is_template
from panoptes.sources.social_direct import fold, same_person_name, slugs, social_platform

U = Entity("username", "jdoe")


def test_decode_engine_redirects():
    assert _decode("//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.linkedin.com%2Fin%2Fjdoe&rut=x") == \
        "https://www.linkedin.com/in/jdoe"
    assert _decode("https://r.search.yahoo.com/_ylt=A/RV=2/RE=1/RO=10/RU=https%3a%2f%2fx.com%2fjdoe/RK=2/RS=z") == \
        "https://x.com/jdoe"


def test_parse_links_skips_engine_links():
    page = ('<a href="https://duckduckgo.com/settings">Settings</a>'
            '<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.facebook.com%2Fjane.doe">Jane Doe | Facebook</a>'
            '<a class="result__snippet">Jane Doe is on Facebook. Oslo, Norway</a>')
    res = parse_links(page, "duckduckgo.com")
    assert [r["url"] for r in res] == ["https://www.facebook.com/jane.doe"]
    assert res[0]["title"] == "Jane Doe | Facebook" and "Oslo" in res[0]["snippet"]


def test_names_and_slugs():
    assert fold("Kormákur Þór") == "kormakur thor"
    assert same_person_name("Jane Q. Doe", "Jane Doe") and same_person_name("Doe Jane", "Jane Doe")
    assert not same_person_name("Jane Smith", "Jane Doe") and not same_person_name("Jane", "Jane Doe")
    s = slugs("Jón Páll Sigurðsson", ".")
    assert s[0] == "jon.sigurdsson" and "jon.pall.sigurdsson" in s and "jonsigurdsson" in s
    assert slugs("Madonna", "-") == []
    assert social_platform("https://m.facebook.com/jane.doe") == "Facebook"
    assert social_platform("https://example.com/x") is None


def test_entity_keys_fold_accents_for_names_only():
    assert Entity("name", "Kormákur  Gunnarsson").key() == Entity("name", "kormakur gunnarsson").key()
    assert Entity("username", "Abc").key() == ("username", "abc")


def _acct(title, url):
    return Finding(category="account", title=title, value=url, url=url, source="s", target=U)


def test_account_kinds_by_site_not_by_words():
    assert account_kind(_acct("Steam", "https://steamcommunity.com/id/jdoe")) == "gaming"
    assert account_kind(_acct("GitHub", "https://github.com/jdoe")) == "dev"
    assert account_kind(_acct("Facebook (name match)", "https://www.facebook.com/jane.doe")) == "social"
    # "registered" contains "gist" and a handle can contain "twitch" - neither may decide the kind
    assert account_kind(_acct("Spotify (likely - email registered there)", "https://open.spotify.com/user/jdoe")) == "social"
    assert account_kind(_acct("Possible alt on Tenor", "https://tenor.com/users/twitchfan")) == "social"
    assert account_kind(_acct("Some Forum", "https://forum.example.org/u/jdoe")) == "accounts"


def test_template_detection():
    tpl = _tnorm("Check out zq123's GIFs on Tenor. 0 GIFs", "zq123")
    assert is_template("Check out jdoe's GIFs on Tenor. 42 GIFs", tpl, "jdoe")
    assert not is_template("Jane Doe - illustrator from Oslo", tpl, "jdoe")
