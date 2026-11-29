"""Local browser: Panoptes drives a Chromium-based browser already installed on this computer (Chrome, Edge,
Brave, Chromium) to search the web and to open pages that refuse plain HTTP clients.

Why: keyless search engines block automated HTTP clients within a few queries, and the search APIs have monthly
limits. A real browser on your own computer, with its own profile, is answered like any person browsing - so
search runs without any API key or monthly limit. The cost is your computer's resources: a browser process with
a few tabs (images, fonts and media are blocked to keep it light).

No extra packages: Panoptes speaks the Chrome DevTools Protocol itself over a small built-in WebSocket client.
The browser uses its own profile in ~/.panoptes/browser (never your personal browser profile), so cookies such as
a solved captcha or search consent persist between searches. Saved site logins (Settings > Logins & sessions) are
given to the browser only for their own site.
"""
from __future__ import annotations

import asyncio
import atexit
import base64
import contextlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

from panoptes.config import DATA_DIR

PROFILE_DIR = DATA_DIR / "browser"
OFFSCREEN = -32000
CAPTCHA_WAIT = 120.0      # seconds the person gets to solve a captcha before the engine is rested
ASK_WAIT = 60.0           # seconds the app's "solve it?" prompt waits for an answer
TABS = {"feather": 1, "light": 1, "balanced": 3, "heavy": 5, "ultra": 8}
BLOCKED = ["*.png", "*.jpg", "*.jpeg", "*.gif", "*.webp", "*.avif", "*.ico", "*.mp4", "*.webm", "*.m3u8", "*.mp3",
           "*.woff", "*.woff2", "*.ttf", "*.otf", "*doubleclick.net*", "*googlesyndication*", "*google-analytics*",
           "*googletagmanager*", "*facebook.net/tr*", "*hotjar*", "*scorecardresearch*"]


def find_executable(custom: str | None = None) -> str | None:
    """The first Chromium-based browser installed on this computer (or the configured path)."""
    if custom:
        return custom if Path(custom).exists() else shutil.which(custom)
    candidates: list[str] = []
    if sys.platform == "win32":
        roots = [os.environ.get(v) for v in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        rel = [r"Google\Chrome\Application\chrome.exe", r"Microsoft\Edge\Application\msedge.exe",
               r"BraveSoftware\Brave-Browser\Application\brave.exe", r"Chromium\Application\chrome.exe",
               r"Vivaldi\Application\vivaldi.exe"]
        candidates = [str(Path(r) / x) for x in rel for r in roots if r]
    elif sys.platform == "darwin":
        apps = ["Google Chrome", "Microsoft Edge", "Brave Browser", "Chromium", "Vivaldi"]
        for base in ("/Applications", str(Path.home() / "Applications")):
            candidates += [f"{base}/{a}.app/Contents/MacOS/{a}" for a in apps]
    else:
        for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
                     "microsoft-edge-stable", "brave-browser", "vivaldi"):
            found = shutil.which(name)
            if found:
                candidates.append(found)
    return next((c for c in candidates if Path(c).exists()), None)


def mode(config) -> str:
    """off | auto | first. auto (default): used when no search API key is set, or when the API fails or runs out."""
    m = (config.get("local_search") or "auto").strip().lower()
    return m if m in ("off", "auto", "first") else "auto"


def available(config) -> bool:
    return mode(config) != "off" and find_executable(config.get("browser_path")) is not None


# ----------------------------------------------------------------------------- minimal WebSocket client (RFC 6455)

class _WebSocket:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        self.reader, self.writer = reader, writer

    @classmethod
    async def connect(cls, url: str) -> "_WebSocket":
        u = urlparse(url)
        reader, writer = await asyncio.open_connection(u.hostname, u.port or 80, limit=2 ** 24)
        key = base64.b64encode(os.urandom(16)).decode()
        writer.write((f"GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\nUpgrade: websocket\r\n"
                      f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        await writer.drain()
        head = await reader.readuntil(b"\r\n\r\n")
        if b" 101 " not in head.split(b"\r\n", 1)[0]:
            writer.close()
            raise ConnectionError(f"browser refused the DevTools connection: {head[:80]!r}")
        return cls(reader, writer)

    async def send(self, text: str) -> None:
        data = text.encode()
        n = len(data)
        head = bytes([0x81])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        mask = os.urandom(4)
        keystream = (mask * (n // 4 + 1))[:n]
        masked = (int.from_bytes(data, "big") ^ int.from_bytes(keystream, "big")).to_bytes(n, "big") if n else b""
        self.writer.write(head + mask + masked)
        await self.writer.drain()

    async def recv(self) -> str | None:
        parts: list[bytes] = []
        while True:
            b1, b2 = await self.reader.readexactly(2)
            opcode, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack(">H", await self.reader.readexactly(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", await self.reader.readexactly(8))[0]
            mask = await self.reader.readexactly(4) if b2 & 0x80 else None
            payload = await self.reader.readexactly(n) if n else b""
            if mask:
                payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
            if opcode == 8:
                return None
            if opcode == 9:                       # ping -> pong
                self.writer.write(bytes([0x8A, 0x80]) + os.urandom(4))
                continue
            if opcode in (0, 1, 2):
                parts.append(payload)
                if b1 & 0x80:
                    return b"".join(parts).decode("utf-8", "replace")

    def close(self) -> None:
        try:
            self.writer.close()
        except Exception:
            pass


class _CDP:
    """Chrome DevTools Protocol over one WebSocket, multiplexing every tab's session."""

    def __init__(self, ws: _WebSocket):
        self.ws = ws
        self._id = 0
        self._pending: dict[int, asyncio.Future] = {}
        self._waiters: list[tuple[str, str | None, asyncio.Future]] = []
        self._reader = asyncio.ensure_future(self._read())

    async def _read(self):
        try:
            while True:
                text = await self.ws.recv()
                if text is None:
                    break
                msg = json.loads(text)
                if "id" in msg:
                    fut = self._pending.pop(msg["id"], None)
                    if fut and not fut.done():
                        if "error" in msg:
                            fut.set_exception(RuntimeError(msg["error"].get("message", "CDP error")))
                        else:
                            fut.set_result(msg.get("result", {}))
                else:
                    for w in list(self._waiters):
                        if w[0] == msg.get("method") and w[1] == msg.get("sessionId") and not w[2].done():
                            w[2].set_result(msg.get("params", {}))
                            self._waiters.remove(w)
        except (asyncio.IncompleteReadError, ConnectionError, OSError, ValueError):
            pass
        finally:
            for fut in self._pending.values():
                if not fut.done():
                    fut.set_exception(ConnectionError("browser connection closed"))

    @property
    def alive(self) -> bool:
        return not self._reader.done()

    async def send(self, method: str, params: dict | None = None, session: str | None = None, timeout: float = 30):
        self._id += 1
        msg = {"id": self._id, "method": method, "params": params or {}}
        if session:
            msg["sessionId"] = session
        fut = asyncio.get_running_loop().create_future()
        self._pending[self._id] = fut
        await self.ws.send(json.dumps(msg))
        try:
            return await asyncio.wait_for(fut, timeout)
        finally:
            self._pending.pop(msg["id"], None)

    def event(self, method: str, session: str | None) -> asyncio.Future:
        fut = asyncio.get_running_loop().create_future()
        self._waiters.append((method, session, fut))
        return fut

    def close(self):
        self._reader.cancel()
        self.ws.close()


# ----------------------------------------------------------------------------- the browser process

class _Process:
    """One browser process per Panoptes process, shared by every search running at that moment."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.ws_url: str | None = None
        self.users = 0
        self.temp_profile: str | None = None

    def start(self, exe: str, window: str, extensions: list[str]) -> str:
        """window: 'hidden' (a real browser window parked off-screen - sites treat it like any browser, and it can
        be brought on-screen for a captcha), 'headless' (no window at all; more captchas) or 'visible'."""
        if self.proc and self.proc.poll() is None and self.ws_url:
            return self.ws_url
        for attempt in range(2):
            profile = PROFILE_DIR if attempt == 0 else Path(tempfile.mkdtemp(prefix="panoptes-browser-"))
            profile.mkdir(parents=True, exist_ok=True)
            port_file = profile / "DevToolsActivePort"
            port_file.unlink(missing_ok=True)
            _mark_clean_exit(profile)
            args = [exe, f"--user-data-dir={profile}", "--remote-debugging-port=0", "--no-first-run",
                    "--no-default-browser-check", "--disable-blink-features=AutomationControlled",
                    "--disable-background-networking", "--disable-sync", "--mute-audio", "--lang=en-US",
                    "--window-size=1280,900", "--disable-renderer-backgrounding",
                    "--disable-backgrounding-occluded-windows", "--disable-background-timer-throttling",
                    "--hide-crash-restore-bubble", "--disable-session-crashed-bubble", "--no-service-autorun",
                    "--password-store=basic", "--disable-notifications"]
            features = "Translate,MediaRouter,OptimizationHints"
            if extensions:
                # Chrome 137+ only honours --load-extension with this switch (Edge, Brave and Chromium always do)
                args.append("--load-extension=" + ",".join(extensions))
                features += ",DisableLoadExtensionCommandLineSwitch"
            else:
                args.append("--disable-extensions")
            args.append(f"--disable-features={features}")
            if window == "headless":
                args.insert(1, "--headless=new")
            elif window == "hidden":
                args.append(f"--window-position={OFFSCREEN},{OFFSCREEN}")
            args.append("about:blank")
            flags = 0x08000000 if sys.platform == "win32" else 0       # CREATE_NO_WINDOW
            self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         stdin=subprocess.DEVNULL, creationflags=flags)
            deadline = time.time() + 20
            while time.time() < deadline and self.proc.poll() is None:
                if port_file.exists():
                    lines = port_file.read_text(encoding="utf-8", errors="replace").split()
                    if len(lines) >= 2:
                        self.ws_url = f"ws://127.0.0.1:{lines[0]}{lines[1]}"
                        if attempt:
                            self.temp_profile = str(profile)
                        if window == "hidden" and sys.platform == "win32":
                            import threading
                            threading.Thread(target=_keep_off_taskbar, args=(self.proc.pid,), daemon=True).start()
                        return self.ws_url
                time.sleep(0.1)
            self.stop()          # the profile was busy (another Panoptes running) or the browser failed - retry
        raise RuntimeError("the browser did not start")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc, self.ws_url = None, None
        if self.temp_profile:
            shutil.rmtree(self.temp_profile, ignore_errors=True)
            self.temp_profile = None


def _mark_clean_exit(profile: Path) -> None:
    """Tell the profile its last session ended normally, so the browser never shows a 'Restore pages?' bubble."""
    prefs = profile / "Default" / "Preferences"
    try:
        d = json.loads(prefs.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    d.setdefault("profile", {})["exit_type"] = "Normal"
    d["profile"]["exited_cleanly"] = True
    try:
        prefs.write_text(json.dumps(d), encoding="utf-8")
    except OSError:
        pass


def _keep_off_taskbar(pid: int, seconds: float = 8.0) -> None:
    """Windows: the off-screen browser window gets no taskbar button and no Alt-Tab entry (a tool window), so it
    never gets in the way. A captcha window opened later is a normal window and does show up."""
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = -20, 0x00000080, 0x00040000
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    done: set[int] = set()

    def visit(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and hwnd not in done and user32.IsWindowVisible(hwnd):
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.ShowWindow(hwnd, 0)                                   # SW_HIDE so the taskbar notices
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW)
            # any of its windows that opened on screen (a browser notice bubble) goes off-screen too
            user32.SetWindowPos(hwnd, 0, OFFSCREEN, OFFSCREEN, 0, 0, 0x0001 | 0x0004 | 0x0010)
            user32.ShowWindow(hwnd, 4)                                   # SW_SHOWNOACTIVATE, still off-screen
            done.add(hwnd)
        return True

    callback = proc(visit)
    end = time.time() + seconds
    try:
        while time.time() < end:          # keep watching a few seconds: notice bubbles open a little later
            user32.EnumWindows(callback, 0)
            time.sleep(0.25)
    except Exception:
        pass


_process = _Process()
_process_lock = None
atexit.register(_process.stop)


class Browser:
    """A search session's connection to the local browser: a pool of tabs."""

    def __init__(self, cdp: _CDP, tabs: int, ctx, window: str = "hidden"):
        self.cdp = cdp
        self.ctx = ctx
        self.window = window
        self.captcha_lock = asyncio.Lock()
        self.slots = asyncio.Semaphore(tabs)
        self.free: list[str] = []          # idle tab session ids
        self.targets: dict[str, str] = {}
        self.cookies_set: set[str] = set()
        self.ua: dict | None = None

    async def _identity(self) -> dict:
        """The browser's real version as a normal (non-headless) browser presents it: UA string and client hints
        must agree, or sites see a mismatch."""
        if self.ua is None:
            import re
            try:
                v = await self.cdp.send("Browser.getVersion")
            except RuntimeError:
                v = {}
            ua = (v.get("userAgent") or _user_agent()).replace("HeadlessChrome", "Chrome")
            m = re.search(r"Chrome/(\d+)\.([\d.]+)", ua)
            major, full = (m.group(1), f"{m.group(1)}.{m.group(2)}") if m else ("131", "131.0.0.0")
            product = "Microsoft Edge" if "Edg/" in ua else "Google Chrome"
            plat = {"win32": "Windows", "darwin": "macOS"}.get(sys.platform, "Linux")
            brands = [{"brand": "Not_A Brand", "version": "24"}, {"brand": "Chromium", "version": major},
                      {"brand": product, "version": major}]
            self.ua = {"userAgent": ua, "acceptLanguage": "en-US,en", "platform": {"Windows": "Win32", "macOS": "MacIntel"}.get(plat, "Linux x86_64"),
                       "userAgentMetadata": {"brands": brands, "fullVersionList": [dict(b, version=full) for b in brands],
                                             "fullVersion": full, "platform": plat, "platformVersion": "15.0.0" if plat == "Windows" else "",
                                             "architecture": "x86", "model": "", "mobile": False, "bitness": "64"}}
        return self.ua

    async def _tab(self) -> str:
        if self.free:
            return self.free.pop()
        target = (await self.cdp.send("Target.createTarget", {"url": "about:blank"}))["targetId"]
        session = (await self.cdp.send("Target.attachToTarget", {"targetId": target, "flatten": True}))["sessionId"]
        self.targets[session] = target
        for method, params in (("Page.enable", {}), ("Network.enable", {}),
                               ("Network.setBlockedURLs", {"urls": BLOCKED}),
                               *((("Network.setUserAgentOverride", await self._identity()),)
                                 if self.window == "headless" else ()),     # a real window already looks real
                               ("Page.addScriptToEvaluateOnNewDocument",
                                {"source": "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"})):
            try:
                await self.cdp.send(method, params, session)
            except RuntimeError:
                pass
        return session

    async def _cookies(self, url: str) -> None:
        """Give the browser this site's saved login (and search-consent cookies) - only for its own domain."""
        from panoptes.sessions import cookie_for
        host = (urlparse(url).hostname or "").lower()
        base = ".".join(host.split(".")[-2:])
        if base in self.cookies_set:
            return
        self.cookies_set.add(base)
        cookies = []
        if "google." in host:
            cookies += [{"name": "SOCS", "value": "CAESEwgDEgk0ODE3Nzk3MjQaAmVuIAEaBgiA_LyaBg", "domain": "." + base,
                         "path": "/", "secure": True}, {"name": "CONSENT", "value": "YES+", "domain": "." + base, "path": "/"}]
        raw = cookie_for(url)
        if raw:
            for part in raw.split(";"):
                name, _, value = part.strip().partition("=")
                if name and value:
                    cookies.append({"name": name, "value": value, "domain": "." + base, "path": "/", "secure": True})
        if cookies:
            try:
                await self.cdp.send("Storage.setCookies", {"cookies": cookies})
            except RuntimeError:
                pass

    async def open(self, url: str, *, settle: float = 0.6, timeout: float = 25.0,
                   wait_for: str | None = None) -> tuple[str, str] | None:
        """Load `url` in a tab like a person would and return (final url, rendered HTML), or None on failure.

        settle: extra seconds for scripts to render after the load event. wait_for: a JS expression; when given,
        the page is polled (up to the timeout) until it's truthy - for pages that render results late."""
        got = await self._visit(url, settle, timeout, wait_for, None)
        return got[:2] if got else None

    async def run(self, url: str, script: str, *, settle: float = 1.0, timeout: float = 25.0,
                  wait_for: str | None = None, scroll: int = 0) -> tuple[str, object] | None:
        """Load `url`, optionally scroll `scroll` screens (lazy-loaded result lists), then evaluate `script` (a JS
        expression returning JSON-able data) and return (final url, value)."""
        got = await self._visit(url, settle, timeout, wait_for, script, scroll)
        return (got[0], got[2]) if got else None

    @contextlib.asynccontextmanager
    async def _slot(self):
        while True:                      # queueing for a free tab isn't idleness
            try:
                await asyncio.wait_for(self.slots.acquire(), 5)
                break
            except asyncio.TimeoutError:
                self.ctx.touch()
        try:
            yield
        finally:
            self.slots.release()

    async def _visit(self, url, settle, timeout, wait_for, script, scroll=0):
        async with self._slot():
            session = None
            try:
                session = await self._tab()
                await self._cookies(url)
                loaded = self.cdp.event("Page.loadEventFired", session)
                await self.cdp.send("Page.navigate", {"url": url}, session)
                try:
                    await asyncio.wait_for(loaded, timeout)
                except asyncio.TimeoutError:
                    pass                     # use whatever rendered
                self.ctx.touch()
                end = time.monotonic() + (timeout / 2 if wait_for else 0)
                await asyncio.sleep(settle)
                while wait_for and time.monotonic() < end:
                    ok = await self._eval(session, f"!!({wait_for})")
                    if ok:
                        break
                    await asyncio.sleep(0.5)
                for _ in range(scroll):
                    await self._eval(session, "window.scrollBy(0, document.body.scrollHeight)")
                    await asyncio.sleep(1.2)
                    self.ctx.touch()
                final = await self._eval(session, "location.href") or url
                page = await self._eval(session, "document.documentElement.outerHTML") or ""
                value = await self._eval(session, script) if script else None
                await self.cdp.send("Page.navigate", {"url": "about:blank"}, session, timeout=10)
                self.free.append(session)
                session = None
                return final, page, value
            except (RuntimeError, ConnectionError, OSError, asyncio.TimeoutError):
                return None
            finally:
                if session:                  # a broken tab is closed, not reused
                    try:
                        await self.cdp.send("Target.closeTarget", {"targetId": self.targets.pop(session, "")}, timeout=5)
                    except Exception:
                        pass

    @property
    def can_ask(self) -> bool:
        """Whether a captcha can be put in front of the person (there's a window to show)."""
        return self.window != "headless" and (self.ctx.config.get("captcha_help") or "ask").lower() != "skip"

    async def _place(self, target: str, on_screen: bool) -> None:
        try:
            win = (await self.cdp.send("Browser.getWindowForTarget", {"targetId": target}))["windowId"]
            if on_screen:
                bounds = {"left": 120, "top": 80, "width": 1100, "height": 820, "windowState": "normal"}
            else:
                bounds = {"left": OFFSCREEN, "top": OFFSCREEN} if self.window == "hidden" else {"windowState": "normal"}
            await self.cdp.send("Browser.setWindowBounds", {"windowId": win, "bounds": bounds})
        except (RuntimeError, KeyError):
            pass

    async def solve(self, url: str, ready_js: str, blocked_js: str, label: str) -> tuple[str, str] | None:
        """Show the page that asked for a captcha and wait for the person to solve it. Returns (final url, HTML)
        once `ready_js` is true and `blocked_js` false, or None after CAPTCHA_WAIT seconds. The solved state is
        kept in the browser profile, so the site usually stops asking for a long while."""
        async with self.captcha_lock:              # one captcha on screen at a time
            target = session = None
            ask = getattr(self.ctx.events, "ask_captcha", None)
            answer = await asyncio.to_thread(ask, label, ASK_WAIT) if ask else None
            if answer is False:
                self.ctx.log(f"local search: skipped the {label} captcha - using the other engines")
                return None
            try:
                target = (await self.cdp.send("Target.createTarget", {"url": "about:blank", "newWindow": True}))["targetId"]
                session = (await self.cdp.send("Target.attachToTarget", {"targetId": target, "flatten": True}))["sessionId"]
                await self.cdp.send("Page.enable", {}, session)
                await self.cdp.send("Page.navigate", {"url": url}, session)
                await self._place(target, True)
                await self.cdp.send("Page.bringToFront", {}, session)
                self.ctx.log(f"local search: {label} wants a captcha - solve it in the Panoptes browser window that just "
                             f"opened (waiting up to {int(CAPTCHA_WAIT)} seconds)", "warning")
                end = time.monotonic() + CAPTCHA_WAIT
                while time.monotonic() < end:
                    await asyncio.sleep(1.5)
                    self.ctx.touch()
                    try:
                        if await self._eval(session, f"!!({ready_js}) && !({blocked_js})"):
                            await asyncio.sleep(1.0)
                            final = await self._eval(session, "location.href") or url
                            page = await self._eval(session, "document.documentElement.outerHTML") or ""
                            self.ctx.log(f"local search: {label} captcha solved - thanks, continuing")
                            return final, page
                    except (RuntimeError, ConnectionError):
                        pass
                self.ctx.log(f"local search: the {label} captcha wasn't solved in time - using the other engines",
                             "warning")
                return None
            except (RuntimeError, ConnectionError, OSError, asyncio.TimeoutError, KeyError):
                return None
            finally:
                if target:
                    await self._place(target, False)
                    try:
                        await self.cdp.send("Target.closeTarget", {"targetId": target}, timeout=5)
                    except Exception:
                        pass

    async def _eval(self, session: str, expression: str):
        r = await self.cdp.send("Runtime.evaluate", {"expression": expression, "returnByValue": True}, session)
        return (r.get("result") or {}).get("value")

    async def close(self, quit_browser: bool = False):
        for session, target in list(self.targets.items()):
            try:
                await self.cdp.send("Target.closeTarget", {"targetId": target}, timeout=5)
            except Exception:
                pass
        if quit_browser:
            try:                       # a clean exit: no "Restore pages?" next time
                await self.cdp.send("Browser.close", timeout=5)
            except Exception:
                pass
        self.cdp.close()


def _user_agent() -> str:
    from panoptes.sources.base import USER_AGENT
    return USER_AGENT


async def get(ctx) -> Browser | None:
    """This search's browser connection (started on first use), or None if local search is off or no browser is
    installed. Never raises."""
    b = ctx.shared.get("browser")
    if b is not None:
        return b if b.cdp.alive else None
    async with ctx.lock("browser-start"):       # concurrent callers wait here while the first one starts it
        if "browser" in ctx.shared:
            return ctx.shared["browser"]        # started meanwhile - or None: it failed, don't retry
        if mode(ctx.config) == "off":
            ctx.shared["browser"] = None
            return None
        ctx.shared["browser"] = None
        exe = find_executable(ctx.config.get("browser_path"))
        if not exe:
            ctx.log("local search: no Chrome, Edge, Brave or Chromium found - install one, or set browser_path", "warning")
            return None
        window = (ctx.config.get("browser_window") or "hidden").lower()
        window = window if window in ("hidden", "visible", "headless") else "hidden"
        extensions = [x.strip() for x in (ctx.config.get("browser_extensions") or "").split(";")
                      if x.strip() and Path(x.strip()).is_dir()]
        try:
            ws_url = await asyncio.to_thread(_process.start, exe, window, extensions)
            cdp = _CDP(await _WebSocket.connect(ws_url))
        except (RuntimeError, OSError, ConnectionError) as exc:
            ctx.log(f"local search: could not start {Path(exe).stem} ({exc})", "warning")
            return None
        _process.users += 1
        tabs = TABS.get(ctx.options.profile, 3)
        ctx.shared["browser"] = Browser(cdp, tabs, ctx, window)
        ctx.log(f"local search: using {Path(exe).stem} on this computer ({tabs} tab{'s' * (tabs > 1)})")
        return ctx.shared["browser"]


async def release(ctx) -> None:
    """End of a search: close its tabs; the browser process exits when no other search is using it."""
    b = ctx.shared.pop("browser", None)
    if b is None:
        return
    _process.users = max(0, _process.users - 1)
    last = _process.users == 0
    try:
        await asyncio.wait_for(b.close(quit_browser=last), 10)
    except Exception:
        pass
    if last:
        await asyncio.to_thread(_process.stop)


WALL = ("just a moment", "cf-chl", "challenge-platform", "checking your browser", "attention required",
        "ddos-guard", "please enable cookies", "_incapsula_", "px-captcha", "verify you are human")


def walled(status: int, text: str) -> bool:
    """A bot wall (Cloudflare, DDoS-Guard, Incapsula, PerimeterX...) instead of the page itself."""
    head = (text or "")[:6000].lower()
    return status in (403, 429, 503) and any(w in head for w in WALL) or (
        status == 200 and "<title>just a moment" in head)


async def through_wall(ctx, url: str, *, budget_key: str = "wall-budget", budget: int = 40,
                       timeout: float = 30) -> tuple[int, str, str] | None:
    """Open a walled page in the local browser: (status, final url, HTML), or None (no browser, the budget for
    this search is spent, or the wall held). The page gets a few seconds to pass the challenge by itself."""
    if ctx.shared.get(budget_key, 0) >= budget:
        return None
    b = await get(ctx)
    if b is None:
        return None
    ctx.shared[budget_key] = ctx.shared.get(budget_key, 0) + 1
    wait = " && ".join(f"!document.documentElement.outerHTML.slice(0, 6000).toLowerCase().includes('{w}')"
                       for w in WALL[:4])
    got = await b._visit(url, 1.0, timeout, wait,
                         "(performance.getEntriesByType('navigation')[0] || {}).responseStatus || 0")
    if not got:
        return None
    final, page, status = got
    status = int(status or 200)
    if walled(status, page) or walled(403, page):
        return None
    return status, final, page


async def render(ctx, url: str, **kw) -> tuple[str, str] | None:
    """Open a page in the local browser (for sources whose site refuses plain HTTP clients). None if unavailable."""
    b = await get(ctx)
    if b is None:
        return None
    return await b.open(url, **kw)
