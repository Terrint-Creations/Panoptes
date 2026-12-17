"""The bell that rings when a search finishes.

The sound is a short file that comes with Panoptes, played by what the system already has: the Windows sound API,
afplay on macOS, PulseAudio/PipeWire or ALSA on Linux. It never blocks the window, and with no player at hand the
system's own beep is used."""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

BELL = Path(__file__).resolve().parent.parent / "assets" / "bell.wav"


def _players() -> list[list[str]]:
    if sys.platform == "darwin":
        return [["afplay"]]
    return [["pw-play"], ["paplay"], ["aplay", "-q"]]


def ding() -> bool:
    """Ring once, without waiting for it. False when only the system beep was possible."""
    try:
        if sys.platform == "win32":
            import winsound
            winsound.PlaySound(str(BELL), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return True
        for cmd in _players():
            if shutil.which(cmd[0]):
                subprocess.Popen([*cmd, str(BELL)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                return True
    except (OSError, RuntimeError, ImportError):
        pass
    from PySide6.QtWidgets import QApplication
    QApplication.beep()
    return False
