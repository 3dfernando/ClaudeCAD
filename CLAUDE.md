# ClaudeCAD — read first

Read `ClaudeCAD.md` in this folder before doing anything here. It holds the full design, the setup steps, the
test procedure, the current status and what to check first. Machine- and account-specific notes, if present, are in
`CLAUDE.local.md` (not in the repository).

Rules:
- Any change to files in this folder must also be written into `ClaudeCAD.md` in the same session (features,
  behaviour, gotchas, test results, status).
- After changing the STEP parsing/editing code in `ClaudeCAD.html`, run `tests\run_tests.ps1` and expect ALL PASSED
  (the tests are kept locally, not in the public repository).
- These files are public (GitHub): no secrets, no personal data, no names, emails, account names, personal paths or
  institution details. Those go in `CLAUDE.local.md`, which is git-ignored.
- `server.py` must never print to stdout (it is the MCP channel); log to stderr.
- **Never restart (or kill) a running server.py yourself**: the user may be using it. Edit the files, then tell
  them a restart is needed (close the ClaudeCAD console window, double-click `Start_ClaudeCAD.bat`) and why.

## Where things stand (2026-12-15)
Recent additions (details in `ClaudeCAD.md`, "Using it" items 7–16 and Tests):
- Files named `ClaudeCAD.html` (page, title "ClaudeCAD", orange pixel-robot favicon), `ClaudeCAD.md`, `Start_ClaudeCAD.bat`.
- Viewer toolbar all icons (cube views with the viewed face in blue, fit, edges, wireframe, grid, clear).
- Selected part drawn bright green (`paintSelected`; real colour in `userData.baseColor`, read via `baseColorOf`).
- Right-click (3D + tree): transparent/opaque toggle, Isolate / "Show all again".
- Chat header: icons for Open (continues a saved .zip, resumes the Claude session if it is still on this PC),
  Save (floppy), New chat (bubble + star), "A" font menu; header wraps to a second row; panel resizable by its left edge.
- Claude's replies rendered as Markdown + KaTeX math (marked / DOMPurify / KaTeX from jsDelivr); CHAT_RULES invite
  Markdown and $…$ math.
- 2026-12-16: attached .zip files are unpacked by the server (`unzip_upload`); a closed/reloaded tab gets the running
  chat back (`saveView` / `restoreView`, server `chat.view` / `chat.turn`); Open and a reload load the open projects
  at their latest version by themselves (`autoLoadModels`, `model_urls` → `latest_url`).
- 2026-12-17: "Unhide all" on right-click in empty view space (and part/tree menus); re-checking an assembly in the
  tree shows its contents (`showInside`, `anyHidden`, `unhideAll`).
- `SERVER_VERSION` = 5 in server.py and the page.

Not verified by hand in a browser yet: icon looks, green selection, transparency, isolate, Open/restore drawing,
panel resize, font menu. Automated checks that passed: run_tests.ps1 (30/30), py_compile, a save_chat→open_chat
round trip in Python, `mdHtml` in headless Edge.
