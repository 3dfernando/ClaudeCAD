@echo off
rem Double-click to start ClaudeCAD (STEP viewer + Claude chat). Close this window (or press Ctrl+C) to stop it.
title ClaudeCAD - close this window to stop
cd /d "%~dp0"

set "PY="
if exist "%ProgramData%\miniconda3\python.exe" set "PY=%ProgramData%\miniconda3\python.exe"
if not defined PY if exist "%USERPROFILE%\miniconda3\python.exe" set "PY=%USERPROFILE%\miniconda3\python.exe"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python was not found. Install Python 3.10 or newer, then run:
  echo   pip install -r requirements.txt
  pause
  exit /b 1
)

echo Starting ClaudeCAD... your browser will open at http://127.0.0.1:8765/
echo Keep this window open while you use it. Close it to stop.
"%PY%" server.py --serve
if errorlevel 1 (
  echo.
  echo The server stopped with an error, see above.
  pause
)
