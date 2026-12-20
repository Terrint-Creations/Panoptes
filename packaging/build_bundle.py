"""Build the ready-to-run Panoptes download for the current OS.

    python packaging/build_bundle.py

Windows -> dist/Panoptes-Setup-windows-<arch>.exe and dist/Panoptes-windows-<arch>.zip
    Panoptes.exe (desktop app), panoptes-cli.exe (terminal) and a private copy of the official embeddable
    Python from python.org in runtime\\. The installer (Inno Setup, per user, no admin prompt) is what the
    website offers; the zip is the same folder for people who'd rather not install.
Linux   -> dist/Panoptes-linux-<arch>.AppImage and dist/Panoptes-linux-<arch>.tar.gz
    One file that runs as it is (the website's download), plus the same app as a folder. Both use a
    relocatable Python (python-build-standalone).
macOS   -> dist/Panoptes-macos-arm64.dmg (Apple Silicon) or dist/Panoptes-macos-x64.dmg (Intel)
    Panoptes.app with its own relocatable Python inside Contents/Resources/runtime; drag it to Applications.

<arch> is x64 or arm64, the architecture of the machine running this script. The downloads contain only what's
needed to run Panoptes, not the project sources. The Windows build must run on the same Python version it bundles
(it reads it from the interpreter running this script).
"""
from __future__ import annotations

import io
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tomllib
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "packaging"
DIST = ROOT / "dist"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
UA = {"User-Agent": "panoptes-build"}
ARCH = "arm64" if platform.machine().lower() in ("arm64", "aarch64") else "x64"

README = """Panoptes {version}
==================

The many-eyed OSINT tool. https://www.panoptes.terrint.com

{start}

Your cases, settings and logs are stored in your home folder under .panoptes, not here, so you can
replace this folder with a newer download at any time.

Panoptes is free software under the GNU GPL v3.0 or later (see LICENSE.txt).
Source code: https://github.com/Terrint-Creations/Panoptes
Only investigate people and organisations you have a legitimate reason and the legal right to look into.
"""


def fetch(url: str, tries: int = 4) -> bytes:
    """Download, retrying transient failures. GitHub API calls use the workflow's token when there is one:
    anonymous calls from shared CI runners hit the API rate limit."""
    import time
    headers = dict(UA)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    for attempt in range(tries):
        print(f"  downloading {url}" + (f" (attempt {attempt + 1})" if attempt else ""))
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=300) as r:
                return r.read()
        except OSError as exc:            # URLError / HTTPError / timeouts
            if attempt == tries - 1:
                raise
            print(f"  failed ({exc}) - retrying")
            time.sleep(10 * (attempt + 1))
    raise RuntimeError("unreachable")


OPTIONAL = ("faces", "ocr", "scan")     # extras whose packages don't publish wheels for every platform (e.g. Windows on ARM)


def pip_install(python: list[str], extra: list[str], site_of) -> None:
    env = {**os.environ, "PIP_USER": "0"}
    base = [*python, "-m", "pip", "install", "--disable-pip-version-check", "--no-warn-script-location",
            "--prefer-binary", *extra]
    extras = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["optional-dependencies"]
    required = [e for e in extras if e not in ("all", *OPTIONAL)]
    subprocess.run([*base, f"{ROOT}[{','.join(required)}]"], check=True, env=env)
    # Face matching and OCR are optional: where a package has no ready-made wheel, Panoptes ships without that
    # feature (and says so in Settings) instead of failing the whole build.
    for name in OPTIONAL:
        r = subprocess.run([*base, "--upgrade", "--only-binary=:all:", *extras[name]], env=env)
        if r.returncode:
            print(f"::warning::optional feature '{name}' has no wheels for this platform; building without it")
    site = site_of()
    if not (site / "cv2").exists():
        return
    # rapidocr pulls in the full opencv-python next to opencv-python-headless. Both install the same cv2 package,
    # and the full one adds GUI/video libraries (a whole Qt 5 on Linux) that Panoptes never uses. Keep headless only.
    shutil.rmtree(site / "cv2", ignore_errors=True)
    for d in list(site.glob("opencv_python-*.dist-info")) + list(site.glob("opencv_python_headless-*.dist-info")):
        shutil.rmtree(d, ignore_errors=True)
    shutil.rmtree(site / "opencv_python.libs", ignore_errors=True)
    subprocess.run([*base, "--no-deps", "--only-binary=:all:", "opencv-python-headless>=4.8"], check=True, env=env)


def trim(site: Path) -> None:
    """Drop files Panoptes never uses: caches, tests, Qt tools and translations."""
    for d in list(site.rglob("__pycache__")) + [p for p in site.rglob("tests") if p.is_dir()]:
        shutil.rmtree(d, ignore_errors=True)
    qt = site / "PySide6"
    for pattern in ("translations", "qml", "examples", "include", "typesystems", "glue", "scripts",
                    "designer*", "linguist*", "assistant*", "lupdate*", "lrelease*", "uic*", "rcc*",
                    "qmllint*", "qmlformat*", "qmlls*", "balsam*", "qsb*", "svgtoqml*", "opengl32sw.dll"):
        for p in qt.glob(pattern):
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    # Qt Quick/QML/PDF and OpenCV's video codec aren't used by Panoptes (widgets + still images only).
    for pattern in ("Qt6Quick*", "Qt6Qml*", "Qt6Pdf*", "Qt6ShaderTools*", "Qt6VirtualKeyboard*", "QtQuick*", "QtQml*",
                    "QtPdf*", "libQt6Quick*", "libQt6Qml*", "libQt6Pdf*", "Qt/lib/libQt6Quick*", "Qt/lib/libQt6Qml*",
                    "Qt/lib/libQt6Pdf*", "Qt/qml", "plugins/platforminputcontexts/*virtualkeyboard*",
                    "Qt/plugins/platforminputcontexts/*virtualkeyboard*"):
        for p in qt.glob(pattern):
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
    for p in (site / "cv2").glob("opencv_videoio_ffmpeg*"):
        p.unlink()
    shutil.rmtree(site / "bin", ignore_errors=True)


def eye_png(size: int = 256):
    """The Panoptes eye, drawn with Pillow (same geometry as the app icon and packaging/panoptes.svg)."""
    from PIL import Image, ImageDraw
    s = size * 4
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = s / 2

    def circle(r, **kw):
        d.ellipse([c - r, c - r, c + r, c + r], **kw)
    circle(s * 0.44, fill="#0d1117", outline="#d4a017", width=round(s * 0.07))
    circle(s * 0.25, fill="#e8b830")
    circle(s * 0.11, fill="#0d1117")
    d.ellipse([c - s * 0.105, c - s * 0.105, c - s * 0.035, c - s * 0.035], fill="#ffffff")
    return im.resize((size, size), Image.LANCZOS)


# ----------------------------------------------------------------------------- Windows

def build_windows() -> Path:
    from build_launcher import find_csc
    ver = platform.python_version()
    tag = "".join(ver.split(".")[:2])
    out = DIST / "Panoptes"
    shutil.rmtree(out, ignore_errors=True)
    runtime = out / "runtime"
    runtime.mkdir(parents=True)

    print(f"[1/4] Embeddable Python {ver}")
    zipfile.ZipFile(io.BytesIO(fetch(f"https://www.python.org/ftp/python/{ver}/python-{ver}-embed-{'arm64' if ARCH == 'arm64' else 'amd64'}.zip"))).extractall(runtime)
    (runtime / f"python{tag}._pth").write_text(f"python{tag}.zip\n.\nLib\\site-packages\nimport site\n", encoding="ascii")

    print("[2/4] Panoptes and its dependencies")
    site = runtime / "Lib" / "site-packages"
    pip_install([sys.executable], ["--target", str(site)], lambda: site)
    trim(site)

    print("[3/4] Launchers")
    icon = PKG / "panoptes.ico"
    eye_png(256).save(icon, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    build = ROOT / "build"
    build.mkdir(exist_ok=True)
    gui_src = (PKG / "launcher.cs").read_text(encoding="utf-8").replace("@@PYTHONW@@", "").replace("@@REPO@@", "")
    (build / "launcher_portable.cs").write_text(gui_src, encoding="utf-8")
    csc = str(find_csc())
    common = ["/nologo", "/optimize+", f"/win32icon:{icon}"]
    subprocess.run([csc, *common, "/target:winexe", f"/out:{out / 'Panoptes.exe'}", "/r:System.Windows.Forms.dll",
                    str(build / "launcher_portable.cs")], check=True)
    subprocess.run([csc, *common, "/target:exe", f"/out:{out / 'panoptes-cli.exe'}", str(PKG / "cli_launcher.cs")],
                   check=True)
    (out / "Add shortcuts.cmd").write_text(
        "@echo off\r\nrem Adds Panoptes to the Desktop and the Start Menu.\r\n"
        "powershell -NoProfile -ExecutionPolicy Bypass -Command \"$t=Join-Path '%~dp0' 'Panoptes.exe';"
        "$w=New-Object -ComObject WScript.Shell;"
        "foreach($d in @([Environment]::GetFolderPath('Desktop'),(Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs'))){"
        "$s=$w.CreateShortcut((Join-Path $d 'Panoptes.lnk'));$s.TargetPath=$t;$s.WorkingDirectory='%~dp0';"
        "$s.IconLocation=$t+',0';$s.Description='Panoptes OSINT';$s.Save()}\"\r\n"
        "echo Shortcuts added to the Desktop and Start Menu.\r\npause\r\n", encoding="utf-8")
    shutil.copy(ROOT / "LICENSE", out / "LICENSE.txt")
    (out / "README.txt").write_text(README.format(version=VERSION, start=(
        "Desktop app:  double-click Panoptes.exe\n"
        "              (run \"Add shortcuts.cmd\" once to put it on the Desktop and in the Start Menu)\n"
        "Terminal:     panoptes-cli.exe search <username | email | phone | name | domain | ip | file>\n"
        "              panoptes-cli.exe --help\n\n"
        "Windows may show \"Windows protected your PC\" the first time, because Panoptes is a new, unsigned\n"
        "app. Click \"More info\" and then \"Run anyway\".")).replace("\n", "\r\n"), encoding="utf-8")

    print("[4/4] Installer and archive")
    archive = DIST / f"Panoptes-windows-{ARCH}.zip"
    archive.unlink(missing_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(out.rglob("*")):
            if f.is_file():
                z.write(f, Path("Panoptes") / f.relative_to(out))
    iscc = find_iscc()
    if not iscc:
        print("::warning::Inno Setup (ISCC.exe) not found - built the zip only")
        return archive
    setup = DIST / f"Panoptes-Setup-windows-{ARCH}.exe"
    setup.unlink(missing_ok=True)
    subprocess.run([str(iscc), "/Q", f"/DAppVersion={VERSION}", f"/DArch={ARCH}", f"/DSource={out}",
                    f"/DOutDir={DIST}", f"/DIcon={icon}", str(PKG / "windows" / "panoptes.iss")], check=True)
    return setup


def find_iscc() -> Path | None:
    found = shutil.which("ISCC") or shutil.which("iscc")
    if found:
        return Path(found)
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        for sub in ("Inno Setup 6", r"Programs\Inno Setup 6"):
            if base and (Path(base) / sub / "ISCC.exe").exists():
                return Path(base) / sub / "ISCC.exe"
    return None


# ----------------------------------------------------------------------------- Linux

def standalone_python_url(minor: str = "3.12", triple: str = "x86_64-unknown-linux-gnu") -> str:
    rel = json.loads(fetch("https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest"))
    pat = re.compile(rf"cpython-{re.escape(minor)}\.\d+\+\d+-{re.escape(triple)}-install_only_stripped\.tar\.gz$")
    for a in rel["assets"]:
        if pat.search(a["name"]):
            return a["browser_download_url"]
    raise SystemExit("No matching python-build-standalone asset found")


def build_linux() -> Path:
    triple = "aarch64-unknown-linux-gnu" if ARCH == "arm64" else "x86_64-unknown-linux-gnu"
    out = DIST / "panoptes"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)

    print(f"[1/5] Relocatable Python ({triple})")
    with tarfile.open(fileobj=io.BytesIO(fetch(standalone_python_url(triple=triple))), mode="r:gz") as t:
        t.extractall(out, filter="data")
    (out / "python").rename(out / "runtime")
    py = out / "runtime" / "bin" / "python3"

    print("[2/5] Panoptes and its dependencies")
    site_of = lambda: next((out / "runtime" / "lib").glob("python3.*")) / "site-packages"
    pip_install([str(py)], [], site_of)
    site = site_of()
    trim(site)
    for p in (out / "runtime" / "bin").iterdir():   # pip's console scripts have absolute shebangs; ours don't
        if p.name.startswith("panoptes"):
            p.unlink()

    print("[3/5] Launchers")
    for name, module in (("panoptes", "panoptes"), ("panoptes-gui", "panoptes.gui")):
        f = out / name
        f.write_text('#!/bin/sh\nHERE="$(dirname "$(readlink -f "$0")")"\n'
                     f'exec "$HERE/runtime/bin/python3" -P -m {module} "$@"\n', encoding="utf-8")
        f.chmod(0o755)
    shutil.copy(PKG / "linux" / "bundle-install.sh", out / "install.sh")
    (out / "install.sh").chmod(0o755)
    shutil.copy(PKG / "linux" / "panoptes.desktop", out / "panoptes.desktop")
    shutil.copy(PKG / "panoptes.svg", out / "panoptes.svg")
    shutil.copy(ROOT / "LICENSE", out / "LICENSE.txt")
    (out / "README.txt").write_text(README.format(version=VERSION, start=(
        "Desktop app:  ./panoptes-gui\n"
        "Terminal:     ./panoptes search <username | email | phone | name | domain | ip | file>\n\n"
        "Run ./install.sh once to add Panoptes to your applications menu and put the panoptes and\n"
        "panoptes-gui commands on your PATH (~/.local/bin). Nothing is installed system-wide.\n"
        "If the desktop app reports a Qt \"xcb\" error, install libxcb-cursor0 (Debian / Ubuntu).")), encoding="utf-8")

    print("[4/5] Archive")
    archive = DIST / f"Panoptes-linux-{ARCH}.tar.gz"
    archive.unlink(missing_ok=True)
    with tarfile.open(archive, "w:gz", compresslevel=9) as t:
        t.add(out, arcname="panoptes")

    print("[5/5] AppImage")
    return build_appimage(out)


def build_appimage(folder: Path) -> Path:
    """One self-contained file: double-click it for the desktop app, or run it with arguments as the terminal tool."""
    machine = "aarch64" if ARCH == "arm64" else "x86_64"
    appdir = DIST / "Panoptes.AppDir"
    shutil.rmtree(appdir, ignore_errors=True)
    (appdir / "usr").mkdir(parents=True)
    shutil.copytree(folder / "runtime", appdir / "usr" / "runtime", symlinks=True)
    shutil.copy(PKG / "linux" / "AppRun", appdir / "AppRun")
    (appdir / "AppRun").chmod(0o755)
    desktop = (PKG / "linux" / "panoptes.desktop").read_text(encoding="utf-8").replace("@@EXEC@@", "panoptes")
    (appdir / "panoptes.desktop").write_text(desktop.replace(" %F", " --gui %F"), encoding="utf-8")
    shutil.copy(PKG / "panoptes.svg", appdir / "panoptes.svg")
    eye_png(256).save(appdir / "panoptes.png")
    shutil.copy(appdir / "panoptes.png", appdir / ".DirIcon")
    shutil.copy(ROOT / "LICENSE", appdir / "LICENSE.txt")

    tool = DIST / f"appimagetool-{machine}.AppImage"
    if not tool.exists():
        rel = json.loads(fetch("https://api.github.com/repos/AppImage/appimagetool/releases/tags/continuous"))
        url = next(a["browser_download_url"] for a in rel["assets"] if a["name"] == f"appimagetool-{machine}.AppImage")
        tool.write_bytes(fetch(url))
        tool.chmod(0o755)
    image = DIST / f"Panoptes-linux-{ARCH}.AppImage"
    image.unlink(missing_ok=True)
    env = {**os.environ, "ARCH": machine, "APPIMAGE_EXTRACT_AND_RUN": "1", "VERSION": VERSION}
    for k in ("GITHUB_ACTIONS", "GITHUB_REPOSITORY"):     # no update-information guessing from the CI environment
        env.pop(k, None)
    subprocess.run([str(tool), "--no-appstream", str(appdir), str(image)], check=True, env=env)
    for z in DIST.glob("*.zsync"):
        z.unlink()
    image.chmod(0o755)
    shutil.rmtree(appdir, ignore_errors=True)
    tool.unlink(missing_ok=True)
    return image


# ----------------------------------------------------------------------------- macOS

INFO_PLIST = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>Panoptes</string>
  <key>CFBundleDisplayName</key><string>Panoptes</string>
  <key>CFBundleIdentifier</key><string>com.terrint.panoptes</string>
  <key>CFBundleExecutable</key><string>Panoptes</string>
  <key>CFBundleIconFile</key><string>panoptes</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>{version}</string>
  <key>CFBundleVersion</key><string>{version}</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>LSApplicationCategoryType</key><string>public.app-category.utilities</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSRequiresAquaSystemAppearance</key><false/>
  <key>NSHumanReadableCopyright</key><string>Free software under the GNU GPL v3.0 or later</string>
</dict></plist>
"""


def build_macos() -> Path:
    arch = "arm64" if platform.machine() in ("arm64", "aarch64") else "x64"
    triple = "aarch64-apple-darwin" if arch == "arm64" else "x86_64-apple-darwin"
    app = DIST / "Panoptes.app"
    shutil.rmtree(app, ignore_errors=True)
    contents = app / "Contents"
    macos, res = contents / "MacOS", contents / "Resources"
    macos.mkdir(parents=True)
    res.mkdir(parents=True)

    print(f"[1/4] Relocatable Python ({triple})")
    with tarfile.open(fileobj=io.BytesIO(fetch(standalone_python_url(triple=triple))), mode="r:gz") as t:
        t.extractall(res, filter="data")
    (res / "python").rename(res / "runtime")
    py = res / "runtime" / "bin" / "python3"

    print("[2/4] Panoptes and its dependencies")
    site_of = lambda: next((res / "runtime" / "lib").glob("python3.*")) / "site-packages"
    pip_install([str(py)], [], site_of)
    trim(site_of())
    for p in (res / "runtime" / "bin").iterdir():
        if p.name.startswith("panoptes"):
            p.unlink()

    print("[3/4] App bundle")
    (contents / "Info.plist").write_text(INFO_PLIST.format(version=VERSION), encoding="utf-8")
    eye_png(1024).save(res / "panoptes.icns")
    # The executables resolve their own location, so the app works from Applications, Downloads or a USB stick.
    for name, module in (("Panoptes", "panoptes.gui"), ("panoptes-cli", "panoptes")):
        f = macos / name
        f.write_text('#!/bin/sh\nHERE="$(cd "$(dirname "$0")" && pwd)"\n'
                     f'exec "$HERE/../Resources/runtime/bin/python3" -P -m {module} "$@"\n', encoding="utf-8")
        f.chmod(0o755)
    # Apple Silicon refuses to run unsigned native code; an ad-hoc signature is enough for a downloaded app.
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app)], check=False)

    print("[4/4] Disk image")
    stage = DIST / "dmg"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir()
    subprocess.run(["ditto", str(app), str(stage / "Panoptes.app")], check=True)
    (stage / "Applications").symlink_to("/Applications")
    shutil.copy(ROOT / "LICENSE", stage / "LICENSE.txt")
    (stage / "README.txt").write_text(README.format(version=VERSION, start=(
        "Desktop app:  drag Panoptes into Applications, then open it.\n"
        "Terminal:     /Applications/Panoptes.app/Contents/MacOS/panoptes-cli search <username | email | ...>\n"
        "              (tip: ln -s /Applications/Panoptes.app/Contents/MacOS/panoptes-cli /usr/local/bin/panoptes)\n\n"
        "Panoptes isn't notarized by Apple, so the first time macOS says it can't check it for malware:\n"
        "Control-click Panoptes in Applications and choose Open, then Open again (or System Settings >\n"
        "Privacy & Security > Open Anyway). If it still refuses, run once in Terminal:\n"
        "    xattr -dr com.apple.quarantine /Applications/Panoptes.app\n"
        "For the dark-web sources install Tor (brew install tor); for full file metadata, exiftool.")), encoding="utf-8")
    archive = DIST / f"Panoptes-macos-{arch}.dmg"
    archive.unlink(missing_ok=True)
    subprocess.run(["hdiutil", "create", "-volname", "Panoptes", "-srcfolder", str(stage), "-ov", "-format", "UDZO",
                    str(archive)], check=True)
    shutil.rmtree(stage, ignore_errors=True)
    return archive


def main() -> None:
    os.chdir(ROOT)
    sys.path.insert(0, str(PKG))
    DIST.mkdir(exist_ok=True)
    if sys.platform == "win32":
        archive = build_windows()
    elif sys.platform.startswith("linux"):
        archive = build_linux()
    elif sys.platform == "darwin":
        archive = build_macos()
    else:
        raise SystemExit("Ready-to-run bundles are built on Windows, macOS and Linux")
    for f in sorted(DIST.glob("Panoptes-*")):
        if f.is_file():
            print(f"Built {f} ({f.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
