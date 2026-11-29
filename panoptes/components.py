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
        tmp_root = Path(tempfile.mkdtemp(prefix="panoptes-component-"))
        try:
            archive = tmp_root / "browser.zip"
            _download(url, archive, progress, cancel, f"Panoptes browser {stable['version']}")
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
                             source=url, when=time.strftime("%Y-%m-%d"))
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
                  [str(py), "-c", "import sys; sys.path.insert(0, sys.argv[1]); from geoclip import GeoCLIP; GeoCLIP()",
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
            self.remove()
            staging.rename(self.path)
            compressed = compress_dir(self.path, progress)
            self._write_meta(installed=True, version="GeoCLIP", compressed=compressed, when=time.strftime("%Y-%m-%d"))
            progress(1.0, "GeoCLIP installed")
        finally:
            shutil.rmtree(staging, ignore_errors=True)


COMPONENTS: dict[str, Component] = {c.key: c for c in (BrowserComponent(), GeoClipComponent())}


def get(key: str) -> Component:
    return COMPONENTS[key]


def human(n: float) -> str:
    """1536 -> '1.5 KB', 734003200 -> '700 MB'."""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if n >= 100 or unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"
