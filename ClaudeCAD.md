# ClaudeCAD — STEP viewer + Claude chat and bridge (notes for the next Claude)

> **Keep this file current.** Whenever you change anything in this folder (`ClaudeCAD.html`, `server.py`, …),
> update this document in the same session: new tools and features, changed behaviour, new gotchas, test results.

Derived from a plain STEP viewer (tree, slice, measure, STL / exact-STEP export, all in the page). This adds a **local
server** (`server.py`) so Claude can look at, edit and build geometry for the open model while the user watches, either
from a **chat panel in the page** or from a Claude Code terminal.

> The server runs on the user's own PC, not on a web server. These files are public (GitHub): keep secrets and
> personal data out of them (account / machine notes go in the git-ignored `CLAUDE.local.md`).

## Status (2026-12-14), read this first
- **Decision: local only.** An online version (a claude.ai artifact using the `sample` capability, so each visitor
  chats on their own Claude login) was built, published and then **deleted at the user's request** ("doesn't work for
  us"): it could not create or reshape geometry (no geometry kernel in the browser; a replicad/OpenCascade wasm of
  ~22 MB would fit claude.ai's 32 MiB-per-file limit, full opencascade.js at 63 MB would not). Its code was merged
  into `ClaudeCAD.html` (chat panel, annotation, proposals) and `step_viewer_claude.html` was removed.
- **Working and tested on the user's PC** (Windows 10, miniconda Python 3.13, Claude Code 2.1.337, CadQuery 2.8.0):
  `python server.py --serve` opens the page with a chat panel; messages go to Claude Code run in the background on the
  user's own login; Claude builds geometry with CadQuery and proposes assembly edits that the user approves. See Tests.
- **2026-12-15**: page renamed **ClaudeCAD** (`<title>`, sidebar heading, favicon = orange pixel robot as an inline SVG
  data URI); view/tool buttons are icons; the selection is bright green; chat Save is a floppy icon and a new **Open**
  button continues a saved chat. New chat is an icon too (speech bubble with a four-point star at its top right). `SERVER_VERSION` is now **4** (server.py and page): the server the user was running
  was not restarted (at their request), so Open only works after they restart it; until then the page says so.
- **Files renamed 2026-12-15**: `step_viewer_v2.html` → `ClaudeCAD.html`, `step_viewer_v2.md` → `ClaudeCAD.md`,
  `Start_STEP_Viewer.bat` → `Start_ClaudeCAD.bat` (console title "ClaudeCAD"). server.py serves `ClaudeCAD.html` at
  `/` and `/ClaudeCAD.html` (old `/step_viewer_v2.html` URL still answered); `run_tests.ps1` defaults to it; CLAUDE.md
  points here. A server.py started before the rename still looks for `step_viewer_v2.html`, so reloading the page
  fails until it is restarted.
- **Git (2026-12-15)**: this folder is a public git repo (branch `main`). `.gitignore`: `__pycache__`, `tests/` and
  `CLAUDE.local.md` (kept local only), `*.step/*.stp`; `README.md` is the public intro. Commits use a no-reply
  address; account and tool-path details are in `CLAUDE.local.md`.
- To share: `ClaudeCAD.html`, `server.py`, `Start_ClaudeCAD.bat`, `requirements.txt` (the recipient needs Python ≥ 3.10,
  the requirements, optionally cadquery, and Claude Code signed in on their own account).
- `mcp` 2.x renamed `FastMCP` to `MCPServer`; requirements pin `mcp>=1.2,<2` (1.30.0 installed).
- Also registered for terminal use: `claude mcp add --scope user step-viewer -- C:\ProgramData\miniconda3\python.exe <folder>\server.py`.

## Using it
1. Once: Python ≥ 3.10, `pip install -r requirements.txt` and `pip install cadquery`; Claude Code installed and signed in
   (`claude` on PATH, or set `STEP_BRIDGE_CLAUDE`).
2. Double-click **`Start_ClaudeCAD.bat`** (or run `python server.py --serve`) → the browser opens
   `http://127.0.0.1:8765/`. Closing the console window (or Ctrl+C) stops it. The .bat prefers
   `%ProgramData%\miniconda3\python.exe`, then `%USERPROFILE%\miniconda3`, then `python` on PATH, and pauses on errors.
   Keep spaces out of its name: "Start STEP Viewer.bat" gave "Windows cannot find 'STEP'" (2026-12-14).
3. Drop a STEP file, or just ask in the chat ("build a 40 × 30 × 10 mm block with a 6 mm hole").
4. Precise references: the **pick** button (crosshair), then click faces, edges, round edges (gives the hole centre,
   diameter and axis) or corners; each becomes P1, P2… with exact coordinates and normals. The **camera** button marks
   up a snapshot (sketch, arrow, **dimension**, rectangle, circle, text). Dimension: drag between two points (Shift =
   horizontal/vertical), then type the value ("25 mm") in the box that opens at its middle; drawn as a line with
   arrowheads and end ticks, value beside it.
6. **Attachments**: the paperclip button, dropping files on the chat panel (files dropped anywhere else still open in
   the viewer), or pasting (Ctrl+V a screenshot) attaches any file; chips above the input, ✕ removes. On Send each is
   POSTed to `/upload?token=…&name=…` (≤ 200 MB, raw body, Origin + token checked) and stored in
   `WORK/_chat/uploads/<first 8 chars of the session id>/` (same name gets " (2)"); the context gets
   "## Attached files" with full paths and Claude opens them with Read (text, code, CSV, images, PDF). Word / PowerPoint /
   Excel: server.py extracts the text to `<file>.txt` beside it (`office_text`: docx/pptx by regex on the XML, xlsx by
   `xlsx_lines`, stdlib only, stored values of formulas). STEP files: Claude can `load_step` them or import them in
   CadQuery. A failed upload puts the files back as attachments. Saved chats include them under `attachments/`.
   **Zip files** (2026-12-16): the chat's Claude has no shell (Bash/PowerShell are not allowed), so it can't unpack a
   zip; server.py does it on upload (`unzip_upload`) into a folder beside the zip named after it (" (2)" if taken) and
   returns `unzipped`, `files` (relative paths), `skipped`; the page's `zipNote` adds the folder and up to 300 file
   paths to the attachment line. Entries with absolute paths, drive letters or `..` are skipped (zip-slip); archives
   over 10000 files or 4 GB uncompressed, bad or encrypted zips are not unpacked (`unzip_error`, told to Claude).
   Nested zips are not unpacked.
7. **Save** (chat header, floppy-disk icon) downloads `chat_<date>_<time>.zip` (a copy stays in `WORK/_chat/saved/`):
   `chat.md` (the conversation as shown: messages, tools used, proposals and their status, picked points), `chat.json`
   (the same messages as data plus the open models `{name, project, version}`; built by `chatMarkdown()` next to the
   Markdown; the intro message, class `intro`, is left out), `images/` (annotated snapshots that were sent),
   `<project>.py` (latest CadQuery source of each part built in this conversation) and `scripts/<project>_vNNN.py`
   (every version), `session.json` (Claude Code session id, model, scripts as `[project, version, inputs]`).
   The .py files run on their own (`python file.py` writes `<project>_vNNN.step`); `INPUTS` keeps only the projects
   the script mentions, as absolute paths on this PC.
8. **Open** (folder icon left of Save) picks a saved .zip; the page sends it base64 as request `open_chat`
   (server `open_chat`): the current chat is reset, then
   - if the zip's Claude session is still on this PC (`claude_session_exists`: `<CLAUDE_CONFIG_DIR or ~/.claude>/projects/
     <WORK with non-alphanumerics → '-'>/<id>.jsonl`, e.g. `C--Users-<user>-Documents-step-work`) the session id is
     reused with `--resume`, so Claude remembers everything; otherwise a new session gets `chat.primer` = chat.md
     (last 60 000 chars) prepended to the next message as "## Earlier conversation…";
   - `chat.scripts` is restored (projects whose script file still exists; old zips without inputs get the current
     latest versions), attachments are extracted into the new session's upload folder (existing names kept);
   - the page (`restoreChat`) marks pending proposals "withdrawn", clears picks / snapshot / the log (except the intro),
     redraws the messages (from chat.json, or `parseChatMd` for zips saved before chat.json existed) with snapshots
     and read-only proposal cards, sets the model selector, and offers **Load them** for the saved models whose
     project version exists here (`HANDLERS.load` with `/files/<project>/vNNN.step`).
   An old server answers "unknown request open_chat": the page then asks for a restart.
5. Assembly edits appear as red numbered previews with cards: Approve / Reject / Approve all. CadQuery builds load directly.
   "Undo last change" and "Download STEP" are under the chat. All versions are in `~/Documents/step_work/<project>/`.
9. **Viewer toolbar** (`#tools`): all icons with tooltips. View buttons show an isometric cube drawn as in the Iso view
   (+X face right, −Y face left, +Z top) with the face the camera looks at filled blue (front = +X face, side = −Y face,
   top, bottom = the hidden bottom face with dashed edges); Iso = shaded cube; then Fit (corner brackets), Edges
   (bold outline), Wireframe (triangulated cube), Grid, Clear (bin). The ids and `data-view` values are unchanged.
10. **Selection** (tree click / "Select part") paints the part bright green (`paintSelected`: `SEL_COLOR` 0x2ef03a,
   emissive 0x0c4a10). The real colour is parked in `mesh.userData.baseColor`; code that needs the part's colour
   (`nodeColor` for swatches and part info, section caps) reads `baseColorOf(o)`, not `material.color`. The chat
   context tells Claude which part is selected and that green is not its real colour.
11. **Transparent / opaque** (right-click): the tree menu (part, assembly, body or file row) toggles "Make … transparent"
   / "Make … opaque" (`isSeeThrough`, `setSeeThrough`: opacity `SEE_THROUGH` = 0.2, depthWrite off, renderOrder 1, the
   same look as "..._transparent" parts). The 3D menu has "Make part transparent", plus "Make the whole model opaque"
   when anything in that file is see-through: transparent meshes are skipped by picking (also measuring, section
   caps, the id buffer), so a see-through part can't be right-clicked in 3D; use the tree for a single part.
   `carryState` keeps each body's transparency across reloads after edits.
12. **Claude's replies are rendered** as Markdown + LaTeX math (`mdHtml`, `renderReply`): marked 12 (gfm, breaks),
   DOMPurify 3 and KaTeX 0.16 from jsDelivr (`defer` scripts + KaTeX CSS in the head). Math (`$$…$$`, `\[…\]`,
   `\(…\)`, `$…$`) is replaced by `%%MATHn%%` placeholders before Markdown (outside code spans/blocks), the HTML is
   sanitised, then KaTeX fills the placeholders. Inline `$…$` needs no space just inside the dollars and no digit right
   after the closing one, so "$5 or $10" stays text. Streaming re-renders at most once per animation frame (`c.raf`);
   `finishTurn` renders the final text. The source is kept in `bubble.raw` (Save writes it, Open re-renders it).
   Without the libraries (offline) replies are plain text. Rendered text sits in `.md` (white-space normal; styles
   for lists, code, pre, tables, blockquote, katex-display with horizontal scroll). Links open in a new tab.
   `CHAT_RULES` now invites Markdown and $…$ / $$…$$ math (takes effect after a server restart).
13. **Resizable chat**: drag `#chatResize` (6 px strip on the panel's left edge); the width is the CSS variable
   `--chatW` on `#app` (grid column), clamped to ≥ 280 px and leaving ≥ 320 px for the 3D view, remembered in
   localStorage `stepviewer.chatW`; double-click resets to 360 px. (On screens < 900 px the panel is an overlay, unchanged.)
14. **Chat font** ("A" button in the chat header, serif bold A): a small menu (`#fontMenu`) with System / Calibri /
   Verdana / Georgia / Consolas and sizes 12–18 px; sets `--chatFont` / `--chatSize` on `#chat` (the input box takes
   the family; its size stays 16 px), remembered in localStorage `stepviewer.chatFont`.
16. **Isolate** (right-click, 3D "Isolate part" and tree "Isolate part/assembly/body/file"): `isolate(obj)` shows the
   item, all of its contents and the branch above it, and hides every sibling along that branch and the other files;
   the tree opens down to it. The visibility before the first isolate is kept in `state.isolated` (Map object →
   visible); both menus then offer "Show all again" (`showAllAgain`), which restores it (items not in the map, e.g. new
   after a reload by an edit, are shown). Isolating again while isolated keeps the original snapshot. Clear forgets it.
   It does not change the camera (use Fit). Tests: `run_tests.ps1` ALL PASSED; not tried in the browser yet.
15. The chat header wraps (`flex-wrap`) so its icons move to a second row when the panel is narrow; the viewer toolbar
   already wraps.
17. **Chat comes back after closing/reloading the tab** (2026-12-16, `SERVER_VERSION` 5): server.py's Claude session
   was never tied to the tab (no reset on connect), only the panel was lost. Now the page keeps a copy of its panel on
   the server: `saveView()` (debounced 1 s, called from `addMsg`, `finishTurn`, `propState`) sends request
   `chat_view_save` with `chatMarkdown()`'s messages/snapshots/models (the bubble of the reply still being written,
   `chat.cur.bubble`, is left out; this also applies to Save). The server keeps it in `chat.view` and the running
   reply in `chat.turn` (text, tools, last tool as `status`, done/error/stopped; filled in `_event`, cleared when the
   page saves a view while not busy). On the first WebSocket connect of a page load, `restoreView()` (only if the panel
   is empty) asks `chat_view` and redraws through `restoreChat(r, null)`: a "Reconnected…" note, pending proposals
   shown as withdrawn ("Not decided before the page was closed"; their previews lived in the old tab), a "Load them"
   button for open project versions not already loaded, and a list of non-project files to reopen by hand. A reply
   still running gets a live bubble (`chat.cur`) and keeps streaming; one that finished while no tab was open is drawn
   finished. New chat / Open clear `chat.view` (via `reset`). A server restart loses it (memory only): use Save.
18. **Open (and a reload) load the models by themselves, at their latest version** (2026-12-16): `model_urls` adds
   `latest` / `latest_url` (the project's newest version now) to each model; `restoreChat` calls `autoLoadModels`,
   which loads each project not already open at that version (first one fits the view) and replaces its "Loading…"
   note with what was loaded ("the latest; v5 was open when it was saved"). This replaced the "Load them" button. A
   saved chat with no project open (saved from an empty panel, e.g. after the tab was closed) gets the project this
   conversation built last (`chat.scripts[-1]`, marked `from_scripts`, "the last project this conversation built"),
   which may be a test project. Files that were not projects are still listed for opening by hand.
19. **Unhiding** (2026-12-17, page only, no restart needed): right-click on empty space in the 3D view now opens a
   menu with "Unhide all" (and "Show all again" while isolated); no menu appears when nothing is hidden (`anyHidden`:
   a file group or tree item with `visible` false). "Unhide all" (`unhideAll`) shows every file and item and ends an
   isolate (`state.isolated = null`); it is also in the part and tree menus when something is hidden. Checking a
   file or assembly box in the tree again shows everything inside it (`showInside`), so parts hidden one by one inside
   it come back; unchecking still only hides that one item. Not tried in the browser yet; `run_tests.ps1` ALL PASSED.
Settings: `STEP_BRIDGE_PORT` (default 8765, then the next 9), `STEP_BRIDGE_WORK` (default `~/Documents/step_work`),
`STEP_BRIDGE_CLAUDE`, `STEP_BRIDGE_VIEWER` (serve another page file, for tests), `--serve --no-browser`.
**Restart after changing server.py**: reloading the page loads the new page but keeps the old server running (an
upload gave HTTP 404 that way). `SERVER_VERSION` (server.py, returned by `/token`) and the same constant in the page
must be bumped together when the page needs something new from the server; the page then warns in the chat.
**Never print to stdout in server.py** (stdout is the MCP channel in terminal mode); log to stderr.

## How it works
```
page ─WebSocket /ws?token─ server.py ─MCP stdio────────────── Claude Code in a terminal (tools apply edits directly)
                              │      ─MCP HTTP 127.0.0.1:<random>/mcp, Bearer token ── "claude -p" run for the chat
                              │        (tool set "viewer": edit tools only PROPOSE)
                              │ GET / (page), /token (same-origin only), /files/<project>/<vNNN.step>, POST /upload
```
- **Messages on the WebSocket**:
  - server → page command `{id, cmd, args}`, answered `{id, ok, result|error}`. Commands (`HANDLERS`):
    `ping files load tree info screenshot clearance visibility slice edit propose export`.
  - page → server: `{type:"chat", text, context, image(base64 PNG)|null, model}`, `{type:"chat_stop"}`,
    `{type:"chat_reset"}`, `{type:"req", rid, op:"apply"|"undo"|"save_chat"|"open_chat"|"chat_view_save"|"chat_view", args}`.
    `chat_view_save` args `{messages, images:[{name, b64}], models, model}` → `{}`; `chat_view` → `{sid, messages,
    images:{name: b64}, models:[{…, url}], model, busy, turn:{text, tools, done, status, error, stopped}|null}` (item 17).
    `open_chat` args
    `{name, data(base64 zip)}` → `{messages|null, markdown, images:{name: b64}, resumed, model, models:[{…, url}],
    attachments}`. `save_chat` args `{markdown, images:[{name, b64}], messages, models}` (built by the page's `chatMarkdown()` from `#chatLog`; each bot bubble keeps
    `bubble.tools`); the server (`save_chat`, `standalone_script`) adds the scripts from `chat.scripts` (appended by
    `run_cadquery`, cleared by New chat) and answers `{path, name, data(base64 zip)}`.
  - server → page: `{type:"chat", kind:"text"(delta)|"tool"(name, small input)|"status"|"done"(stopped?)|"error"}`,
    `{type:"res", rid, ok, result|error}`. Page-initiated work runs in its own task (`spawn`), because it calls back into
    the page (edit, load) through the same socket.
  - Token and Origin are checked; the newest tab wins (old tab gets close code 4000 and stops reconnecting).
- **Chat** (`ChatSession` in server.py): one persistent `claude -p --input-format stream-json --output-format stream-json
  --verbose --include-partial-messages --mcp-config WORK/_chat/mcp.json --strict-mcp-config --allowedTools mcp__viewer,Read
  --disallowedTools Bash,Edit,Write,NotebookEdit,WebFetch,WebSearch,Task --append-system-prompt-file WORK/_chat/rules.md`
  with cwd = WORK, `--session-id <uuid>` the first time and `--resume <uuid>` after a stop or a model change
  (`--model opus|sonnet|haiku` from the panel; empty = the user's default). Each user message is one stream-json line
  with an image block (the snapshot) and a text block (context + "## My message"). Text deltas (`stream_event`
  content_block_delta) are forwarded; `assistant` tool_use blocks become tool status lines; `result` ends the turn.
  Stop kills the process (the conversation resumes with the next message); New chat starts a new session id.
  `CHAT_RULES` (server.py) tells Claude how to work: CadQuery for geometry with named dimensions, proposals for
  assembly edits, short plain-text replies. stdout lines can be huge (screenshots echoed back): the reader limit is 256 MB.
- The chat's Claude Code loads MCP tools lazily: its first tool call in a session is `ToolSearch` (a few seconds);
  `toolLabel` shows it as "Getting the viewer tools ready…" (the user thought the chat was stuck on "Using ToolSearch…").
- **Two FastMCP instances** share the tool functions (`SHARED_TOOLS`): `mcp` ("step-viewer", stdio) has the direct edit
  tools and `open_viewer`; `chat_mcp` ("viewer", HTTP behind `require_token`, served by uvicorn on a random port with its
  own signal handling disabled) has `move_part … delete_part` as **proposals** (`propose` → page command `propose` →
  card + red preview; returns "Proposed #n").
- **Context sent with each chat message** (built in the page, `buildContext`): the tree (`promptTree`: bodies only
  counted, depth cut to fit 20 kB), the status of recent proposals, picked points (`pickContext`: kind, part, point,
  surface normal, round-edge centre/diameter/axis), and when a file is visible a **snapshot** (`takeSnapshot`, ≤1.15 MP,
  proposal and pick tags drawn in) with camera direction, on-screen axis directions and foreshortening, mm per pixel,
  visible parts with pixel boxes, and for drawn marks `annoSummary` (parts inside rectangles / ellipses / closed loops,
  under strokes, under/near text; arrows with an approximate world vector; dimensions with their value, the part and
  3D surface point under each end, the current 3D distance between those points and the screen-plane span).
  `CHAT_RULES` tells Claude a dimension means "make this distance the written value".
  - **Id buffer** (`idPass`): an off-screen render with each part (nearest tree node of each mesh) in a unique flat
    colour (linear colour space, exact 8-bit; background black), ≤640 px wide, read back; answers "which part is at
    this pixel".
- **Pick mode** (`setRefPick`, `pickClick`; the name `setPicking` is taken by the slice tool): uses the measure tool's
  snapping (`snapAt`: corners, edges, round-edge centres via `detectCircle`, surface) plus `hitAt` for the part and
  normal. Blue markers + "P1" tags; chips above the input; cleared after sending.
- **Proposals in the page**: `addProposal` (dry-run: `applyEdit`, or `occurrence` for delete), `propCard`, `blockIn` /
  `addToBlock` (cards under the current Claude message, "Approve all (n)"), `buildGhost` (part meshes reused with a red
  translucent material at the proposed placement, red x-ray edges, a line old → new centre; recolour shows the new
  colour, rename only the outline, delete the part in red). Approve → `pageReq("apply")` → server `apply_edit_raw` →
  page `edit` → new version saved → page `load` (keepView). Order: placements/copies/colours, then deletions with the
  highest sibling index first, renames last. After every reload pending previews are rebuilt by path (`modelChanged`);
  one whose part is gone is marked stale. A file renamed by its first save (dropped file → project) is matched again
  (`resolveEditable` ignores a file name that no longer exists).
- **Undo**: every version records `prev` (the version it was made from). Undo (`undo_version`) copies `prev` as a new
  version whose own `prev` is the older one, so repeated undos walk back. `revert` (tool) makes any version current.
- **Projects and versions**: `WORK/<project>/v001.step …` + `versions.json` (`v, file, note, time, prev`).
  `load_step` copies the user's file in (originals are never modified). A file dropped into the page has no project;
  its first edit stores the original as v001 and passes `replaceName`. `run_cadquery` saves `vNNN.step` and
  `vNNN_script.py` (CadQuery runs in a separate Python process with `INPUTS` = latest version of every project).
- **MCP tools**: `viewer_status, open_viewer (terminal only), load_step, open_project, get_tree, get_part_info,
  screenshot (PNG), measure_clearance, set_visibility, section_cut, move_part, rotate_part, duplicate_part, rename_part,
  recolor_part, delete_part (chat: proposals with a `why`), list_versions, revert, save_copy, export_part, run_cadquery`.
- **Addressing parts**: by name when unique, else by path (`SUB/A[2]`, names joined with "/", `[n]` among same-named
  siblings). `resolvePart` lists the candidate paths when a name is ambiguous.

## Files
- `ClaudeCAD.html`: v1 viewer plus: in-place file replacement (`loadFile(file, {replace, keepView})`, state carried
  by tree path), project/version on file entries, export helpers (`stlData`, `stepData`, `latin1Bytes`),
  `stepSubset(P, roots, {skip, keepOnly})`, the **STEP editing** section, and the **Claude chat / bridge** section
  (chat panel on the right, collapsible, remembered in localStorage; annotation editor; pick mode; proposals; HANDLERS;
  WebSocket client). The chat only works when served by server.py from 127.0.0.1/localhost; opened from any website the
  page is the plain viewer and the chat panel says so.
- `server.py`: see "How it works". `requirements.txt`: `mcp>=1.2,<2`, `aiohttp`; `cadquery` optional (needed for geometry).
- `CLAUDE.md`: points Claude Code at this file. A real multi-level test assembly (not included) was used for the end-to-end tests.
- `tests/run_tests.ps1 [-Page <file>]`: syntax check of the page's module script + the editing tests (uses `node` if
  present, else VS Code's Electron). The editing code is cut out between `// ---------- STEP editing` and the next
  `// ---------- Claude ` header; also keep `// --- STEP text parsing`, `// tessellated STEP`, `const stepEnc`,
  `function facetedStep`. Build files go to `%TEMP%\step_viewer_tests`.
- `tests/edit_tests.mjs`, `tests/asm2_rotated_sub.stp`, `tests/asm1_simple.stp` (hand-written, no real geometry).

## STEP editing (in the page, `applyEdit(f, obj, op, args)` → `{text, note}`)
Edits work on the original text: changed entities are rewritten under their own id, and new entities get ids above
`P.maxId` (`stepEditor`). Solid geometry is never changed (that is what `run_cadquery` is for).
- **Occurrence of a tree node** (`occurrence`):
  - Product by name (`findProduct`); parent product from the parent node, or the root product for top-level nodes.
  - Candidates are the NAUOs parent→child. With several (identical siblings) it tries the NAUO name, then
    `matchByGeometry`, which matches mesh bounding-box centres against each candidate's world placement.
  - `occLocal` follows NAUO → PDS → CDSR → representation relationship → ITEM_DEFINED_TRANSFORMATION.
  - Which IDT item is the parent's placement is decided by which shape representation lists it (parent SR or child SR).
    If neither does, item 2 is taken as the parent's, matching OCCT's reader (rep_1 = child, rep_2 = parent).
  - `L = M(A_parent) · M(A_child)⁻¹`. World `W = Wp · L`, with `Wp` from the parent node, recursively.
- **move / rotate**: world-frame change D (mm converted to file units by `mmPerUnit`: SI prefixes, inch, foot), new
  `L' = Wp⁻¹·D·W`. Writes new CARTESIAN_POINT/DIRECTION/AXIS2_PLACEMENT_3D and a new IDT, repoints the relationship,
  and appends the new placement to the parent SR's item list. Shared entities are never modified in place.
  If the parent product has several instances, every copy changes (inherent to STEP); the note says so.
- **duplicate**: new placement, IDT, relationship (copy of the complex entity), NAUO (named "<name> copy"), PDS, CDSR.
  In the tree the copy probably shows the product's name, so it is addressed as `name[2]`.
- **rename**: the PRODUCT name (and id when it equalled the name); if the node name came from a NAUO, the NAUO name.
- **recolor**: new COLOUR_RGB → … → PRESENTATION_STYLE_ASSIGNMENT. Styled items in the product's subset are repointed;
  solids without one get a new STYLED_ITEM inside a new MDGPR. Applies to all instances; colour values are sRGB.
- **delete**: re-emits the file with `stepSubset(P, roots, {skip: {nauo}})`, so a product only used there disappears.
- Not supported (clear errors): editing a single body, assemblies placed with MAPPED_ITEM (no CDSR), transformations
  other than ITEM_DEFINED_TRANSFORMATION, moving the root product.

## Tests
- First machine (a managed virtual desktop): no Python (MSI error 1625), no Node; VS Code's Electron used as Node.
  30/30 editing checks on `asm2_rotated_sub.stp` (geometric instance matching, world placements, move incl. inside a
  rotated parent, rotate about origin/centre, moving a sub-assembly, duplicate, delete incl. dropping an unused
  product, rename, recolor styled/unstyled, body edits rejected, no dangling refs).
- Second machine, 2026-12-14 (`run_tests.ps1`: syntax check + 30/30 pass; Node 22 present now).
- **End-to-end** (headless Edge `--headless=new --use-angle=swiftshader --enable-logging=stderr`, a scratch copy of the
  page with a test script appended that logs with `console.log("SELFTEST …")`; server run with `STEP_BRIDGE_VIEWER`,
  `STEP_BRIDGE_WORK` = scratch, `--serve --no-browser`, real `claude -p`, model sonnet). `--dump-dom` with virtual time
  is useless here: it fires before the wasm has read the file.
  - "Build a 40 × 30 × 10 mm block with a 6 mm through hole, project test_block": Claude wrote CadQuery, the block
    loaded with bbox (−20…20, −15…15, −5…5).
  - "Load the test assembly and propose moving its cover sub-assembly up 10 mm": proposal #1 with red preview; approved
    → saved as v2 → after the reload by occt-import-js the cover's centre moved exactly (0, 0, +10) and the other
    sub-assemblies did not move. **So `occLocal`'s parent-placement detection agrees with occt-import-js for this
    file's exporter** (parts placed directly with bodies, 4 sub-assemblies).
  - A pick at the view centre (an edge on one sub-assembly, with normal) reached Claude, which quoted it exactly.
  - Undo restored the pre-move state as v3; the proposal card switched to "Undone". server.py wrote 0 bytes to stdout.
  - Earlier (in-page, without the server): recolour, rotate 90° about z, delete, undo on the same file all worked.
- 2026-12-14, dimension + save (headless Edge, `selftest_dim.js` appended to a scratch copy): a "25 mm" dimension
  across the test block's top face rendered correctly in the snapshot; the summary gave both end points on the block
  (current distance 17.74 mm); Save produced a zip with chat.md, the snapshot and session.json. Separately
  `save_chat` with a recorded script: the zipped `test_block.py` ran on its own and wrote `test_block_v001.step`.
  Claude itself was not asked to act on a dimension yet.
- 2026-12-14, attachments (headless Edge, `selftest_att.js`, real Claude, sonnet): a CSV and a .docx attached with
  `addChatFiles`; Claude used Read twice and answered both facts correctly (32 mm hole spacing from the docx's
  extracted text, 87.5 mm from the CSV); Save zipped them under `attachments/` (with `spec.docx.txt`). docx / pptx /
  xlsx extraction also checked on hand-made files. stdout 0 bytes. Drop and paste were not exercised (code path only).
- 2026-12-15 (icons, green selection, Open, ClaudeCAD title): `run_tests.ps1` ALL PASSED (syntax + 30/30);
  `server.py` compiles; a scratch script (WORK = temp folder, server.py imported, no server started) checked
  save_chat → open_chat: chat.json messages and snapshots come back, new session primed with the transcript,
  attachment restored, scripts with inputs restored, model URL for an existing project version and none for a
  dropped file; an old-format zip (chat.md only) opens; a non-zip gives a clear error. Not yet checked in the browser:
  the icons' look, the green selection, and `restoreChat`/`parseChatMd` drawing the panel. Later the same day the
  transparency toggle was added: `run_tests.ps1` ALL PASSED again; not yet tried in the browser.
  Then Markdown/math, resizable panel, font menu: ALL PASSED; `mdHtml` alone checked in headless Edge with the real
  CDN libraries (`--dump-dom --virtual-time-budget`, a scratch page): list, bold, table, inline + display KaTeX,
  "$5 or $10" left as text, `$5` inside code untouched, an `<img onerror>` stripped. Resize and font menu: not tried.
- 2026-12-16 (zip attachments unpacked by the server): a scratch script imported server.py and ran `unzip_upload` on a
  made-up zip: two files in subfolders unpacked, `../evil.txt` and `C:/evil2.txt` skipped and not written, a second
  unpack went to "<name> (2)", a non-zip gave `unzip_error`. Not yet tried through the page (needs a server restart).
  Then reload recovery (item 17): a scratch script drove `ChatSession` with fake stream events: `save_view` /
  `view_state` round trip (snapshot, model, project URL None), the running turn collects "Hello\n\nworld" and tool
  `get_tree`, a mid-turn save keeps it, `result` marks it done, a later save clears it, `reset` clears the view.
  `run_tests.ps1` ALL PASSED (page syntax). `restoreView` in a real browser: not tried yet.
  Then auto-load on Open (item 18): `open_chat_test.py` extended: a version made after saving is the one offered
  (`latest`, `latest_url`), a non-project file has none, an old zip saved with no model open falls back to the last
  scripted project. Passed, with `run_tests.ps1` ALL PASSED. `autoLoadModels` in the browser: not tried yet.
- Not tested by hand yet: drawing marks with the mouse, picking by real clicks, Stop/New chat, terminal mode with the
  new server (the stdio tools are unchanged).

## Ideas / next steps
- Insert a CadQuery result (or another STEP) into the open assembly as an occurrence (`insert_step(file, at)`:
  renumber ids, share contexts), instead of a separate project.
- Proposals for CadQuery changes too (show the new solid in red before replacing the old one).
- Pass a picked face's plane to CadQuery scripts directly (workplane from P1).
- Address duplicates by occurrence (NAUO id) rather than by sibling index; a version-to-version diff tool.
