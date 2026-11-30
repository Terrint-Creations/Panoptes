"""Nothing Panoptes downloads or runs should look like, or be, malware: download sources, Defender verdicts, and
how the local browser is started."""
import pytest

from panoptes import browser, components

CLEAN = "Scan starting...\nScan finished.\nScanning C:/x/browser.zip found no threats.\n"
FLAGGED = ("Scan starting...\nScan finished.\nScanning C:/x/browser.zip found 1 threats.\n\n"
           "Threat                  : Virus:DOS/EICAR_Test_File\nResources               : 1 total\n")
FAILED = "Scan starting...\nCmdTool: Failed with hr = 0x80508023.\n"


def test_defender_verdicts():
    assert components._verdict(CLEAN, "x") is True
    assert components._verdict(FAILED, "x") is None          # couldn't scan is not the same as clean or infected
    with pytest.raises(components.UnsafeDownload, match="EICAR"):
        components._verdict(FLAGGED, "x")


@pytest.mark.parametrize("url", ["http://storage.googleapis.com/a.zip", "https://storage.googleapis.com.evil.io/a.zip",
                                 "https://example.com/chrome-win64.zip", "file:///C:/chrome.zip"])
def test_unexpected_download_sources_are_refused(url):
    with pytest.raises(components.UnsafeDownload):
        components._check_source(url, components.CFT_HOSTS)


def test_expected_download_source_is_allowed():
    components._check_source("https://storage.googleapis.com/chrome-for-testing-public/1/win64/chrome-win64.zip",
                             components.CFT_HOSTS)


def test_extensions_only_go_into_the_panoptes_browser(tmp_path, monkeypatch):
    monkeypatch.setattr(components, "COMP_DIR", tmp_path / "components")
    own = tmp_path / "components" / "browser" / "chrome-win64" / "chrome.exe"
    own.parent.mkdir(parents=True)
    own.write_bytes(b"")
    ext = tmp_path / "ext"
    ext.mkdir()
    (ext / "manifest.json").write_text("{}")
    not_ext = tmp_path / "empty"
    not_ext.mkdir()
    assert browser.extensions_for(str(own), [str(ext), str(not_ext)]) == [str(ext)]
    system = tmp_path / "Program Files" / "Google" / "Chrome" / "Application" / "chrome.exe"
    assert browser.extensions_for(str(system), [str(ext)]) == []


def test_browser_is_never_concealed():
    import inspect
    src = inspect.getsource(browser)
    assert "DisableLoadExtensionCommandLineSwitch" not in src
    assert "SetLayeredWindowAttributes" not in src and "WS_EX_TRANSPARENT" not in src


def test_tor_is_never_downloaded_behind_the_users_back(tmp_path, monkeypatch):
    import asyncio
    import types
    from panoptes import tor
    monkeypatch.setattr(components, "COMP_DIR", tmp_path / "components")
    monkeypatch.setattr(tor, "TOR_DIR", tmp_path / "legacy")
    monkeypatch.setattr(tor.shutil, "which", lambda name: None)
    monkeypatch.setattr(tor, "_port_open", lambda port: False)
    logs = []

    async def once(key, fn):
        return await fn()
    ctx = types.SimpleNamespace(config={}, log=lambda m, *a: logs.append(m), once=once,
                                client=object())          # any network use would fail on this
    assert asyncio.run(tor.ensure_tor(ctx)) is None
    assert any("no Tor found" in m for m in logs)
    assert not (tmp_path / "components").exists() and not (tmp_path / "legacy").exists()


def test_exiftool_is_never_downloaded_behind_the_users_back(tmp_path, monkeypatch):
    import asyncio
    import types
    from panoptes.sources import imageanalysis
    monkeypatch.setattr(components, "COMP_DIR", tmp_path / "components")
    monkeypatch.setattr(imageanalysis, "TOOLS", tmp_path / "tools")
    monkeypatch.setattr("shutil.which", lambda name: None)
    monkeypatch.setattr("os.path.exists", lambda p: False)
    logs = []

    async def once(key, fn):
        return await fn()

    async def no_network(*a, **k):
        raise AssertionError("nothing may be downloaded")
    ctx = types.SimpleNamespace(log=lambda m, *a: logs.append(m), once=once, get=no_network)
    assert asyncio.run(imageanalysis.ensure_exiftool(ctx)) is None
    assert any("ExifTool" in m for m in logs) and not (tmp_path / "tools").exists()
