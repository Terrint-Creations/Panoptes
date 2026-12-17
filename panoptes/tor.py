"""Built-in Tor: lets the dark-web sources work immediately, with no setup.

Order of preference:
  1. the tor_proxy set in Settings;
  2. a Tor that's already running (Tor Browser on 9150, the tor service on 9050);
  3. Panoptes' own Tor instance, started privately in the background (its own data directory and port,
     stopped when Panoptes exits). On Linux and macOS it uses the system `tor` binary (install it with your
     package manager); on Windows the Tor component (Settings > Components), which you install yourself.

Panoptes never downloads or starts Tor on its own: a program that quietly fetches and runs tor.exe is exactly
what malware does, and antivirus rightly treats it that way.
"""
from __future__ import annotations

import asyncio
import atexit
import shutil
import socket
import subprocess
import sys


from panoptes.config import CACHE_DIR

TOR_DIR = CACHE_DIR / "tools" / "tor"
PORT = 9155
_proc: subprocess.Popen | None = None


def _tor_exe() -> str | None:
    from panoptes.components import get as component
    own = component("tor").executable()
    if own:
        return own
    legacy = TOR_DIR / "tor" / ("tor.exe" if sys.platform == "win32" else "tor")   # from Panoptes 1.2 and older
    if legacy.exists():
        return str(legacy)
    found = shutil.which("tor")
    if found or sys.platform != "darwin":
        return found
    # Apps started from Finder don't get Homebrew's PATH.
    for cand in ("/opt/homebrew/bin/tor", "/usr/local/bin/tor", "/opt/local/bin/tor"):
        if __import__("os").path.exists(cand):
            return cand
    return None


def _port_open(port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _missing(log) -> None:
    how = {"win32": "install Tor in Settings > Components (or: panoptes components install tor)",
           "darwin": "brew install tor"}.get(sys.platform, "sudo apt install tor (or dnf / pacman)")
    log(f"tor: no Tor found - {how}, or run Tor Browser, to search the dark web over Tor. "
        "Using clearnet indexes for now", "warning")


async def _start(log) -> bool:
    global _proc
    if _proc and _proc.poll() is None:
        return True
    exe = _tor_exe()
    if not exe:
        return False
    data = TOR_DIR / "data"
    data.mkdir(parents=True, exist_ok=True)
    torrc = data / "torrc"  # an empty private torrc, so a system-wide /etc/tor/torrc can't interfere
    torrc.touch(exist_ok=True)
    args = [exe, "-f", str(torrc), "--SocksPort", f"127.0.0.1:{PORT}", "--DataDirectory", str(data), "--ClientOnly", "1",
            "--Log", "notice stdout"]
    for name in ("geoip", "geoip6"):
        f = TOR_DIR / "data" / name
        if f.exists():
            args += ["--GeoIPFile" if name == "geoip" else "--GeoIPv6File", str(f)]
    _proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    atexit.register(stop)
    log("tor: starting Tor (connecting to the Tor network can take up to a minute)")

    def wait_bootstrap() -> bool:
        for line in _proc.stdout:
            if "Bootstrapped 100%" in line:
                return True
            if "[err]" in line:
                return False
        return False
    try:
        ok = await asyncio.wait_for(asyncio.to_thread(wait_bootstrap), 120)
    except asyncio.TimeoutError:
        ok = False
    if ok:
        log("tor: connected to the Tor network")
    else:
        log("tor: Tor didn't finish connecting - dark-web lookups will use clearnet indexes only", "warning")
    return ok


def stop() -> None:
    global _proc
    if _proc and _proc.poll() is None:
        _proc.terminate()
    _proc = None


async def ensure_tor(ctx) -> str | None:
    """Returns a SOCKS proxy URL for Tor, starting Panoptes' own Tor if needed (once per session)."""
    async def resolve():
        configured = ctx.config.get("tor_proxy")
        if configured:
            return configured
        for port in (9150, 9050, PORT):
            if await asyncio.to_thread(_port_open, port):
                return f"socks5://127.0.0.1:{port}"
        if not _tor_exe():
            _missing(ctx.log)
            return None
        return f"socks5://127.0.0.1:{PORT}" if await _start(ctx.log) else None
    return await ctx.once("tor-proxy", resolve)
