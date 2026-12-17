"""Optional components: large add-ons Panoptes downloads, keeps compressed and can remove again.

browser   The Panoptes browser - a Chromium build Google publishes for automation ("Chrome for Testing"). Panoptes
          drives it completely: searches, pages behind bot walls, captchas and the in-app Browser tab all use it,
          and it never touches the person's own browsers or profiles.
geoclip   GeoCLIP - an AI that estimates where a photo was taken from its content, offline. PyTorch (CPU) plus the
          model weights, about 2.5 GB before compression.

Each component lives in ~/.panoptes/components/<name>. Its files are compressed with the operating system's own
transparent compression (NTFS/WOF on Windows, APFS on macOS): they stay compressed on disk and are decompressed in
memory only while something reads them, much like games streaming their assets - no unpacking step, nothing to
wait for. Linux has no general equivalent, so there the files are stored as they are.

Safety: downloads come only over HTTPS from the publisher's own servers (Google for the browser, PyPI and
pytorch.org for GeoCLIP; Tor and ExifTool are also checked against their publishers' SHA-256
checksums). On Windows each download is scanned with Microsoft Defender before it is installed, and
anything Defender objects to is deleted, never installed or run.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from panoptes.config import DATA_DIR

COMP_DIR = DATA_DIR / "components"
Progress = Callable[[float | None, str], None]       # (fraction 0..1 or None for "busy", message)


class Cancelled(Exception):
    pass


@dataclass
class Status:
    installed: bool
    version: str = ""
    on_disk: int = 0              # bytes actually used on disk (after compression)
    size: int = 0                 # bytes before compression
    compressed: bool = False
    note: str = ""


def _flags() -> int:
    return 0x08000000 if sys.platform == "win32" else 0       # no console window


def _disk_usage(path: Path) -> tuple[int, int]:
    """(bytes on disk after compression, logical bytes)."""
    on_disk = logical = 0
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        get = ctypes.windll.kernel32.GetCompressedFileSizeW
        get.restype = wintypes.DWORD
        get.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    for root, _dirs, files in os.walk(path):
        for name in files:
            p = os.path.join(root, name)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            logical += st.st_size
            if sys.platform == "win32":
                high = wintypes.DWORD(0)
                low = get(p, ctypes.byref(high))
                on_disk += (high.value << 32) + low if low != 0xFFFFFFFF else st.st_size
            else:
                on_disk += getattr(st, "st_blocks", 0) * 512 or st.st_size
    return on_disk, logical


def compress_dir(path: Path, progress: Progress | None = None) -> bool:
    """Transparent compression in place. True if the files are now stored compressed."""
    if progress:
        progress(None, "Compressing (files stay compressed on disk and are read without unpacking)…")
    try:
        if sys.platform == "win32":
            # WOF/LZX: the strongest transparent compression Windows has; reads decompress on the fly.
            r = subprocess.run(["compact", "/c", "/s", "/i", "/q", "/exe:lzx", str(path / "*")], cwd=str(path),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=_flags())
            return r.returncode == 0
        if sys.platform == "darwin":
            tmp = path.with_name(path.name + ".compressing")
            shutil.rmtree(tmp, ignore_errors=True)
            r = subprocess.run(["ditto", "--hfsCompression", str(path), str(tmp)],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if r.returncode != 0:
                shutil.rmtree(tmp, ignore_errors=True)
                return False
            old = path.with_name(path.name + ".old")
            path.rename(old)
            tmp.rename(path)
            shutil.rmtree(old, ignore_errors=True)
            return True
    except (OSError, subprocess.SubprocessError):
        return False
    return False


def _defender() -> str | None:
    """Microsoft Defender's command-line scanner, if this is Windows and Defender is present."""
    if sys.platform != "win32":
        return None
    platform_dir = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft" / "Windows Defender" / "Platform"
    found = sorted(platform_dir.glob("*/MpCmdRun.exe"), reverse=True) if platform_dir.is_dir() else []
    classic = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Windows Defender" / "MpCmdRun.exe"
    for exe in [*found, classic]:
        if exe.is_file():
            return str(exe)
    return None


class UnsafeDownload(RuntimeError):
    pass


def scan(path: Path, progress: Progress | None = None, label: str = "the download") -> bool | None:
    """Scan a file or folder with Microsoft Defender. True: clean. None: no scanner here (not Windows, Defender off
    or replaced by another antivirus, which scans on its own). Raises UnsafeDownload if a threat is found."""
    exe = _defender()
    if not exe:
        return None
    if progress:
        progress(None, f"Checking {label} with Microsoft Defender…")
    try:
        r = subprocess.run([exe, "-Scan", "-ScanType", "3", "-File", str(Path(path).resolve()), "-DisableRemediation"],
                           capture_output=True, text=True, errors="replace", timeout=1800, creationflags=_flags())
    except (OSError, subprocess.SubprocessError):
        return None
    return _verdict(r.stdout or "", label)


def _verdict(output: str, label: str) -> bool | None:
    """Read MpCmdRun's report. Its exit code alone can't be trusted: 2 means both 'threats found' and 'failed'."""
    import re
    found = re.search(r"found (\d+) threats", output, re.I)
    if (found and int(found.group(1)) > 0) or re.search(r"^Threat\s*:", output, re.M):
        name = re.search(r"^Threat\s*:\s*(.+)$", output, re.M)
        raise UnsafeDownload(f"Microsoft Defender flagged {label}" + (f" ({name.group(1).strip()})" if name else "")
                             + " - it was deleted and not installed")
    return True if re.search(r"found no threats", output, re.I) else None


def _check_source(url: str, hosts: tuple[str, ...]) -> None:
    from urllib.parse import urlparse
    u = urlparse(url)
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not any(host == h or host.endswith("." + h) for h in hosts):
        raise UnsafeDownload(f"refusing to download from {host or url}: not an expected HTTPS source")


def _download(url: str, dest: Path, progress: Progress, cancel: threading.Event, label: str) -> None:
    import httpx
    with httpx.stream("GET", url, follow_redirects=True, timeout=60,
                      headers={"User-Agent": "Panoptes (https://www.panoptes.terrint.com)"}) as r:
        r.raise_for_status()
        total = int(r.headers.get("content-length") or 0)
        got, last = 0, 0.0
        with dest.open("wb") as fh:
            for chunk in r.iter_bytes(1 << 20):
                if cancel.is_set():
                    raise Cancelled()
                fh.write(chunk)
                got += len(chunk)
                if time.monotonic() - last > 0.25:
                    last = time.monotonic()
                    progress(got / total if total else None,
                             f"Downloading {label}: {got / 1e6:.0f}" + (f" of {total / 1e6:.0f} MB" if total else " MB"))


def _fetch_verified(url: str, sha256: str, dest: Path, progress: Progress, cancel: threading.Event, label: str,
                    hosts: tuple[str, ...]) -> bool | None:
    """Download over HTTPS from an expected host, check it against the publisher's SHA-256 and scan it. Returns the
    scan result (see scan); raises UnsafeDownload if anything doesn't match."""
    import hashlib
    _check_source(url, hosts)
    _download(url, dest, progress, cancel, label)
    h = hashlib.sha256()
    with dest.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != sha256.lower():
        dest.unlink(missing_ok=True)
        raise UnsafeDownload(f"{label} doesn't match its publisher's checksum - deleted, not installed")
    return scan(dest, progress, label)


class Component:
    key = ""
    title = ""
    description = ""
    size_hint = ""

    @property
    def path(self) -> Path:
        return COMP_DIR / self.key

    def meta(self) -> dict:
        try:
            return json.loads((self.path / "component.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def _write_meta(self, **meta) -> None:
        (self.path / "component.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")

    def installed(self) -> bool:
        return bool(self.meta().get("installed"))

    def status(self) -> Status:
        m = self.meta()
        if not m.get("installed"):
            return Status(False)
        on_disk, size = _disk_usage(self.path)
        return Status(True, m.get("version", ""), on_disk, size, on_disk < size * 0.9, m.get("note", ""))

    def install(self, progress: Progress, cancel: threading.Event) -> None:
        raise NotImplementedError

    def remove(self) -> None:
        if self.path.exists():
            shutil.rmtree(self.path, ignore_errors=True)
        if self.path.exists():           # a file still in use (the browser running) - try again shortly
            time.sleep(1.5)
            shutil.rmtree(self.path, ignore_errors=True)


# ----------------------------------------------------------------------------- the Panoptes browser

CFT_URL = "https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions-with-downloads.json"
CFT_HOSTS = ("storage.googleapis.com", "dl.google.com")


def _cft_platform() -> str:
    if sys.platform == "win32":
        return "win64"
    if sys.platform == "darwin":
        return "mac-arm64" if platform.machine() in ("arm64", "aarch64") else "mac-x64"
    return "linux64"


class BrowserComponent(Component):
    key = "browser"
    title = "Panoptes browser"
    description = ("A Chromium browser that only Panoptes uses: web searches without an API key, sites behind bot "
                   "walls, captchas solved inside the app, and the Browser tab for opening what Panoptes finds. "
                   "Your own browsers and profiles are never touched.")
    size_hint = "about 215 MB download, about 200 MB on disk once compressed"

    def executable(self) -> str | None:
        exe = self.meta().get("exe")
        if exe and (self.path / exe).exists():
            return str(self.path / exe)
        return None

    def install(self, progress: Progress, cancel: threading.Event) -> None:
        import httpx
        import zipfile
        progress(None, "Finding the latest Chrome for Testing build…")
        plat = _cft_platform()
        data = httpx.get(CFT_URL, timeout=30, follow_redirects=True).json()
        stable = data["channels"]["Stable"]
        url = next(d["url"] for d in stable["downloads"]["chrome"] if d["platform"] == plat)
        _check_source(url, CFT_HOSTS)
        tmp_root = Path(tempfile.mkdtemp(prefix="panoptes-component-"))
        try:
            archive = tmp_root / "browser.zip"
            _download(url, archive, progress, cancel, f"Panoptes browser {stable['version']}")
            scanned = scan(archive, progress, "the Panoptes browser download")
            progress(None, "Unpacking…")
            staging = COMP_DIR / "browser.new"
            shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir(parents=True)
            if sys.platform == "darwin":       # keeps the app bundle's symlinks and permissions
                subprocess.run(["ditto", "-x", "-k", str(archive), str(staging)], check=True)
            elif sys.platform.startswith("linux"):
                subprocess.run(["unzip", "-q", str(archive), "-d", str(staging)], check=True)
            else:
                with zipfile.ZipFile(archive) as z:
                    z.extractall(staging)
            if cancel.is_set():
                raise Cancelled()
            folder = f"chrome-{plat}"
            exe = {"win64": f"{folder}/chrome.exe", "linux64": f"{folder}/chrome"}.get(
                plat, f"{folder}/Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing")
            if not (staging / exe).exists():
                raise RuntimeError("the download didn't contain the browser")
            self.remove()
            staging.rename(self.path)
            compressed = compress_dir(self.path, progress)
            self._write_meta(installed=True, version=stable["version"], exe=exe, compressed=compressed,
                             source=url, when=time.strftime("%Y-%m-%d"), scanned=bool(scanned))
            progress(1.0, f"Panoptes browser {stable['version']} installed")
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)
            shutil.rmtree(COMP_DIR / "browser.new", ignore_errors=True)


# ----------------------------------------------------------------------------- GeoCLIP

class GeoClipComponent(Component):
    key = "geoclip"
    title = "GeoCLIP photo geolocation"
    description = ("An AI that estimates where a photo was taken from what it shows - offline, no API key. Used by "
                   "visual geolocation for photos and screenshots. Loaded only while a photo is being analysed.")
    size_hint = "about 2.5 GB download (PyTorch for CPUs and the model)"

    @property
    def site(self) -> Path:
        return self.path / "site"

    def activate(self) -> bool:
        """Make the component importable for this process (only when a photo actually needs it)."""
        if not self.installed():
            return False
        site = str(self.site)
        if site not in sys.path:
            # last on the path: Panoptes' own packages (numpy, Pillow, httpx...) always win, and only what's
            # missing - PyTorch, GeoCLIP, transformers - comes from the component
            sys.path.append(site)
        os.environ.setdefault("HF_HOME", str(self.path / "models"))
        os.environ.setdefault("TORCH_HOME", str(self.path / "models"))
        return True

    def install(self, progress: Progress, cancel: threading.Event) -> None:
        py = Path(sys.executable)
        if py.name.lower() == "pythonw.exe" and (py.parent / "python.exe").exists():
            py = py.parent / "python.exe"
        staging = COMP_DIR / "geoclip.new"
        shutil.rmtree(staging, ignore_errors=True)
        (staging / "site").mkdir(parents=True)
        env = {**os.environ, "PIP_USER": "0", "PYTHONNOUSERSITE": "1", "PYTHONIOENCODING": "utf-8",
               "HF_HOME": str(staging / "models"),
               "TORCH_HOME": str(staging / "models")}
        # CPU-only PyTorch: the default Linux wheels carry ~2 GB of GPU libraries nobody here needs.
        cmd = [str(py), "-m", "pip", "install", "--disable-pip-version-check", "--no-warn-script-location",
               "--target", str(staging / "site"), "--index-url", "https://download.pytorch.org/whl/cpu",
               "--extra-index-url", "https://pypi.org/simple", "geoclip"]
        steps = [("Installing PyTorch and GeoCLIP (this is the big part)…", cmd),
                 ("Downloading the GeoCLIP model…",
                  [str(py), "-P", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from geoclip import GeoCLIP; GeoCLIP()",
                   str(staging / "site")])]
        try:
            for message, args in steps:
                progress(None, message)
                proc = subprocess.Popen(args, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                        encoding="utf-8", errors="replace", creationflags=_flags())
                tail: list[str] = []
                for line in proc.stdout:          # type: ignore[union-attr]
                    if cancel.is_set():
                        proc.kill()
                        raise Cancelled()
                    line = line.strip()
                    if line:
                        tail = (tail + [line])[-15:]
                        if line.startswith(("Downloading", "Collecting", "Installing", "Successfully")):
                            progress(None, f"{message.split('…')[0]}: {line[:110]}")
                if proc.wait() != 0:
                    raise RuntimeError("\n".join(tail[-6:]) or "installation failed")
            scanned = scan(staging, progress, "GeoCLIP")
            self.remove()
            staging.rename(self.path)
            compressed = compress_dir(self.path, progress)
            self._write_meta(installed=True, version="GeoCLIP", compressed=compressed, when=time.strftime("%Y-%m-%d"),
                             scanned=bool(scanned))
            progress(1.0, "GeoCLIP installed")
        finally:
            shutil.rmtree(staging, ignore_errors=True)


# ----------------------------------------------------------------------------- graphics card

def nvidia() -> bool:
    """Is there an NVIDIA graphics card with its driver?"""
    return shutil.which("nvidia-smi") is not None or (sys.platform == "win32" and Path(
        os.environ.get("SystemRoot", "C:/Windows"), "System32", "nvidia-smi.exe").exists())


class GpuComponent(Component):
    """Reading text in pictures on the graphics card. Measured on a laptop with an RTX 4070: 0.5 s a picture with
    DirectML against 4 s on the processor, the same text read. Face detection takes 12 ms either way and stays where it
    is. On macOS the standard runtime already uses the Neural Engine (CoreML), so there is nothing to install."""
    key = "gpu"
    title = "Graphics card acceleration"
    description = ("Reads text in pictures on the graphics card, about eight times faster than on the processor. "
                   "Windows: DirectML, which works with NVIDIA, AMD and Intel graphics. Linux: NVIDIA CUDA. Used "
                   "whenever it is installed; Panoptes falls back to the processor by itself if the card can't be used.")

    @property
    def size_hint(self) -> str:
        return ("about 75 MB download" if sys.platform == "win32" else
                "about 2 GB download (CUDA libraries)" if nvidia() else "needs an NVIDIA graphics card on Linux")

    @property
    def site(self) -> Path:
        return self.path / "site"

    def activate(self) -> bool:
        """First on the path, before the runtime that comes with Panoptes is loaded."""
        if not self.installed() or sys.platform == "darwin":
            return False
        site = str(self.site)
        if site not in sys.path:
            sys.path.insert(0, site)
        return True

    def install(self, progress: Progress, cancel: threading.Event) -> None:
        if sys.platform == "darwin":
            raise RuntimeError("not needed on macOS: the Neural Engine is used without it")
        if sys.platform != "win32" and not nvidia():
            raise RuntimeError("no NVIDIA graphics card found")
        py = Path(sys.executable)
        if py.name.lower() == "pythonw.exe" and (py.parent / "python.exe").exists():
            py = py.parent / "python.exe"
        staging = COMP_DIR / "gpu.new"
        shutil.rmtree(staging, ignore_errors=True)
        (staging / "site").mkdir(parents=True)
        env = {**os.environ, "PIP_USER": "0", "PYTHONNOUSERSITE": "1", "PYTHONIOENCODING": "utf-8"}
        # only the runtime itself: numpy and the rest come from Panoptes
        wanted = ["--no-deps", "onnxruntime-directml"] if sys.platform == "win32" else ["onnxruntime-gpu[cuda,cudnn]"]
        cmd = [str(py), "-m", "pip", "install", "--disable-pip-version-check", "--no-warn-script-location",
               "--target", str(staging / "site"), *wanted]
        try:
            progress(None, "Installing the graphics card runtime…")
            proc = subprocess.Popen(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                    encoding="utf-8", errors="replace", creationflags=_flags())
            tail: list[str] = []
            for line in proc.stdout:          # type: ignore[union-attr]
                if cancel.is_set():
                    proc.kill()
                    raise Cancelled()
                if line.strip():
                    tail = (tail + [line.strip()])[-15:]
                    progress(None, line.strip()[:120])
            if proc.wait() != 0:
                raise RuntimeError("\n".join(tail[-6:]) or "installation failed")
            if sys.platform != "win32":       # keep only what CUDA needs next to the runtime; the rest is Panoptes'
                for extra in (staging / "site").iterdir():
                    if not extra.name.lower().startswith(("onnxruntime", "nvidia")):
                        shutil.rmtree(extra, ignore_errors=True) if extra.is_dir() else extra.unlink()
            scanned = scan(staging, progress, "the graphics card runtime")
            self.remove()
            staging.rename(self.path)
            self._write_meta(installed=True, version="DirectML" if sys.platform == "win32" else "CUDA",
                             when=time.strftime("%Y-%m-%d"), scanned=bool(scanned))
            progress(1.0, "Graphics card acceleration installed")
        finally:
            shutil.rmtree(staging, ignore_errors=True)


# ----------------------------------------------------------------------------- Tor

TOR_BASE = "https://dist.torproject.org/torbrowser/"


class TorComponent(Component):
    key = "tor"
    title = "Tor"
    description = ("The official Tor client from the Tor Project, for dark-web lookups. It runs only while a "
                   "dark-web search needs it and stops when Panoptes exits. Not needed if Tor Browser is running. "
                   "On macOS and Linux install Tor with your package manager instead.")
    size_hint = "about 20 MB download, Windows only"

    def executable(self) -> str | None:
        exe = self.path / "tor" / "tor.exe"
        return str(exe) if self.installed() and exe.exists() else None

    def install(self, progress: Progress, cancel: threading.Event) -> None:
        import re
        import tarfile
        import httpx
        if sys.platform != "win32":
            how = "brew install tor" if sys.platform == "darwin" else "sudo apt install tor (or dnf / pacman)"
            raise RuntimeError(f"install Tor with your package manager: {how}")
        progress(None, "Finding the latest Tor release…")
        idx = httpx.get(TOR_BASE, timeout=30, follow_redirects=True).text
        versions = sorted(set(re.findall(r'href="(\d+\.\d+(?:\.\d+)?)/"', idx)),
                          key=lambda v: [int(x) for x in v.split(".")])
        for ver in reversed(versions[-4:]):
            listing = httpx.get(f"{TOR_BASE}{ver}/", timeout=30, follow_redirects=True).text
            m = re.search(r"tor-expert-bundle-windows-x86_64-[\d.]+\.tar\.gz", listing)
            if m:
                break
        else:
            raise RuntimeError("no Tor Expert Bundle for Windows found on torproject.org")
        name, url = m.group(0), f"{TOR_BASE}{ver}/{m.group(0)}"
        # the Tor Project's published checksums for this release
        sums = httpx.get(f"{TOR_BASE}{ver}/sha256sums-signed-build.txt", timeout=30, follow_redirects=True).text
        want = next((ln.split()[0].lower() for ln in sums.splitlines() if ln.strip().endswith(name)), None)
        if not want:
            raise UnsafeDownload("the Tor Project publishes no checksum for this download - not installing it")
        tmp_root = Path(tempfile.mkdtemp(prefix="panoptes-component-"))
        staging = COMP_DIR / "tor.new"
        try:
            archive = tmp_root / name
            scanned = _fetch_verified(url, want, archive, progress, cancel, f"Tor {ver}", ("torproject.org",))
            shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir(parents=True)
            with tarfile.open(archive, mode="r:gz") as tar:
                tar.extractall(staging, filter="data")
            if not (staging / "tor" / "tor.exe").exists():
                raise RuntimeError("the download didn't contain tor.exe")
            self.remove()
            staging.rename(self.path)
            compressed = compress_dir(self.path, progress)
            self._write_meta(installed=True, version=ver, source=url, sha256=want, scanned=bool(scanned),
                             compressed=compressed, when=time.strftime("%Y-%m-%d"))
            progress(1.0, f"Tor {ver} installed")
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)
            shutil.rmtree(staging, ignore_errors=True)


# ----------------------------------------------------------------------------- ExifTool

class ExifToolComponent(Component):
    key = "exiftool"
    title = "ExifTool"
    description = ("Phil Harvey's ExifTool, the standard reader for photo and document metadata (camera, GPS, "
                   "author, software). Used when Panoptes examines a file or image. On macOS and Linux install it "
                   "with your package manager instead.")
    size_hint = "about 11 MB download, Windows only"

    def executable(self) -> str | None:
        exe = self.meta().get("exe")
        return str(self.path / exe) if exe and self.installed() and (self.path / exe).exists() else None

    def install(self, progress: Progress, cancel: threading.Event) -> None:
        import re
        import zipfile
        import httpx
        if sys.platform != "win32":
            how = "brew install exiftool" if sys.platform == "darwin" else "sudo apt install libimage-exiftool-perl"
            raise RuntimeError(f"install ExifTool with your package manager: {how}")
        progress(None, "Finding the latest ExifTool release…")
        sums = httpx.get("https://exiftool.org/checksums.txt", timeout=30, follow_redirects=True).text
        m = re.search(r"SHA2-256\((exiftool-(\d+\.\d+)_64\.zip)\)=\s*([0-9a-f]{64})", sums)
        if not m:
            raise UnsafeDownload("exiftool.org publishes no checksum for the Windows download - not installing it")
        name, ver, want = m.groups()
        url = f"https://downloads.sourceforge.net/project/exiftool/{name}"
        tmp_root = Path(tempfile.mkdtemp(prefix="panoptes-component-"))
        staging = COMP_DIR / "exiftool.new"
        try:
            archive = tmp_root / name
            scanned = _fetch_verified(url, want, archive, progress, cancel, f"ExifTool {ver}", ("sourceforge.net",))
            shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir(parents=True)
            with zipfile.ZipFile(archive) as z:
                z.extractall(staging)            # zipfile keeps every member inside staging
            found = next(staging.rglob("exiftool(-k).exe"), None) or next(staging.rglob("exiftool.exe"), None)
            if not found:
                raise RuntimeError("the download didn't contain exiftool.exe")
            exe = found.with_name("exiftool.exe")
            if found != exe:
                found.rename(exe)                # without "(-k)" it doesn't wait for a key press
            rel = exe.relative_to(staging).as_posix()
            self.remove()
            staging.rename(self.path)
            compressed = compress_dir(self.path, progress)
            self._write_meta(installed=True, version=ver, exe=rel, source=url, sha256=want, scanned=bool(scanned),
                             compressed=compressed, when=time.strftime("%Y-%m-%d"))
            progress(1.0, f"ExifTool {ver} installed")
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)
            shutil.rmtree(staging, ignore_errors=True)


COMPONENTS: dict[str, Component] = {c.key: c for c in (BrowserComponent(), GeoClipComponent(), GpuComponent(), TorComponent(),
                                                          ExifToolComponent())}


def get(key: str) -> Component:
    return COMPONENTS[key]


def human(n: float) -> str:
    """1536 -> '1.5 KB', 734003200 -> '700 MB'."""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if n >= 100 or unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"
