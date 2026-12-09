"""Local browser search, dedicated logins and the URL heuristics behind social discovery."""
import asyncio
import base64

from panoptes.search import _decode, parse_links
from panoptes.sources.social_direct import profile_shaped


def test_bing_ck_links_are_decoded():
    target = "https://example.org/people/jane"
    token = "a1" + base64.urlsafe_b64encode(target.encode()).decode().rstrip("=")
    assert _decode(f"https://www.bing.com/ck/a?!&&p=abc&u={token}&ntb=1") == target


def test_parse_links_skips_engine_pages():
    page = ('<a href="https://search.brave.com/settings">Settings</a>'
            '<a href="https://example.org/a">Example result title</a> some snippet text')
    links = parse_links(page, "search.brave.com")
    assert [x["url"] for x in links] == ["https://example.org/a"]


def test_profile_shaped():
    assert profile_shaped("https://www.facebook.com/zuck")
    assert profile_shaped("https://www.linkedin.com/in/jane-doe")
    assert profile_shaped("https://www.youtube.com/@someone")
    assert not profile_shaped("https://www.facebook.com/page/videos/123")
    assert not profile_shaped("https://www.pinterest.com/pin/123/")
    assert not profile_shaped("https://x.com/user/status/1")
    assert not profile_shaped("https://www.instagram.com/popular/jane-doe/")


def test_dedicated_login_cookies(tmp_path, monkeypatch):
    from panoptes import config, sessions
    monkeypatch.setattr(config, "CONFIG_FILE", tmp_path / "config.toml")
    monkeypatch.setattr(sessions, "FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(sessions, "_cache", None)
    monkeypatch.setattr(sessions, "_dedicated", None)
    monkeypatch.setenv("PANOPTES_FACEBOOK_C_USER", "100")
    monkeypatch.setenv("PANOPTES_FACEBOOK_XS", "abc")
    assert sessions.cookie_for("https://www.facebook.com/someone") == "c_user=100; xs=abc"
    assert sessions.cookie_for("https://m.facebook.com/x") == "c_user=100; xs=abc"
    assert sessions.cookie_for("https://www.linkedin.com/in/x") is None     # only one of the pair would be useless
    assert sessions.cookie_for("https://evil-facebook.com/") is None        # never sent to another site


def test_websocket_frames_roundtrip():
    from panoptes.browser import _WebSocket

    class Sink:
        def __init__(self):
            self.data = b""

        def write(self, b):
            self.data += b

        async def drain(self):
            pass

    async def run():
        sink = Sink()
        ws = _WebSocket(None, sink)
        msg = '{"id": 1, "method": "Page.navigate"}' * 200          # > 126 bytes: extended length
        await ws.send(msg)
        # unmask what was sent and read it back through recv()
        frame = sink.data
        n = int.from_bytes(frame[2:4], "big")
        mask, payload = frame[4:8], frame[8:8 + n]
        plain = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
        reader = asyncio.StreamReader()
        reader.feed_data(bytes([0x81, 126]) + n.to_bytes(2, "big") + plain)
        return await _WebSocket(reader, sink).recv()

    assert asyncio.run(run()) == '{"id": 1, "method": "Page.navigate"}' * 200


def test_engines_learn_their_patience_and_remember_it(tmp_path, monkeypatch):
    from panoptes import config, search
    monkeypatch.setattr(config, "CACHE_DIR", tmp_path)
    for name in ("_recent", "_limit", "_breaker", "_strikes"):
        monkeypatch.setattr(search, name, {})
    monkeypatch.setattr(search, "_health_loaded", True)
    for _ in range(10):
        search._asked("browser:x")
    search._breaker["browser:x"] = 9e12
    search._learn_block("browser:x")                     # a captcha after 10 queries in a quarter-hour
    assert search._limit["browser:x"] == 7 and search._full("browser:x")
    assert not search._full("browser:y")                 # an engine that never refused has no limit
    monkeypatch.setattr(search, "_limit", {})
    monkeypatch.setattr(search, "_breaker", {})
    monkeypatch.setattr(search, "_health_loaded", False)
    search._health_load()                                # a restart remembers both
    assert search._limit["browser:x"] == 7 and search._breaker["browser:x"] == 9e12
