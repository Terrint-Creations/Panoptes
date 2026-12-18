"""Questions about a case are answered from its findings, with their sources."""
from panoptes.ask import ask
from panoptes.models import Entity, Finding, Report
from panoptes.profile import build_profile


def _profile():
    t = Entity("username", "jdoe_test")
    r = Report(targets=[t])
    r.entities[t.key()] = (t, 0, None)
    url = "https://site.example/jdoe_test"
    r.add(Finding("account", "Site", url, "accounts", t, 0.95, url))
    r.add(Finding("location", "Site location", "Bergen, Norway", "platform-intel", t, 0.9, url))
    r.add(Finding("profile", "Site employer", "Acme Widgets", "platform-intel", t, 0.85, url))
    r.add(Finding("profile", "Site born", "1990", "platform-intel", t, 0.85, url))
    r.add(Finding("profile", "Site languages", "Norwegian", "platform-intel", t, 0.85, url))
    return build_profile(r, final=True)


def test_questions():
    p = _profile()
    assert [it.value for it in ask(p, "where does she live?").items][:1] == ["Bergen, Norway"]
    assert "Acme Widgets" in [it.value for it in ask(p, "where does she work?").items]
    born = [it.value for it in ask(p, "when was she born?").items]
    assert born[0].startswith("1990 (about") and born[1:] == ["1990"]   # the verdict, then the source; not 'languages'
    assert ask(p, "what is her favourite colour?").items == []
    assert "Nothing in this case answers" in ask(p, "pets?").text()
