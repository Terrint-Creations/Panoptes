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
import heapq
import json
import os
import shutil
import re
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

from panoptes.config import DATA_DIR

PROFILE_DIR = DATA_DIR / "browser"
CAPTCHA_WAIT = 120.0      # seconds the person gets to solve a captcha before the engine is rested
# Cookie/consent dialogs cover the content (and are often a cross-site iframe). This clicks the "accept" button in
# any frame - words in the languages of the sites Panoptes reads.
CONSENT_JS = r"""(() => {
  const words = /^(accept( all)?( cookies)?|accept and (close|continue)|i accept|agree and (close|continue|proceed)|allow( all)?( cookies)?|godta og lukk|godta alle og lukk|allow all|i agree|agree|ok|got it|godta( alle)?|aksepter( alle)?|jeg godtar|acceptera( alla)?|godkänn( alla)?|jag godkänner|accepter( alle)?|tillad alle|ok, tillad|alle akzeptieren|akzeptieren|zustimmen|samþykkja( allt)?|samþykki|hyväksy( kaikki)?|tout accepter|j'accepte|aceptar( todo)?|accetta( tutto)?|accetto|alles accepteren|accepteren|zgadzam się|akceptuj)$/i;
  const nodes = Array.from(document.querySelectorAll('button, [role=button], a, input[type=button], input[type=submit]'));
  for (const n of nodes) {
    const t = (n.innerText || n.value || n.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ');
    if (t && t.length < 40 && words.test(t)) { n.click(); return t; }
  }
  return null;
})()"""
CMP_FRAME = re.compile(r"consent|cmp|sourcepoint|didomi|onetrust|cookiebot|quantcast|usercentrics|trustarc|privacy-?mgmt",
                       re.I)
CONSENT_HINT = re.compile(r"cookie|consent|samtykke|samtycke|einwilligung|privacy|personvern|integritet|evästeet|"
                          r"vafrakök|datenschutz", re.I)
# Where to click to tick a human-check widget: its iframe, or the host element of Cloudflare's closed shadow root.
CHALLENGE_JS = r"""(() => {
  const pick = [];
  for (const f of document.querySelectorAll('iframe')) {
    if (/challenges\.cloudflare\.com|turnstile|hcaptcha\.com|recaptcha\/(api2|enterprise)\/anchor/.test(f.src || '')) pick.push(f);
  }
  const resp = document.querySelector('input[name="cf-turnstile-response"], textarea[name="h-captcha-response"]');
  if (resp && resp.parentElement) pick.push(resp.parentElement);
  // ALTCHA (proof of work - ticking the box is all it takes) and plain "I'm not a robot" checkboxes
  for (const w of document.querySelectorAll('altcha-widget, .altcha')) {
    const box = (w.shadowRoot || w).querySelector('input[type=checkbox]') || w; pick.push(box);
  }
  for (const c of document.querySelectorAll('input[type=checkbox]')) {
    const label = (c.closest('label') || c.parentElement || {}).innerText || '';
    if (/not a robot|human|robot/i.test(label)) pick.push(c);
  }
  for (const s of ['.cf-turnstile', '.h-captcha', '.g-recaptcha', '[data-sitekey]']) {
    const e = document.querySelector(s); if (e) pick.push(e);
  }
  for (const e of pick) {
    const r = e.getBoundingClientRect();
    if (r.width > 8 && r.height > 8 && r.bottom > 0 && r.top < innerHeight)
      return {x: r.left + Math.min(30, r.width / 2), y: r.top + r.height / 2};
  }
  return null;
})()"""
ASK_WAIT = 60.0           # seconds the app's "solve it?" prompt waits for an answer
TABS = {"feather": 1, "light": 1, "balanced": 3, "heavy": 5, "ultra": 8}
# Video, audio, fonts and trackers are skipped to keep the browser light. Images load: a browser that never loads
# an image is an easy bot signal for the very sites that ask for captchas.
BLOCKED = ["*.mp4", "*.webm", "*.m3u8", "*.mp3",
           "*.woff", "*.woff2", "*.ttf", "*.otf", "*doubleclick.net*", "*googlesyndication*", "*google-analytics*",
           "*googletagmanager*", "*facebook.net/tr*", "*hotjar*", "*scorecardresearch*"]


def engine_choice(config) -> str:
    """'panoptes' (the Panoptes browser component) or 'system' (a browser already on this computer)."""
    choice = (config.get("browser_engine") or "auto").strip().lower()
    if choice in ("panoptes", "system"):
        return choice
    from panoptes.components import get as component
    return "panoptes" if component("browser").installed() else "system"


def executable_for(config) -> str | None:
    """The browser Panoptes will drive, following Settings: the Panoptes browser, a configured path, or the first
    Chromium-based browser on this computer (falling back to whichever exists)."""
    from panoptes.components import get as component
    own = component("browser").executable()
    if config.get("browser_path"):
        return find_executable(config.get("browser_path"))
    if engine_choice(config) == "panoptes" and own:
        return own
    return find_executable() or own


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


def is_own_browser(exe: str) -> bool:
    """Whether `exe` is the Panoptes browser component (Chrome for Testing), not a browser the person installed."""
    from panoptes.components import COMP_DIR
    try:
        return Path(exe).resolve().is_relative_to(COMP_DIR.resolve())
    except (OSError, ValueError):
        return False


def extensions_for(exe: str, folders: list[str]) -> list[str]:
    """Extensions are loaded only into the Panoptes browser. Google Chrome dropped --load-extension (137) because
    malware used it to slip extensions into people's browsers, and forcing it back on - or injecting extensions into
    the person's own Chrome, Edge or Brave - is exactly what antivirus watches for. So Panoptes never does either."""
    if not folders or not is_own_browser(exe):
        return []
    return [f for f in folders if Path(f).is_dir() and (Path(f) / "manifest.json").is_file()]


def mode(config) -> str:
    """off | auto | first. auto (default): used when no search API key is set, or when the API fails or runs out."""
    m = (config.get("local_search") or "auto").strip().lower()
    return m if m in ("off", "auto", "first") else "auto"


def available(config) -> bool:
    return mode(config) != "off" and executable_for(config) is not None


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
        self._listeners: dict[str, list] = {}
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
                    for cb in list(self._listeners.get(msg.get("method"), ())):
                        try:
                            cb(msg.get("params", {}), msg.get("sessionId"))
                        except Exception:
                            pass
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

    def on(self, method: str, callback) -> None:
        """Call callback(params, session_id) for every `method` event (screencast frames, navigations...)."""
        self._listeners.setdefault(method, []).append(callback)

    def event(self, method: str, session: str | None) -> asyncio.Future:
        fut = asyncio.get_running_loop().create_future()
        self._waiters.append((method, session, fut))
        return fut

    def close(self):
        self._reader.cancel()
        self.ws.close()


# ----------------------------------------------------------------------------- the browser process

def _end_with_us(proc: subprocess.Popen):
    """Windows closes the browser when Panoptes goes away, even after a crash: the two share a job object."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k.CreateJobObjectW(None, None)
        size = 144 if ctypes.sizeof(ctypes.c_void_p) == 8 else 112      # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        info = (ctypes.c_byte * size)()
        ctypes.c_uint32.from_buffer(info, 16).value = 0x2000            # KILL_ON_JOB_CLOSE
        if job and k.SetInformationJobObject(job, 9, info, size):
            k.AssignProcessToJobObject(job, int(proc._handle))
        return job
    except (OSError, AttributeError):
        return None


class _Process:
    """One browser process per Panoptes process, shared by every search running at that moment."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.ws_url: str | None = None
        self.users = 0
        self.temp_profile: str | None = None
        self.job = None                 # kept open: closing it closes the browser
        import threading
        self.lock = threading.RLock()

    def start(self, exe: str, window: str, extensions: list[str]) -> str:
        """window: 'hidden' (a real browser window that starts minimized - sites treat it like any browser, it stays
        on the taskbar as an ordinary window, and it can be brought up for a captcha), 'headless' (no window at all;
        more captchas) or 'visible'."""
        with self.lock:
            return self._start(exe, window, extensions)

    def acquire(self) -> None:
        with self.lock:
            self.users += 1

    def release(self) -> bool:
        """One user fewer; True if nobody uses the browser any more."""
        with self.lock:
            self.users = max(0, self.users - 1)
            return self.users == 0

    def _start(self, exe: str, window: str, extensions: list[str]) -> str:
        if self.proc and self.proc.poll() is None and self.ws_url:
            return self.ws_url
        for attempt in range(2):
            # each engine keeps its own profile: a newer Chromium upgrades a profile so an older one can't open it
            own = PROFILE_DIR / ("panoptes" if is_own_browser(exe) else "system")
            profile = own if attempt == 0 else Path(tempfile.mkdtemp(prefix="panoptes-browser-"))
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
            extensions = extensions_for(exe, extensions)
            if extensions:
                args.append("--load-extension=" + ",".join(extensions))
            else:
                args.append("--disable-extensions")
            args.append("--disable-features=Translate,MediaRouter,OptimizationHints")
            if window == "headless":
                args.insert(1, "--headless=new")
            elif window == "hidden":
                # An ordinary minimized window: nothing about it is concealed from the person or from Windows.
                args.append("--start-minimized")
            args.append("about:blank")
            flags = 0x08000000 if sys.platform == "win32" else 0       # CREATE_NO_WINDOW
            self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         stdin=subprocess.DEVNULL, creationflags=flags)
            self.job = _end_with_us(self.proc)
            deadline = time.time() + 20
            while time.time() < deadline and self.proc.poll() is None:
                if port_file.exists():
                    lines = port_file.read_text(encoding="utf-8", errors="replace").split()
                    if len(lines) >= 2:
                        self.ws_url = f"ws://127.0.0.1:{lines[0]}{lines[1]}"
                        if attempt:
                            self.temp_profile = str(profile)
                        return self.ws_url
                time.sleep(0.1)
            self._stop()         # the profile was busy (another Panoptes running) or the browser failed - retry
        raise RuntimeError("the browser did not start")

    def stop(self):
        with self.lock:
            if self.users:
                return               # someone else (a search, the Browser tab) still uses it
            self._stop()

    def _stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.job:                    # helpers the browser left behind go with it
            import ctypes
            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(self.job))
            self.job = None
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


_process = _Process()
_process_lock = None
atexit.register(_process._stop)


def tabs_for(profile: str) -> int:
    """How many pages may be open at once: more where the computer has plenty to spare. Feather and light stay at one."""
    tabs = TABS.get(profile, 3)
    if tabs > 1 and (os.cpu_count() or 1) >= 8 and (free_memory() or 0) >= 8 * 2 ** 30:
        tabs *= 2
    return tabs


def free_memory() -> int | None:
    """Bytes of memory not in use, or None where it can't be told."""
    try:
        if sys.platform == "win32":
            import ctypes

            class Status(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in (
                    "total", "available", "total_page", "free_page", "total_virtual", "free_virtual", "extended")]
            s = Status(length=ctypes.sizeof(Status))
            return s.available if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)) else None
        return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, OSError, ValueError):
        return None


class TabQueue:
    """Who gets the next free tab: the lowest `rank` first, then whoever has waited longest. Nobody is turned away."""

    def __init__(self, tabs: int):
        self.free = tabs
        self.waiting: list[tuple[int, int, asyncio.Future]] = []
        self.count = 0

    async def acquire(self, rank: int = 0) -> None:
        if self.free > 0:
            self.free -= 1
            return
        self.count += 1
        turn = asyncio.get_running_loop().create_future()
        heapq.heappush(self.waiting, (rank, self.count, turn))
        try:
            await turn
        except asyncio.CancelledError:
            if turn.done() and not turn.cancelled():
                self.release()                       # handed a tab at the very moment it gave up
            raise

    def release(self) -> None:
        while self.waiting:
            turn = heapq.heappop(self.waiting)[2]
            if not turn.done():
                turn.set_result(None)
                return
        self.free += 1


class Browser:
    """A search session's connection to the local browser: a pool of tabs."""

    def __init__(self, cdp: _CDP, tabs: int, ctx, window: str = "hidden"):
        self.cdp = cdp
        self.ctx = ctx
        self.window = window
        self.captcha_lock = asyncio.Lock()
        self.slots = TabQueue(tabs)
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
        target = (await self.cdp.send("Target.createTarget", {"url": "about:blank", "background": self.window == "hidden"}))["targetId"]
        session = (await self.cdp.send("Target.attachToTarget", {"targetId": target, "flatten": True}))["sessionId"]
        self.targets[session] = target
        for method, params in (("Page.enable", {}), ("Network.enable", {}),
                               ("Network.setBlockedURLs", {"urls": BLOCKED}),
                               *((("Network.setUserAgentOverride", await self._identity()),)
                                 if self.window == "headless" else ()),     # a real window already looks real
                               ):     # navigator.webdriver is already false (AutomationControlled is disabled);
                                      # overriding it again would itself be detectable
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
        turn = asyncio.ensure_future(self.slots.acquire(self._rank()))
        try:
            while not (await asyncio.wait({turn}, timeout=5))[0]:
                self.ctx.touch()         # queueing for a free tab isn't idleness
        except asyncio.CancelledError:
            if not turn.cancel() and not turn.cancelled():
                self.slots.release()
            raise
        try:
            yield
        finally:
            self.slots.release()

    def _rank(self) -> int:
        """The person asked about comes before what was found on the way, and organisations come last."""
        from panoptes.sources.base import current_run
        run, report = current_run.get(), getattr(self.ctx, "report", None)
        if not run or report is None:
            return 0
        for e, depth, _ in list(report.entities.values()):
            if str(e) == run[1]:
                return 2 * depth + (depth > 0 and e.kind == "company")
        return 0

    async def _visit(self, url, settle, timeout, wait_for, script, scroll=0, consent=True):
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
                if consent and not await self.dismiss_consent(session):
                    await asyncio.sleep(1.5)               # some dialogs arrive a moment after the page
                    await self.dismiss_consent(session)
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

    async def click_challenge(self, session: str) -> bool:
        """Tick an "I'm human" checkbox (Cloudflare Turnstile, hCaptcha, reCAPTCHA) the way a person would: a real
        mouse move and click on the widget. Many checks pass on that alone in a normal browser profile."""
        rect = await self._eval(session, CHALLENGE_JS)
        if not rect:
            return False
        x, y = rect["x"], rect["y"]
        for kind, extra in (("mouseMoved", {}), ("mousePressed", {"button": "left", "clickCount": 1}),
                            ("mouseReleased", {"button": "left", "clickCount": 1})):
            await self.cdp.send("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, **extra}, session)
            await asyncio.sleep(0.08 if kind == "mouseMoved" else 0.05)
        return True

    async def auto_pass(self, url: str, ready_js: str, blocked_js: str, wait: float = 15.0) -> tuple[str, str] | None:
        """Open a page that showed a challenge, give it a moment, click any human-check widget and wait for the real
        page. (final url, HTML) when it got through, else None."""
        async with self._slot():
            target = session = None
            try:
                target = (await self.cdp.send("Target.createTarget", {"url": "about:blank", "background": self.window == "hidden"}))["targetId"]
                session = (await self.cdp.send("Target.attachToTarget", {"targetId": target, "flatten": True}))["sessionId"]
                await self.cdp.send("Page.enable", {}, session)
                await self.cdp.send("Page.navigate", {"url": url}, session)
                end, clicked = time.monotonic() + wait, 0
                await asyncio.sleep(2.5)
                while time.monotonic() < end:
                    self.ctx.touch()
                    if await self._eval(session, f"!!({ready_js}) && !({blocked_js})"):
                        await asyncio.sleep(0.8)
                        return (await self._eval(session, "location.href") or url,
                                await self._eval(session, "document.documentElement.outerHTML") or "")
                    if clicked < 2 and await self.click_challenge(session):
                        clicked += 1
                        await asyncio.sleep(3.0)
                        continue
                    await asyncio.sleep(1.0)
                return None
            except (RuntimeError, ConnectionError, OSError, asyncio.TimeoutError, KeyError):
                return None
            finally:
                if target:
                    try:
                        await self.cdp.send("Target.closeTarget", {"targetId": target}, timeout=5)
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
                bounds = {"windowState": "minimized" if self.window == "hidden" else "normal"}
            await self.cdp.send("Browser.setWindowBounds", {"windowId": win, "bounds": bounds})
        except (RuntimeError, KeyError):
            pass

    async def solve(self, url: str, ready_js: str, blocked_js: str, label: str) -> tuple[str, str] | None:
        """Show the page that asked for a captcha and wait for the person to solve it. Returns (final url, HTML)
        once `ready_js` is true and `blocked_js` false, or None after CAPTCHA_WAIT seconds. The solved state is
        kept in the browser profile, so the site usually stops asking for a long while."""
        async with self.captcha_lock:              # one captcha at a time
            target = session = None
            in_app = False
            try:
                target = (await self.cdp.send("Target.createTarget", {"url": "about:blank", "background": self.window == "hidden"}))["targetId"]
                session = (await self.cdp.send("Target.attachToTarget", {"targetId": target, "flatten": True}))["sessionId"]
                await self.cdp.send("Page.enable", {}, session)
                await self.cdp.send("Page.navigate", {"url": url}, session)
                # The app shows the page in its Browser tab (no window pops up); the terminal shows the window.
                ask = getattr(getattr(self.ctx, "events", None), "ask_captcha", None)
                clock = getattr(self.ctx, "clock", None)
                patience = clock.wait(CAPTCHA_WAIT) if clock else CAPTCHA_WAIT
                answer = await asyncio.to_thread(ask, label, min(ASK_WAIT, patience), _process.ws_url, target) if ask else None
                if answer is None and not (sys.stdin and sys.stdin.isatty()):
                    answer = False      # no app and no one at a terminal (a script, a scheduled run): don't wait
                if answer is False:
                    self.ctx.log(f"local search: skipped the {label} captcha - using the other engines")
                    return None
                in_app = answer is True
                if not in_app:
                    # The terminal: a normal window of its own, brought on screen (the main one stays minimized).
                    await self.cdp.send("Target.closeTarget", {"targetId": target}, timeout=5)
                    target = (await self.cdp.send("Target.createTarget", {"url": url, "newWindow": True}))["targetId"]
                    session = (await self.cdp.send("Target.attachToTarget", {"targetId": target, "flatten": True}))[
                        "sessionId"]
                    await self._place(target, True)
                    await self.cdp.send("Page.bringToFront", {}, session)
                self.ctx.log(f"local search: {label} wants a captcha - solve it in "
                             + ("Panoptes' Browser tab" if in_app else "the Panoptes browser window that just opened")
                             + f" (waiting up to {int(patience)} seconds)", "warning")
                end = time.monotonic() + patience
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
                    if not in_app:
                        await self._place(target, False)
                    try:
                        await self.cdp.send("Target.closeTarget", {"targetId": target}, timeout=5)
                    except Exception:
                        pass

    async def dismiss_consent(self, session: str) -> str | None:
        """Click 'accept' on a cookie/consent dialog, in the page or any of its frames (cross-site ones too, through
        an isolated script world). Only when there's a sign of one: consent words on the page or a frame from a
        consent provider. Returns the button text clicked, if any."""
        try:
            tree = await self.cdp.send("Page.getFrameTree", {}, session)
            frames, stack = [], [tree.get("frameTree", {})]
            while stack:
                node = stack.pop()
                if node.get("frame"):
                    frames.append((node["frame"]["id"], node["frame"].get("url", "")))
                stack += node.get("childFrames", []) or []
            text = await self._eval(session, "(document.body ? document.body.innerText : '').slice(0, 5000)") or ""
            if not CONSENT_HINT.search(text) and not any(CMP_FRAME.search(u) for _f, u in frames):
                return None
            for frame, _url in frames:
                world = await self.cdp.send("Page.createIsolatedWorld", {"frameId": frame, "worldName": "panoptes"},
                                            session)
                r = await self.cdp.send("Runtime.evaluate", {"expression": CONSENT_JS, "returnByValue": True,
                                                             "contextId": world["executionContextId"]}, session)
                clicked = (r.get("result") or {}).get("value")
                if clicked:
                    await asyncio.sleep(1.2)
                    return clicked
        except (RuntimeError, KeyError, ConnectionError, asyncio.TimeoutError):
            pass
        return None

    async def _eval(self, session: str, expression: str):
        r = await self.cdp.send("Runtime.evaluate", {"expression": expression, "returnByValue": True}, session)
        return (r.get("result") or {}).get("value")

    async def close(self, quit_browser: bool = False):
        if not quit_browser:            # otherwise the tabs go with the browser
            await asyncio.gather(*(self.cdp.send("Target.closeTarget", {"targetId": t}, timeout=5)
                                   for t in list(self.targets.values())), return_exceptions=True)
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
        exe = executable_for(ctx.config)
        if not exe:
            ctx.log("local search: no browser available - install the Panoptes browser (Settings > Components) or "
                    "Chrome, Edge or Brave", "warning")
            return None
        window = (ctx.config.get("browser_window") or "hidden").lower()
        window = window if window in ("hidden", "visible", "headless") else "hidden"
        extensions = [x.strip() for x in (ctx.config.get("browser_extensions") or "").split(";")
                      if x.strip() and Path(x.strip()).is_dir()]
        _process.acquire()              # counted before it starts, so a search stopped meanwhile still closes it
        ready = False
        try:
            ws_url = await asyncio.to_thread(_process.start, exe, window, extensions)
            cdp = _CDP(await _WebSocket.connect(ws_url))
            await settle_window(cdp, window)
            ready = not ctx.shared.get("browser-released")
        except (RuntimeError, OSError, ConnectionError) as exc:
            ctx.log(f"local search: could not start {Path(exe).stem} ({exc})", "warning")
        finally:
            if not ready and _process.release():
                _process.stop()
        if not ready:
            return None
        tabs = tabs_for(ctx.options.profile)
        ctx.shared["browser"] = Browser(cdp, tabs, ctx, window)
        who = "the Panoptes browser" if is_own_browser(exe) else f"{Path(exe).stem} on this computer"
        if extensions and not extensions_for(exe, extensions):
            ctx.log("local search: extensions are loaded only into the Panoptes browser (Settings > Components), "
                    f"never into {Path(exe).stem} - continuing without them")
        ctx.log(f"local search: using {who} ({tabs} tab{'s' * (tabs > 1)})")
        return ctx.shared["browser"]


async def settle_window(cdp, window: str) -> None:
    """'hidden': minimize the browser's window - an ordinary, minimized window on the taskbar (Chrome for Testing
    ignores --start-minimized). Pages keep running: background throttling is switched off at launch."""
    if window != "hidden":
        return
    try:
        targets = (await cdp.send("Target.getTargets", {}))["targetInfos"]
        seen = set()
        for t in targets:
            if t.get("type") != "page":
                continue
            win = (await cdp.send("Browser.getWindowForTarget", {"targetId": t["targetId"]}))["windowId"]
            if win not in seen:
                seen.add(win)
                await cdp.send("Browser.setWindowBounds", {"windowId": win, "bounds": {"windowState": "minimized"}})
    except (RuntimeError, KeyError, ConnectionError, OSError, asyncio.TimeoutError):
        pass


async def release(ctx) -> None:
    """End of a search: close its tabs; the browser process exits when no other search is using it."""
    b = ctx.shared.get("browser")
    ctx.shared["browser"] = None            # a straggler that still wants a page must not start it again
    ctx.shared["browser-released"] = True
    if b is None:
        return
    last = _process.release()
    try:
        await asyncio.wait_for(b.close(quit_browser=last), 10)
    except Exception:
        pass
    finally:                                # also when the search was stopped while this was waiting
        if last:
            _process.stop()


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
        passed = await b.auto_pass(url, "true", f"[{', '.join(repr(w) for w in WALL[:4])}].some(w => "
                                   "document.documentElement.outerHTML.slice(0, 6000).toLowerCase().includes(w))")
        if not passed:
            return None
        final, page = passed
        status = 200
    return status, final, page


async def render(ctx, url: str, **kw) -> tuple[str, str] | None:
    """Open a page in the local browser (for sources whose site refuses plain HTTP clients). None if unavailable."""
    b = await get(ctx)
    if b is None:
        return None
    return await b.open(url, **kw)
