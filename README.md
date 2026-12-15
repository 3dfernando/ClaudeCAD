# ClaudeCAD

A STEP (CAD) viewer in the browser with a Claude chat beside it. Claude can look at the open model, build new parts
with [CadQuery](https://cadquery.readthedocs.io/), and propose changes to an assembly (move, rotate, duplicate,
rename, recolour, delete), which show in red and are applied only when you approve them. Every change is saved as a
new version, and your original files are never modified.

It runs on your own PC: a small Python server (`server.py`) serves the page and runs
[Claude Code](https://docs.anthropic.com/en/docs/claude-code) in the background on your own Claude login.

## What you need
- Windows (the launcher is a .bat; on Mac/Linux run `python server.py --serve`)
- Python 3.10 or newer (tick "Add to PATH" when installing from python.org; miniconda also works)
- Claude Code installed and signed in once (run `claude` in a terminal)
- Optional, for building geometry: CadQuery (`pip install cadquery`, a large download)
- An internet connection (the 3D, STEP-reader and formatting libraries load from a CDN)

## Start
```
pip install -r requirements.txt
```
Then double-click `Start_ClaudeCAD.bat`. The browser opens http://127.0.0.1:8765/. Keep the console window open
while you use it; close it to stop.

Drop a STEP file on the page, or just ask in the chat, e.g. "build a 40 × 30 × 10 mm block with a 6 mm hole".
Projects, versions and saved chats go to `Documents/step_work`.

## Features
- Assembly tree, section cuts, measuring, STL / exact STEP export, isolate, transparency
- Chat with snapshots you can mark up (sketch, arrows, dimensions, text) and exact picked points on the model
- File attachments (text, CSV, images, PDF, Word / PowerPoint / Excel)
- Replies with Markdown and LaTeX math
- Save a conversation as a .zip (with Claude's CadQuery scripts) and open it later to continue

Opened without the server (e.g. as a plain file), `ClaudeCAD.html` still works as a viewer; only the chat needs
`server.py`.

## Files
- `ClaudeCAD.html`: the page (viewer + chat)
- `server.py`: the local server (also usable as an MCP server from a Claude Code terminal:
  `claude mcp add --scope user step-viewer -- python <path>/server.py`)
- `Start_ClaudeCAD.bat`: launcher
- `ClaudeCAD.md`: design notes, internals and test log
