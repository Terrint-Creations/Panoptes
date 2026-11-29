"""Optional components: sizes, install state, removal, and which browser Panoptes drives."""
import json

from panoptes import components


def test_human_sizes():
    assert components.human(512) == "512 B"
    assert components.human(1536) == "1.5 KB"
    assert components.human(734003200) == "700 MB"
    assert components.human(2.5 * 1024 ** 3) == "2.5 GB"


def test_status_and_remove(tmp_path, monkeypatch):
    monkeypatch.setattr(components, "COMP_DIR", tmp_path)
    comp = components.BrowserComponent()
    assert not comp.installed() and comp.executable() is None
    exe = tmp_path / "browser" / "chrome-win64" / "chrome.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"x" * 4096)
    (tmp_path / "browser" / "component.json").write_text(json.dumps({"installed": True, "version": "1.2.3",
                                                                      "exe": "chrome-win64/chrome.exe"}))
    st = comp.status()
    assert st.installed and st.version == "1.2.3" and st.size >= 4096
    assert comp.executable() == str(exe)
    comp.remove()
    assert not comp.installed() and not (tmp_path / "browser").exists()


def test_engine_choice_follows_settings(tmp_path, monkeypatch):
    from panoptes import browser
    from panoptes.config import Config
    monkeypatch.setattr(components, "COMP_DIR", tmp_path)
    assert browser.engine_choice(Config({})) == "system"                   # nothing installed
    (tmp_path / "browser").mkdir()
    (tmp_path / "browser" / "component.json").write_text(json.dumps({"installed": True, "exe": "x"}))
    assert browser.engine_choice(Config({})) == "panoptes"                 # installed: used by default
    assert browser.engine_choice(Config({"browser_engine": "system"})) == "system"


def test_geoclip_component_goes_last_on_the_path(tmp_path, monkeypatch):
    import sys
    monkeypatch.setattr(components, "COMP_DIR", tmp_path)
    g = components.GeoClipComponent()
    (tmp_path / "geoclip" / "site").mkdir(parents=True)
    (tmp_path / "geoclip" / "component.json").write_text(json.dumps({"installed": True}))
    monkeypatch.setattr(sys, "path", list(sys.path))
    assert g.activate()
    assert sys.path[-1] == str(tmp_path / "geoclip" / "site")             # never shadows Panoptes' own packages
