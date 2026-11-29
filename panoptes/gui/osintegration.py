"""Operating-system integration for the desktop app: icons, taskbar/Dock identity, platform fonts.

Windows shows a taskbar button for the *process*, and Panoptes runs inside pythonw.exe, so without help the
taskbar shows Python's icon. Two things fix that: an explicit AppUserModelID for the process (so Windows
doesn't group the window with other Python apps) and the AppUserModel relaunch properties on the window
itself (icon, display name, relaunch command) - the same mechanism browsers use to give each profile its own
taskbar icon. Both point at the real panoptes.ico shipped inside the package.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ASSETS = Path(__file__).resolve().parent.parent / "assets"
ICO = ASSETS / "panoptes.ico"
PNG = ASSETS / "panoptes.png"
APP_ID = "Terrint.Panoptes.Desktop"


def set_process_app_id() -> None:
    """Call before any window exists."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def app_icon():
    """The Panoptes eye as a multi-resolution QIcon (falls back to drawing it)."""
    from PySide6.QtGui import QIcon
    icon = QIcon()
    for f in (ICO, PNG):
        if f.exists():
            icon.addFile(str(f))
    if icon.isNull():
        from panoptes.gui.app import eye_icon
        return eye_icon(256)
    return icon


def relaunch_command() -> str:
    """How Windows should start Panoptes again from a pinned taskbar button."""
    exe = Path(sys.executable)
    for cand in (exe.parent.parent / "Panoptes.exe", Path.cwd() / "Panoptes.exe"):
        if cand.exists():
            return f'"{cand}"'
    pyw = exe.with_name("pythonw.exe")
    return f'"{pyw if pyw.exists() else exe}" -m panoptes.gui'


def set_window_identity(hwnd: int) -> bool:
    """Give one top-level window the Panoptes taskbar identity (Windows 7+). Returns True on success."""
    if sys.platform != "win32" or not hwnd:
        return False
    import ctypes
    import uuid
    from ctypes import POINTER, Structure, byref, c_void_p, c_wchar_p, wintypes

    class GUID(Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8)]

        @classmethod
        def of(cls, s: str) -> "GUID":
            u = uuid.UUID(s)
            g = cls(u.time_low, u.time_mid, u.time_hi_version)
            g.Data4[:] = list(u.bytes[8:])
            return g

    class PROPERTYKEY(Structure):
        _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]

    class PROPVARIANT(Structure):            # only the VT_LPWSTR case is needed
        _fields_ = [("vt", wintypes.USHORT), ("r1", wintypes.USHORT), ("r2", wintypes.USHORT), ("r3", wintypes.USHORT),
                    ("pwszVal", c_wchar_p), ("pad", c_void_p)]

    fmt = "{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"   # PKEY_AppUserModel_*
    props = [(5, APP_ID),                                       # ID
             (2, relaunch_command()),                           # RelaunchCommand
             (4, "Panoptes"),                                   # RelaunchDisplayNameResource
             (3, f"{ICO},0")]                                   # RelaunchIconResource
    store = c_void_p()
    iid = GUID.of("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")    # IID_IPropertyStore
    shell32 = ctypes.windll.shell32
    shell32.SHGetPropertyStoreForWindow.argtypes = [wintypes.HWND, POINTER(GUID), POINTER(c_void_p)]
    if shell32.SHGetPropertyStoreForWindow(hwnd, byref(iid), byref(store)) != 0 or not store:
        return False
    vtbl = ctypes.cast(store, POINTER(POINTER(c_void_p)))[0]
    set_value = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, POINTER(PROPERTYKEY), POINTER(PROPVARIANT))(vtbl[6])
    commit = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p)(vtbl[7])
    release = ctypes.WINFUNCTYPE(wintypes.ULONG, c_void_p)(vtbl[2])
    ok = True
    try:
        for pid, value in props:
            if pid == 3 and not ICO.exists():
                continue
            pv = PROPVARIANT(31, 0, 0, 0, value, None)          # VT_LPWSTR
            try:
                set_value(store, byref(PROPERTYKEY(GUID.of(fmt), pid)), byref(pv))
            except OSError:
                ok = False
        try:
            commit(store)
        except OSError:
            pass
    finally:
        release(store)
    return ok


def integrate(app) -> None:
    """Application-wide setup after QApplication exists."""
    app.setApplicationName("Panoptes")
    app.setApplicationDisplayName("Panoptes")
    app.setOrganizationName("Terrint Creations")
    app.setWindowIcon(app_icon())
    if sys.platform.startswith("linux"):
        app.setDesktopFileName("panoptes")      # Wayland/GNOME match the window to panoptes.desktop and its icon
    if sys.platform == "darwin":
        os.environ.setdefault("QT_MAC_WANTS_LAYER", "1")


def integrate_window(win) -> None:
    """Per-window setup: call before the window is first shown."""
    win.setWindowIcon(app_icon())
    if sys.platform == "win32":
        try:
            set_window_identity(int(win.winId()))
        except Exception:
            pass


def mono_font(size: int = 10):
    from PySide6.QtGui import QFont, QFontDatabase
    f = QFontDatabase.systemFont(QFontDatabase.FixedFont)
    f.setPointSize(size)
    return f if f.family() else QFont("Monospace", size)


UI_FONT_STACK = "-apple-system, 'Segoe UI', 'SF Pro Text', 'Helvetica Neue', Ubuntu, 'Noto Sans', Arial, sans-serif"
