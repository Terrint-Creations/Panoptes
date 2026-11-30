@echo off
rem Builds Panoptes.exe - a small native launcher for the desktop app - and puts shortcuts on the
rem Desktop and Start Menu. It uses your installed Python, so it always runs the latest code.
rem
rem There is deliberately no self-extracting (PyInstaller-style) build: antivirus engines flag those as
rem trojans. The ready-to-run download is built by packaging\build_bundle.py instead.
cd /d "%~dp0"
python -m pip install -e ".[all]" || goto :error
python -m panoptes update || echo Site database download failed - run "panoptes update" later.
python packaging\build_launcher.py || goto :error
exit /b 0
:error
echo Build failed.
exit /b 1
