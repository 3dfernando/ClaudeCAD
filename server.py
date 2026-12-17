#!/usr/bin/env python3
"""step_bridge: a local server that connects Claude with ClaudeCAD.html (the page).

Two ways to use it:
  1. Chat in the page (no terminal needed):   python server.py --serve
     The page opens at http://127.0.0.1:8765/. Messages typed in its chat panel go to Claude Code ("claude" on PATH,
     signed in with the user's account), which this server runs in the background with the viewer's tools.
  2. From a Claude Code terminal:   claude mcp add --scope user step-viewer -- python "<path>/server.py"
     Claude Code starts this server as an MCP server (stdio). The page's chat panel works in this mode too.

    page <-(WebSocket)-> this server <-(MCP stdio)-> Claude Code in a terminal
                                     <-(MCP over HTTP, token)-> Claude Code run by the chat panel ("claude -p")

Every edit is saved as a new version in the working folder (default ~/Documents/step_work/<project>/v001.step, ...)
and the viewer reloads it. Original files you load are never modified. In the chat, assembly edits (move, rotate,
duplicate, rename, recolor, delete) are proposals the user approves in the page; CadQuery builds are applied directly.

Environment: STEP_BRIDGE_PORT (default 8765), STEP_BRIDGE_WORK (working folder), STEP_BRIDGE_CLAUDE (path of claude),
STEP_BRIDGE_VIEWER (another page file, for tests).  --serve --no-browser: do not open the browser.
Nothing may be printed to stdout: stdout is the MCP channel in mode 2.  Logs go to stderr.
"""
import asyncio
import base64
import contextlib
import json
import logging
import os
import re
import secrets
import shutil
import socket
import sys
import uuid
import webbrowser
from datetime import datetime
from pathlib import Path

import uvicorn
from aiohttp import WSMsgType, web
from mcp.server.fastmcp import FastMCP, Image

HERE = Path(__file__).resolve().parent
VIEWER = Path(os.environ.get("STEP_BRIDGE_VIEWER") or (HERE / "ClaudeCAD.html"))   # env: a test copy of the page
WORK = Path(os.environ.get("STEP_BRIDGE_WORK") or (Path.home() / "Documents" / "step_work")).expanduser()
BASE_PORT = int(os.environ.get("STEP_BRIDGE_PORT", "8765"))
TOKEN = secrets.token_urlsafe(24)
# Bump together with SERVER_VERSION in ClaudeCAD.html whenever the page needs something new from the server:
# the page warns when it is served by an older server.py that is still running (a reload doesn't restart it).
SERVER_VERSION = 5

logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="[step_bridge] %(message)s")
log = logging.getLogger("step_bridge")


# ---------------------------------------------------------------- bridge to the browser page
class Bridge:
    def __init__(self):
        self.ws = None
        self.pending: dict[int, asyncio.Future] = {}
        self.next_id = 0
        self.port = None
        self.mcp_port = None
        self.opened_browser = False
        self.connected = asyncio.Event()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/"

    def fail_pending(self, why):
        for fut in list(self.pending.values()):
            if not fut.done():
                fut.set_result({"ok": False, "error": why})

    async def ensure(self, wait=30):
        if self.ws is not None and not self.ws.closed:
            return
        if self.port is None:
            raise RuntimeError("The bridge's web server is not running (all ports busy?). See the server log.")
        if not self.opened_browser:
            self.opened_browser = True
            webbrowser.open(self.url)
        try:
            await asyncio.wait_for(self.connected.wait(), wait)
        except asyncio.TimeoutError:
            raise RuntimeError(f"The viewer is not connected. Open {self.url} in Chrome or Edge, then try again.")

    async def call(self, cmd, timeout=300, **args):
        await self.ensure()
        self.next_id += 1
        mid = self.next_id
        fut = asyncio.get_running_loop().create_future()
        self.pending[mid] = fut
        try:
            await self.ws.send_str(json.dumps({"id": mid, "cmd": cmd, "args": {k: v for k, v in args.items() if v is not None}}))
            msg = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise RuntimeError(f"The viewer did not answer '{cmd}' within {timeout} s.")
        finally:
            self.pending.pop(mid, None)
        if not msg.get("ok"):
            raise RuntimeError(msg.get("error") or "viewer error")
        return msg.get("result")

    async def push(self, obj):   # server -> page messages that are not command calls (chat stream, request results)
        if self.ws is not None and not self.ws.closed:
            try:
                await self.ws.send_str(json.dumps(obj))
            except Exception as e:  # noqa: BLE001 (the page went away)
                log.info(f"push failed: {e}")


bridge = Bridge()


def allowed_origins():
    return {f"http://127.0.0.1:{bridge.port}", f"http://localhost:{bridge.port}"}


async def h_index(req):
    return web.FileResponse(VIEWER, headers={"Cache-Control": "no-store"})


async def h_token(req):
    # only the page this server serves may read the token (other sites are blocked by CORS anyway)
    if req.headers.get("Sec-Fetch-Site", "same-origin") not in ("same-origin", "none"):
        raise web.HTTPForbidden()
    return web.json_response({"token": TOKEN, "version": SERVER_VERSION}, headers={"Cache-Control": "no-store"})


UPLOAD_MAX = 200 * 1024 ** 2


async def h_upload(req):
    """A file the user attaches in the chat: stored under WORK/_chat/uploads/<session>/ where Claude can Read it."""
    if req.query.get("token") != TOKEN or req.headers.get("Origin") not in allowed_origins():
        raise web.HTTPForbidden()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(req.query.get("name") or "file").name).strip(" .") or "file"
    d = WORK / "_chat" / "uploads" / chat.sid[:8]
    d.mkdir(parents=True, exist_ok=True)
    out, stem, n = d / name, Path(name).stem, 1
    while out.exists():
        n += 1
        out = d / f"{stem} ({n}){Path(name).suffix}"
    size = 0
    with open(out, "wb") as f:
        async for chunk in req.content.iter_chunked(1 << 20):
            size += len(chunk)
            if size > UPLOAD_MAX:
                f.close()
                out.unlink(missing_ok=True)
                raise web.HTTPRequestEntityTooLarge(max_size=UPLOAD_MAX, actual_size=size)
            f.write(chunk)
    text = office_text(out)
    log.info(f"attachment saved: {out} ({size} bytes)")
    res = {"path": str(out), "name": out.name, "size": size, "text": str(text) if text else None}
    if out.suffix.lower() == ".zip":
        res.update(unzip_upload(out))
    return web.json_response(res)


UNZIP_MAX_BYTES = 4 * 1024 ** 3   # total uncompressed size of an attached zip
UNZIP_MAX_FILES = 10000


def unzip_upload(p):
    """An attached .zip is unpacked next to it (the chat's Claude has no shell to do it): a folder with the zip's name.
    Entries that would land outside that folder (absolute paths, '..') are skipped; oversized archives are refused."""
    import zipfile
    try:
        with zipfile.ZipFile(p) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            total = sum(i.file_size for i in infos)
            if len(infos) > UNZIP_MAX_FILES or total > UNZIP_MAX_BYTES:
                return {"unzip_error": f"not unpacked: {len(infos)} files, {total / 1024 ** 2:.0f} MB uncompressed "
                                       f"(limits {UNZIP_MAX_FILES} files, {UNZIP_MAX_BYTES / 1024 ** 3:.0f} GB)"}
            d, n = p.with_name(p.stem), 1
            while d.exists():
                n += 1
                d = p.with_name(f"{p.stem} ({n})")
            root = d.resolve()
            files, skipped = [], []
            for i in infos:
                parts = [re.sub(r'[<>:"|?*\x00-\x1f]', "_", s).strip(" ") for s in i.filename.replace("\\", "/").split("/")]
                parts = [s for s in parts if s not in ("", ".")]
                target = (root.joinpath(*parts)).resolve() if parts else root
                if not parts or ".." in parts or i.filename.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", i.filename) \
                        or root not in target.parents:
                    skipped.append(i.filename)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
                files.append(str(target.relative_to(root)))
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError) as e:  # bad, encrypted or unsupported zip
        log.info(f"could not unpack {p.name}: {e!r}")
        return {"unzip_error": f"could not be unpacked ({e})"}
    log.info(f"unpacked {p.name}: {len(files)} files into {d}" + (f", skipped {len(skipped)} unsafe paths" if skipped else ""))
    return {"unzipped": str(d), "files": files, "skipped": skipped}


def xlsx_lines(p):
    """Cell values of every sheet (stored values, so formulas give their last computed result), tab-separated."""
    import xml.etree.ElementTree as ET
    import zipfile
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    with zipfile.ZipFile(p) as z:
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
        rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
        lines = []
        for sh in ET.fromstring(z.read("xl/workbook.xml")).find("m:sheets", ns):
            target = rels.get(sh.get(rid), "")
            path = target.lstrip("/") if target.startswith("/") else "xl/" + target
            if path not in names:
                continue
            lines.append(f"## Sheet {sh.get('name')}")
            for row in ET.fromstring(z.read(path)).iter(f"{{{ns['m']}}}row"):
                cells = []
                for c in row.findall("m:c", ns):
                    col = re.match(r"[A-Z]+", c.get("r", "A")).group()
                    ci = 0
                    for ch in col:
                        ci = ci * 26 + ord(ch) - 64
                    v = c.find("m:v", ns)
                    t = c.get("t")
                    if t == "s" and v is not None:
                        val = shared[int(v.text)]
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter(f"{{{ns['m']}}}t"))
                    else:
                        val = v.text if v is not None else ""
                    cells += [""] * (ci - 1 - len(cells)) + [val or ""]
                if any(cells):
                    lines.append(f"{row.get('r')}: " + "\t".join(cells))
    return lines


def office_text(p):
    """Word / PowerPoint / Excel files can't be read by Claude's Read tool: write their text next to them (.txt)."""
    import zipfile
    ext = p.suffix.lower()
    if ext not in (".docx", ".pptx", ".xlsx", ".xlsm"):
        return None
    try:
        lines = []
        if ext in (".xlsx", ".xlsm"):
            lines = xlsx_lines(p)
        else:
            with zipfile.ZipFile(p) as z:
                parts = ["word/document.xml"] if ext == ".docx" else sorted(
                    (n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                    key=lambda n: int(re.search(r"\d+", n.rsplit("/", 1)[1]).group()))
                for i, part in enumerate(parts):
                    xml = z.read(part).decode("utf-8", "replace")
                    if ext == ".pptx":
                        lines.append(f"## Slide {i + 1}")
                    for para in re.findall(r"<(?:w|a):p[ >].*?</(?:w|a):p>", xml, re.S):
                        t = "".join(re.findall(r"<(?:w|a):t(?: [^>]*)?>([^<]*)</(?:w|a):t>", para))
                        if t.strip():
                            lines.append(t.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'"))
        out = p.with_name(p.name + ".txt")
        out.write_text("\n".join(lines), encoding="utf-8")
        return out
    except Exception as e:  # noqa: BLE001 (the original file is still there)
        log.info(f"could not extract text from {p.name}: {e!r}")
        return None


def spawn(coro):
    t = asyncio.ensure_future(coro)
    t.add_done_callback(lambda t: t.cancelled() or not t.exception() or log.error(f"task failed: {t.exception()!r}"))
    return t


async def h_ws(req):
    if req.query.get("token") != TOKEN or req.headers.get("Origin") not in allowed_origins():
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(max_msg_size=0, heartbeat=30)
    await ws.prepare(req)
    if bridge.ws is not None and not bridge.ws.closed:   # newest tab wins; the old one is told not to reconnect
        old = bridge.ws
        bridge.fail_pending("viewer replaced by a newer tab")
        await old.close(code=4000, message=b"replaced by a newer viewer tab")
    bridge.ws = ws
    bridge.connected.set()
    log.info("viewer connected")
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            data = json.loads(msg.data)
            kind = data.get("type")
            if kind is None:   # answer to a command
                fut = bridge.pending.get(data.get("id"))
                if fut and not fut.done():
                    fut.set_result(data)
            elif kind == "chat":
                spawn(chat.send(data.get("text") or "", data.get("context") or "", data.get("image"), data.get("model") or ""))
            elif kind == "chat_stop":
                spawn(chat.stop())
            elif kind == "chat_reset":
                spawn(chat.reset())
            elif kind == "req":
                spawn(page_request(data))
    finally:
        if bridge.ws is ws:
            bridge.ws = None
            bridge.connected.clear()
            bridge.fail_pending("viewer disconnected")
            log.info("viewer disconnected")
    return ws


async def h_file(req):
    p = (WORK / req.match_info["project"] / req.match_info["name"]).resolve()
    if WORK.resolve() not in p.parents or not p.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(p, headers={"Cache-Control": "no-store"})


async def start_web():
    app = web.Application(client_max_size=1024 ** 3)
    app.add_routes([web.get("/", h_index), web.get("/ClaudeCAD.html", h_index), web.get("/step_viewer_v2.html", h_index), web.get("/token", h_token),
                    web.get("/ws", h_ws), web.get("/files/{project}/{name}", h_file), web.post("/upload", h_upload)])
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    for port in range(BASE_PORT, BASE_PORT + 10):
        try:
            await web.TCPSite(runner, "127.0.0.1", port).start()
            bridge.port = port
            log.info(f"viewer at {bridge.url}  (working folder {WORK})")
            return runner
        except OSError:
            continue
    log.error(f"no free port in {BASE_PORT}-{BASE_PORT + 9}; the viewer link is unavailable")
    return runner


# ---------------------------------------------------------------- projects & versions
def safe_name(s):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", str(s)).strip("._") or "model"


def proj_dir(project):
    return WORK / safe_name(project)


def versions(project):
    f = proj_dir(project) / "versions.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else []


def add_version(project, data: bytes, note: str, prev=None):
    """Save the next version. prev = the version this one was made from (used by undo); default the latest."""
    d = proj_dir(project)
    d.mkdir(parents=True, exist_ok=True)
    vs = versions(project)
    v = vs[-1]["v"] + 1 if vs else 1
    fn = f"v{v:03d}.step"
    (d / fn).write_bytes(data)
    vs.append({"v": v, "file": fn, "note": note, "time": datetime.now().isoformat(timespec="seconds"),
               "prev": (vs[-1]["v"] if vs else 0) if prev is None else prev})
    (d / "versions.json").write_text(json.dumps(vs, indent=1), encoding="utf-8")
    return v, fn


def version_entry(project, v=None):
    vs = versions(project)
    if not vs:
        raise ValueError(f"No project '{project}' in {WORK}")
    if v is None:
        return vs[-1]
    for e in vs:
        if e["v"] == v:
            return e
    raise ValueError(f"Project '{project}' has no version {v} (has 1..{vs[-1]['v']})")


async def show_version(project, v=None, keep_view=True, replace_name=None):
    p = safe_name(project)
    e = version_entry(p, v)
    return await bridge.call("load", url=f"/files/{p}/{e['file']}", name=f"{p}.step", project=p, version=e["v"],
                             keepView=keep_view, replaceName=replace_name)


def write_out(path, data: bytes, overwrite):
    out = Path(path).expanduser()
    if out.exists() and not overwrite:
        raise FileExistsError(f"{out} exists; pass overwrite=true to replace it")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(data)
    return out


async def apply_edit_raw(op, part, file=None, **args):
    """Have the page rewrite the STEP text, save it as the next version, load it back. -> dict"""
    r = await bridge.call("edit", op=op, part=part, file=file, **args)
    project, replace_name = r.get("project"), None
    if not project:   # a file dropped into the viewer by hand: make it a project, original as v001
        base = safe_name(Path(r["file"]).stem)
        project, i = base, 2
        while versions(project):
            project, i = f"{base}_{i}", i + 1
        add_version(project, base64.b64decode(r["original"]), f"original ({r['file']}, dropped into the viewer)")
        replace_name = r["file"]
    v, fn = add_version(project, base64.b64decode(r["data"]), r["note"])
    res = await show_version(project, v, keep_view=True, replace_name=replace_name)
    return {"project": project, "version": v, "note": r["note"], "path": str(proj_dir(project) / fn), "tree": res["tree"]}


async def apply_edit(op, part, file=None, **args):
    r = await apply_edit_raw(op, part, file, **args)
    return f"{r['note']}.\nSaved as project '{r['project']}' v{r['version']} ({r['path']}).\n\n{r['tree']}"


async def undo_version(project, version=None):
    p = safe_name(project)
    cur = version_entry(p, version)
    prev = cur.get("prev", cur["v"] - 1)
    if not prev or prev < 1:
        raise ValueError(f"Nothing to undo: version {cur['v']} of '{p}' is the first one.")
    pe = version_entry(p, prev)
    v, _ = add_version(p, (proj_dir(p) / pe["file"]).read_bytes(), f"undo v{cur['v']} (back to v{prev})",
                       prev=pe.get("prev", prev - 1))
    await show_version(p, v, keep_view=True)
    return {"version": v, "undone": cur["v"],
            "message": f"Undid version {cur['v']} ({cur['note']}). Back to the state of version {prev}, saved as version {v}."}


def standalone_script(p, v, inputs):
    """A CadQuery script from the chat as a source file that runs on its own: `python file.py` writes the STEP."""
    body = (proj_dir(p) / f"v{v:03d}_script.py").read_text(encoding="utf-8")
    used = {k: x for k, x in inputs.items() if k in body}
    return (f"# CadQuery source of '{p}' version {v}, written by Claude in the STEP viewer chat.\n"
            f"# Run it with Python where CadQuery is installed (python <this file>): it writes {p}_v{v:03d}.step.\n"
            "import cadquery as cq\n"
            f"INPUTS = {json.dumps(used, indent=1)}  # earlier models the script reads (paths on the PC it was made on)\n"
            f"OUTPUT = {json.dumps(f'{p}_v{v:03d}.step')}\n\n"
            "# ---- script ----\n" + body.rstrip() + "\n# ---- end ----\n\n"
            "if __name__ == '__main__':\n"
            "    if isinstance(result, cq.Assembly):\n        result.save(OUTPUT)\n"
            "    else:\n        cq.exporters.export(result, OUTPUT, exportType='STEP')\n"
            "    print('wrote', OUTPUT)\n")


def save_chat(markdown, images, messages=None, models=None):
    """Pack the conversation (as the page shows it), its snapshots and the CadQuery scripts into a zip.
    chat.json (messages + open models) is what open_chat reads back; chat.md is for people."""
    import zipfile
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    out = WORK / "_chat" / "saved" / f"chat_{stamp}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    latest, files = {}, []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p, v, inputs in chat.scripts:
            if (proj_dir(p) / f"v{v:03d}_script.py").exists():
                z.writestr(f"scripts/{p}_v{v:03d}.py", standalone_script(p, v, inputs))
                files.append(f"scripts/{p}_v{v:03d}.py")
                latest[p] = (v, inputs)
        for p, (v, inputs) in latest.items():
            z.writestr(f"{p}.py", standalone_script(p, v, inputs))
        up, total = WORK / "_chat" / "uploads" / chat.sid[:8], 0
        for f in sorted(up.glob("*")) if up.exists() else []:
            total += f.stat().st_size
            if f.is_file() and total <= 300 * 1024 ** 2:
                z.write(f, f"attachments/{f.name}")
        for im in images[:200]:
            z.writestr(f"images/{safe_name(im.get('name') or 'image')}.png", base64.b64decode(im.get("b64") or ""))
        src = "\n".join(f"- `{p}.py` (latest, version {v})" for p, (v, _) in latest.items()) or "- (no CadQuery scripts were run)"
        z.writestr("chat.md", markdown + "\n\n## Source files in this zip\n" + src +
                   ("\n- every version: " + ", ".join(f"`{f}`" for f in files) if files else "") + "\n")
        z.writestr("session.json", json.dumps({"claude_session_id": chat.sid, "model": chat.model, "saved": stamp,
                                               "work_folder": str(WORK),
                                               "scripts": [[p, v, inputs] for p, v, inputs in chat.scripts]}, indent=1))
        if messages is not None:
            z.writestr("chat.json", json.dumps({"format": 1, "messages": messages, "models": models or []}, indent=1))
    log.info(f"saved the chat to {out}")
    return {"path": str(out), "name": out.name, "data": base64.b64encode(out.read_bytes()).decode()}


def claude_session_exists(sid):
    """Claude Code keeps a session as <config>/projects/<cwd with non-alphanumerics as '-'>/<id>.jsonl; the chat runs
    with cwd = WORK, so --resume only finds sessions stored under WORK's folder."""
    cfg = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude"))
    return bool(sid) and (cfg / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(WORK)) / f"{sid}.jsonl").is_file()


def model_urls(models):
    """The page's open models ({name, project, version}) with the URL to load each project version again (None if gone)
    and the project's latest version now (latest, latest_url): Open and a reload load the latest."""
    out = []
    for m in models or []:
        p, v, url, last = m.get("project"), m.get("version"), None, None
        if p and v:
            with contextlib.suppress(Exception):
                url = f"/files/{safe_name(p)}/{version_entry(safe_name(p), int(v))['file']}"
            with contextlib.suppress(Exception):
                last = version_entry(safe_name(p))
        out.append({**m, "url": url, "latest": last["v"] if last else None,
                    "latest_url": f"/files/{safe_name(p)}/{last['file']}" if last else None})
    return out


async def open_chat(data_b64, name=""):
    """Continue a chat saved by save_chat: resume its Claude Code session when it is still on this PC, otherwise start
    a new one that gets the saved transcript with the next message. Restores the attachments and the script list."""
    import io
    import zipfile
    try:
        z = zipfile.ZipFile(io.BytesIO(base64.b64decode(data_b64)))
    except (zipfile.BadZipFile, ValueError):
        raise ValueError(f"{name or 'the file'} is not a zip saved by this chat")
    names = set(z.namelist())
    if "chat.md" not in names and "chat.json" not in names:
        raise ValueError(f"{name or 'the file'} is not a saved chat (no chat.md inside)")
    rd = lambda n: z.read(n).decode("utf-8", "replace") if n in names else ""  # noqa: E731
    sess = json.loads(rd("session.json") or "{}")
    conv = json.loads(rd("chat.json") or "null")
    md = rd("chat.md").split("\n\n## Source files in this zip")[0]
    await chat.reset()
    sid = sess.get("claude_session_id")
    resumed = claude_session_exists(sid)
    if resumed:
        chat.sid, chat.used = sid, True
    else:
        chat.primer = md
    chat.scripts = []
    for s in sess.get("scripts") or []:
        p, v = safe_name(s[0]), int(s[1])
        if (proj_dir(p) / f"v{v:03d}_script.py").exists():
            inputs = s[2] if len(s) > 2 and isinstance(s[2], dict) else \
                {q.name: str(q / versions(q.name)[-1]["file"]) for q in WORK.glob("*") if (q / "versions.json").exists()}
            chat.scripts.append((p, v, inputs))
    up = WORK / "_chat" / "uploads" / chat.sid[:8]
    n_att = 0
    for n in names:
        if n.startswith("attachments/") and not n.endswith("/"):
            dest = up / Path(n).name
            if not dest.exists():
                up.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(z.read(n))
            n_att += 1
    images = {Path(n).stem: base64.b64encode(z.read(n)).decode() for n in names
              if n.startswith("images/") and n.lower().endswith(".png")}
    models = list((conv or {}).get("models") or [])
    if not any(m.get("project") for m in models) and chat.scripts:
        # saved with no project open (e.g. after the tab was closed): the project this conversation built last
        p, v, _ = chat.scripts[-1]
        models.insert(0, {"name": f"{p}.step", "project": p, "version": v, "from_scripts": True})
    models = model_urls(models)
    log.info(f"opened saved chat {name} ({'resumed session ' + sid if resumed else 'new session, primed with the transcript'})")
    return {"messages": (conv or {}).get("messages"), "markdown": md, "images": images, "resumed": resumed,
            "model": sess.get("model") or "", "models": models, "attachments": n_att}


async def page_request(m):
    """Requests the page makes by itself (approve a proposal, undo)."""
    rid, op, a = m.get("rid"), m.get("op"), m.get("args") or {}
    try:
        if op == "apply":
            res = await apply_edit_raw(a["op"], a["part"], a.get("file"), **(a.get("args") or {}))
            res.pop("tree", None)
        elif op == "undo":
            res = await undo_version(a["project"], a.get("version"))
        elif op == "save_chat":
            res = save_chat(a.get("markdown") or "", a.get("images") or [], a.get("messages"), a.get("models"))
        elif op == "open_chat":
            res = await open_chat(a.get("data") or "", a.get("name") or "")
        elif op == "chat_view_save":   # the page keeps the server's copy of its panel up to date
            chat.save_view(a.get("messages"), a.get("images"), a.get("models"), a.get("model") or "")
            res = {}
        elif op == "chat_view":        # a newly opened page asks for the conversation that is still running
            res = chat.view_state()
        else:
            raise ValueError(f"unknown request {op}")
        await bridge.push({"type": "res", "rid": rid, "ok": True, "result": res})
    except Exception as e:  # noqa: BLE001 (reported to the page)
        log.info(f"page request {op} failed: {e}")
        await bridge.push({"type": "res", "rid": rid, "ok": False, "error": str(e)})


# ---------------------------------------------------------------- MCP tools
INSTRUCTIONS = """
Drives a STEP (CAD) viewer open in the user's browser. Typical loop: load_step -> get_tree -> screenshot ->
edit (move_part / rotate_part / duplicate_part / rename_part / recolor_part / delete_part) -> screenshot to check.
Parts are addressed by name when unique, otherwise by tree path from get_tree, e.g. "Frame/Bolt[2]".
All lengths are mm, in the assembly's world frame (z up). Every edit is saved as a new version
(list_versions / revert to undo); the user's original files are never modified. Edits change placements, names,
colours and occurrences only, not the solids' shapes; for new or modified geometry use run_cadquery.
The user watches the viewer live, so keep the camera on what you are working on.
"""
mcp = FastMCP("step-viewer", instructions=INSTRUCTIONS)          # for a Claude Code terminal (stdio)
chat_mcp = FastMCP("viewer", instructions=INSTRUCTIONS)          # for the page's chat (HTTP); edits become proposals


async def viewer_status() -> str:
    """Connection state, viewer URL, working folder, saved projects and the files loaded in the viewer."""
    lines = [f"viewer URL: {bridge.url if bridge.port else 'not running'}",
             f"connected: {bridge.ws is not None and not bridge.ws.closed}", f"working folder: {WORK}"]
    projs = sorted(p.name for p in WORK.glob("*") if (p / "versions.json").exists()) if WORK.exists() else []
    lines.append("projects: " + (", ".join(f"{p} (v{versions(p)[-1]['v']})" for p in projs) or "none"))
    if bridge.ws is not None and not bridge.ws.closed:
        lines.append("loaded in viewer: " + json.dumps(await bridge.call("files")))
    return "\n".join(lines)


async def open_viewer() -> str:
    """Open the viewer page in the default browser (it connects back automatically)."""
    if bridge.port is None:
        raise RuntimeError("web server not running")
    webbrowser.open(bridge.url)
    bridge.opened_browser = True
    return f"Opened {bridge.url}"


async def load_step(path: str, project: str | None = None) -> str:
    """Load a .step/.stp file from disk into the viewer. A working copy is saved as the next version of the project
    (default project name: the file name); the original file is never modified. Returns the part tree."""
    src = Path(path).expanduser()
    if not src.is_file():
        raise ValueError(f"No such file: {src}")
    p = safe_name(project or src.stem)
    v, fn = add_version(p, src.read_bytes(), f"imported from {src}")
    r = await show_version(p, v, keep_view=False)
    return f"Loaded {src.name} as project '{p}' v{v} (working copy {proj_dir(p) / fn}).\n\n{r['tree']}"


async def open_project(project: str, version: int | None = None) -> str:
    """Show a saved project in the viewer (latest version, or the given one) without creating a new version."""
    r = await show_version(project, version, keep_view=False)
    return r["tree"]


async def get_tree(file: str | None = None, depth: int = 8) -> str:
    """The assembly tree of the loaded file(s): names, kind (assembly / part / body), hidden state.
    Siblings with the same name get [n]; a path is the names joined with '/'."""
    return await bridge.call("tree", file=file, depth=depth)


async def get_part_info(part: str, file: str | None = None) -> str:
    """Bounding box (mm), mesh volume and area, bodies, colour, STEP product, number of instances, and the world
    placement (origin and XYZ rotation) of a part or assembly."""
    return json.dumps(await bridge.call("info", part=part, file=file), indent=1)


async def screenshot(view: str = "iso", highlight: list[str] | None = None, isolate: list[str] | None = None,
                     hide: list[str] | None = None, file: str | None = None, width: int = 1200,
                     height: int = 900) -> Image:
    """Render the viewer to a PNG. view: iso, front, back, side, left, right, top, bottom, or current (keep the
    camera). The camera fits the visible parts. highlight: parts tinted orange; isolate: show only these;
    hide: hide these. Visibility and highlight changes last only for this picture; the camera stays where it ends."""
    r = await bridge.call("screenshot", view=view, highlight=highlight or [], isolate=isolate or [], hide=hide or [],
                          file=file, width=width, height=height)
    return Image(data=base64.b64decode(r["png"]), format="png")


async def measure_clearance(part_a: str, part_b: str, file: str | None = None) -> str:
    """Approximate minimum distance (mm) between two parts, with the closest points. Mesh-based: about as accurate
    as the display mesh; ~0 means touching or interfering."""
    return json.dumps(await bridge.call("clearance", a=part_a, b=part_b, file=file), indent=1)


async def set_visibility(parts: list[str], visible: bool, file: str | None = None) -> str:
    """Show or hide parts in the viewer (persists, the user sees it too)."""
    return await bridge.call("visibility", parts=parts, visible=visible, file=file)


async def section_cut(enabled: bool = True, axis: str = "y", at: float | None = None, flip: bool = False) -> str:
    """Section cut normal to x, y or z. at: plane position in mm along that axis (default: model centre).
    Keeps the + side, or the - side with flip. enabled=false removes the cut."""
    return json.dumps(await bridge.call("slice", enabled=enabled, axis=axis, at=at, flip=flip))


async def move_part(part: str, dx: float = 0, dy: float = 0, dz: float = 0, file: str | None = None) -> str:
    """Translate a part or sub-assembly by (dx, dy, dz) mm in world coordinates. Saved as a new version."""
    return await apply_edit("move", part, file, dx=dx, dy=dy, dz=dz)


async def rotate_part(part: str, axis: str | list[float], angle_deg: float, about: str | list[float] = "center",
                      file: str | None = None) -> str:
    """Rotate a part or sub-assembly by angle_deg (right-hand rule) about a world axis ("x", "y", "z" or [x, y, z])
    through its bounding-box centre ("center"), the world origin ("origin"), or a point [x, y, z] mm."""
    return await apply_edit("rotate", part, file, axis=axis, angle_deg=angle_deg, about=about)


async def duplicate_part(part: str, dx: float = 0, dy: float = 0, dz: float = 0, name: str | None = None,
                         file: str | None = None) -> str:
    """Add another instance of a part or sub-assembly, offset by (dx, dy, dz) mm in world coordinates."""
    return await apply_edit("duplicate", part, file, dx=dx, dy=dy, dz=dz, name=name)


async def rename_part(part: str, new_name: str, file: str | None = None) -> str:
    """Rename a part (its STEP product, so every instance) or an occurrence."""
    return await apply_edit("rename", part, file, new_name=new_name)


async def recolor_part(part: str, color: str, file: str | None = None) -> str:
    """Colour a part or assembly ("#rrggbb" or a CSS colour name). Applies to every instance of the product."""
    return await apply_edit("recolor", part, file, color=color)


async def delete_part(part: str, file: str | None = None) -> str:
    """Remove one occurrence of a part or sub-assembly from its parent. Saved as a new version (revert to undo)."""
    return await apply_edit("delete", part, file)


async def list_versions(project: str) -> str:
    """The saved versions of a project with their notes."""
    return "\n".join(f"v{e['v']}  {e['time']}  {e['note']}" for e in versions(project)) or f"No project '{project}'"


async def revert(project: str, version: int) -> str:
    """Make an earlier version current again (saved as a new version, so nothing is lost) and show it."""
    e = version_entry(project, version)
    v, fn = add_version(project, (proj_dir(project) / e["file"]).read_bytes(), f"revert to v{version}")
    await show_version(project, v, keep_view=True)
    return f"Reverted '{project}' to v{version}, saved as v{v}."


async def save_copy(project: str, path: str, version: int | None = None, overwrite: bool = False) -> str:
    """Copy a project version (default: latest) to a path of the user's choice, e.g. next to their original."""
    e = version_entry(project, version)
    out = write_out(path, (proj_dir(project) / e["file"]).read_bytes(), overwrite)
    return f"Saved '{project}' v{e['v']} to {out}"


async def export_part(part: str | None, path: str, format: str = "step", file: str | None = None,
                      overwrite: bool = False) -> str:
    """Export one part/assembly (or the whole file when part is null) to disk as "step" (exact B-rep cut from the
    file when possible, else a mesh STEP) or "stl" (binary, mm, world coordinates)."""
    r = await bridge.call("export", part=part, file=file, format=format.lower())
    out = write_out(path, base64.b64decode(r["data"]), overwrite)
    return f"Wrote {out} ({r['note']})"


async def run_cadquery(script: str, name: str, timeout_s: int = 300) -> str:
    """Build or modify geometry with CadQuery (Python). The script runs in a separate Python process with `cq`
    imported and these globals: INPUTS = {project: path of its latest STEP version} and OUTPUT = target path.
    It must assign the final cq.Workplane / Shape / Assembly to `result`
    (e.g. result = cq.importers.importStep(INPUTS["bracket"]).faces(">Z").workplane().hole(6)).
    The result is saved as the next version of project `name` and shown in the viewer; the script is saved next to
    it as vNNN_script.py. Re-running with the same name replaces what the viewer shows for that project."""
    p = safe_name(name)
    d = proj_dir(p)
    d.mkdir(parents=True, exist_ok=True)
    out, src = d / "_cq_out.step", d / "_cq_script.py"
    out.unlink(missing_ok=True)
    inputs = {q.name: str(q / versions(q.name)[-1]["file"]) for q in WORK.glob("*") if (q / "versions.json").exists()}
    src.write_text("import cadquery as cq\n"
                   f"INPUTS = {json.dumps(inputs)}\nOUTPUT = {json.dumps(str(out))}\n"
                   "# ---- script ----\n" + script + "\n# ---- end ----\n"
                   "if 'result' not in globals():\n    raise SystemExit('the script must assign the final shape to `result`')\n"
                   "if isinstance(result, cq.Assembly):\n    result.save(OUTPUT)\n"
                   "else:\n    cq.exporters.export(result, OUTPUT, exportType='STEP')\n", encoding="utf-8")
    proc = await asyncio.create_subprocess_exec(sys.executable, str(src), cwd=str(d), stdin=asyncio.subprocess.DEVNULL,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        so, se = await asyncio.wait_for(proc.communicate(), timeout_s)
    except asyncio.TimeoutError:
        proc.kill()
        raise RuntimeError(f"CadQuery script did not finish within {timeout_s} s")
    err = se.decode(errors="replace")[-4000:]
    if proc.returncode != 0 or not out.exists():
        hint = "\n(CadQuery is not installed: run  pip install cadquery)" if "No module named 'cadquery'" in err else ""
        raise RuntimeError(f"CadQuery script failed (exit {proc.returncode}):\n{err}{hint}")
    v, fn = add_version(p, out.read_bytes(), "run_cadquery")
    out.unlink(missing_ok=True)
    (d / f"v{v:03d}_script.py").write_text(script, encoding="utf-8")
    chat.scripts.append((p, v, inputs))
    r = await show_version(p, v, keep_view=False)
    tail = so.decode(errors="replace")[-1500:].strip()
    printed = " Script output:\n" + tail if tail else ""
    return f"Built '{p}' v{v} ({d / fn}).{printed}\n\n{r['tree']}"


# chat versions of the edit tools: the change is shown to the user in red and applied only if they approve it
async def propose(op, part, file, why, **args):
    r = await bridge.call("propose", op=op, part=part, file=file, why=why or "", **args)
    if r.get("status") == "invalid":
        return f"Could not propose #{r['id']} ({r['description']}): {r.get('problem')}"
    return (f"Proposed #{r['id']}: {r['description']}. The user sees it in red in the viewer and applies it only if "
            "they approve it; you are not told the outcome until their next message.")


async def chat_move_part(part: str, dx: float = 0, dy: float = 0, dz: float = 0, why: str = "", file: str | None = None) -> str:
    """Propose translating a part or sub-assembly by (dx, dy, dz) mm in world coordinates. why: one short reason."""
    return await propose("move", part, file, why, dx=dx, dy=dy, dz=dz)


async def chat_rotate_part(part: str, axis: str | list[float], angle_deg: float, about: str | list[float] = "center",
                           why: str = "", file: str | None = None) -> str:
    """Propose rotating a part or sub-assembly by angle_deg (right-hand rule) about a world axis ("x", "y", "z" or
    [x, y, z]) through its bounding-box centre ("center"), the world origin ("origin"), or a point [x, y, z] mm."""
    return await propose("rotate", part, file, why, axis=axis, angle_deg=angle_deg, about=about)


async def chat_duplicate_part(part: str, dx: float = 0, dy: float = 0, dz: float = 0, name: str | None = None,
                              why: str = "", file: str | None = None) -> str:
    """Propose adding another instance of a part or sub-assembly, offset by (dx, dy, dz) mm in world coordinates."""
    return await propose("duplicate", part, file, why, dx=dx, dy=dy, dz=dz, name=name)


async def chat_rename_part(part: str, new_name: str, why: str = "", file: str | None = None) -> str:
    """Propose renaming a part (its STEP product, so every instance) or an occurrence."""
    return await propose("rename", part, file, why, new_name=new_name)


async def chat_recolor_part(part: str, color: str, why: str = "", file: str | None = None) -> str:
    """Propose colouring a part or assembly ("#rrggbb" or a CSS colour name); applies to every instance."""
    return await propose("recolor", part, file, why, color=color)


async def chat_delete_part(part: str, why: str = "", file: str | None = None) -> str:
    """Propose removing one occurrence of a part or sub-assembly from its parent."""
    return await propose("delete", part, file, why)


SHARED_TOOLS = [viewer_status, load_step, open_project, get_tree, get_part_info, screenshot, measure_clearance,
                set_visibility, section_cut, list_versions, revert, save_copy, export_part, run_cadquery]
for _f in SHARED_TOOLS:
    mcp.tool()(_f)
    chat_mcp.tool()(_f)
for _f in [open_viewer, move_part, rotate_part, duplicate_part, rename_part, recolor_part, delete_part]:
    mcp.tool()(_f)
for _f in [chat_move_part, chat_rotate_part, chat_duplicate_part, chat_rename_part, chat_recolor_part, chat_delete_part]:
    chat_mcp.tool(name=_f.__name__.removeprefix("chat_"))(_f)


# ---------------------------------------------------------------- MCP over HTTP (for the chat's Claude Code)
class QuietServer(uvicorn.Server):   # no signal handling of its own (Ctrl+C belongs to the main program)
    @contextlib.contextmanager
    def capture_signals(self):
        yield

    def install_signal_handlers(self):
        pass


def require_token(app):
    want = f"Bearer {TOKEN}".encode()

    async def guarded(scope, receive, send):
        if scope["type"] == "http" and dict(scope.get("headers") or []).get(b"authorization") != want:
            await send({"type": "http.response.start", "status": 403, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"forbidden"})
            return
        await app(scope, receive, send)
    return guarded


async def start_mcp_http():
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    bridge.mcp_port = sock.getsockname()[1]
    config = uvicorn.Config(require_token(chat_mcp.streamable_http_app()), log_config=None, access_log=False,
                            lifespan="on", log_level="warning")
    server = QuietServer(config)
    task = spawn(server.serve(sockets=[sock]))
    log.info(f"chat MCP endpoint on 127.0.0.1:{bridge.mcp_port}")
    return server, task


# ---------------------------------------------------------------- the chat: Claude Code run in the background
CHAT_RULES = """You are working inside the user's STEP viewer, a 3D CAD viewer open in their browser, through the `viewer` MCP tools. The user chats with you from a panel next to the model and watches the viewer live. Each message carries context: the open files and assembly tree, usually a render of their current view (sometimes with marks they drew on it), an analysis of which parts lie under each mark, and points they picked on the model with exact coordinates, surface normals and hole centres/diameters (mm, world frame, Z up). Use picked points for exact positions and directions; use marks for intent. A DIMENSION mark (double arrow with a value) means the user wants that distance to be the written value: find which feature distance it spans (its ends' surface points and the current distance are given) and change the model so that distance has that value; ask if the feature is unclear. Files the user attaches are listed under "Attached files" with their full paths: open them with Read (text, code, CSV, JSON, images, PDF; for Word/PowerPoint/Excel read the .txt extracted next to them). Load an attached STEP/STP with load_step, or read it in a CadQuery script with cq.importers.importStep(<its path>).

How to work:
- New geometry or changes to a part's shape: write CadQuery and call run_cadquery. Put the main dimensions as named variables at the top so later changes are easy, build clean solids in mm, give the project a short descriptive name, and re-run your own script with changes when the user asks for modifications (the latest script is saved next to each version as vNNN_script.py in the project's folder of the working directory; you may Read it). To modify a STEP the user loaded, import it from INPUTS[project]. After building, check the result with screenshot when the shape matters.
- Changes to an assembly (move_part, rotate_part, duplicate_part, rename_part, recolor_part, delete_part) are PROPOSALS here: each returns a number, the user sees it in red and approves or rejects it. Give each a short `why`. Do not wait for approval and do not ask the user to approve; say briefly what you proposed. You learn the outcome from the "Your proposals so far" list in their next message.
- If the request is unclear, ask one short question instead of guessing. If a drawing is approximate, round to sensible values and say what you assumed.
- Keep replies short. The chat panel renders Markdown (bold, bullet and numbered lists, `code`, code blocks, small
  tables, links) and LaTeX math ($...$ inline, $$...$$ on its own line): use them where they help, e.g. formulas for
  stresses, clearances or tolerances. Avoid big headings; the panel is narrow."""


class ChatSession:
    def __init__(self):
        self.proc = None
        self.sid = str(uuid.uuid4())
        self.used = False          # the session id exists on disk (resume it next time)
        self.model = None
        self.busy = False
        self.got_text = False
        self.stderr_tail = []
        self.started_turn = None
        self.scripts = []          # CadQuery scripts run since this conversation started: (project, version, inputs)
        self.primer = None         # transcript of an opened saved chat whose session is gone: sent with the next message
        self.view = None           # the panel as the page last showed it ({messages, images, models}), for a reloaded tab
        self.turn = None           # the reply being written (or finished while no page was showing it): {text, tools, done}

    def claude_exe(self):
        exe = os.environ.get("STEP_BRIDGE_CLAUDE") or shutil.which("claude")
        if not exe:
            raise RuntimeError("Claude Code ('claude') was not found on PATH. Install it, sign in once in a terminal, "
                               "or set STEP_BRIDGE_CLAUDE to its path.")
        return exe

    async def start(self, model):
        if bridge.mcp_port is None:
            raise RuntimeError("the chat's MCP endpoint is not running")
        cdir = WORK / "_chat"
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / "mcp.json").write_text(json.dumps({"mcpServers": {"viewer": {
            "type": "http", "url": f"http://127.0.0.1:{bridge.mcp_port}/mcp",
            "headers": {"Authorization": f"Bearer {TOKEN}"}}}}), encoding="utf-8")
        (cdir / "rules.md").write_text(CHAT_RULES, encoding="utf-8")
        args = [self.claude_exe(), "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
                "--include-partial-messages", "--mcp-config", str(cdir / "mcp.json"), "--strict-mcp-config",
                "--allowedTools", "mcp__viewer,Read", "--disallowedTools", "Bash,Edit,Write,NotebookEdit,WebFetch,WebSearch,Task",
                "--append-system-prompt-file", str(cdir / "rules.md")]
        args += ["--resume", self.sid] if self.used else ["--session-id", self.sid]
        if model:
            args += ["--model", model]
        log.info(f"starting Claude Code for the chat (session {self.sid}{', model ' + model if model else ''})")
        self.proc = await asyncio.create_subprocess_exec(*args, cwd=str(WORK), stdin=asyncio.subprocess.PIPE,
                                                         stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                         limit=256 * 1024 * 1024)
        self.used, self.model, self.stderr_tail = True, model, []
        spawn(self._read_out(self.proc))
        spawn(self._read_err(self.proc))

    async def _read_err(self, proc):
        async for raw in proc.stderr:
            line = raw.decode(errors="replace").rstrip()
            if line:
                log.info(f"claude: {line}")
                self.stderr_tail = (self.stderr_tail + [line])[-15:]

    async def _read_out(self, proc):
        async for raw in proc.stdout:
            try:
                ev = json.loads(raw)
            except ValueError:
                continue
            try:
                await self._event(ev)
            except Exception as e:  # noqa: BLE001
                log.error(f"chat event failed: {e!r}")
        await proc.wait()
        if proc is self.proc:
            self.proc = None
            if self.busy:
                self.busy = False
                why = "\n".join(self.stderr_tail[-6:]) or f"exit code {proc.returncode}"
                self._turn_done(f"Claude Code stopped unexpectedly: {why}")
                await bridge.push({"type": "chat", "kind": "error", "text": f"Claude Code stopped unexpectedly: {why}"})

    async def _event(self, ev):
        t = ev.get("type")
        if t == "system" and ev.get("subtype") == "init":
            if ev.get("session_id"):
                self.sid = ev["session_id"]
            await bridge.push({"type": "chat", "kind": "status", "text": "Claude is working…"})
        elif t == "stream_event":
            e = ev.get("event") or {}
            if e.get("type") == "content_block_start" and (e.get("content_block") or {}).get("type") == "text" and self.got_text:
                self._turn_text("\n\n")
                await bridge.push({"type": "chat", "kind": "text", "delta": "\n\n"})
            elif e.get("type") == "content_block_delta" and (e.get("delta") or {}).get("type") == "text_delta":
                self.got_text = True
                self._turn_text(e["delta"].get("text", ""))
                await bridge.push({"type": "chat", "kind": "text", "delta": e["delta"].get("text", "")})
        elif t == "assistant":
            for b in (ev.get("message") or {}).get("content") or []:
                if b.get("type") == "tool_use":
                    inp = {k: v for k, v in (b.get("input") or {}).items() if isinstance(v, (str, int, float)) and len(str(v)) < 80}
                    if self.turn is not None:
                        self.turn["tools"].append(re.sub(r"^mcp__viewer__", "", str(b.get("name") or "")))
                        self.turn["status"] = {"name": b.get("name"), "input": inp}
                    await bridge.push({"type": "chat", "kind": "tool", "name": b.get("name"), "input": inp})
        elif t == "result":
            self.busy = False
            if not self.got_text and ev.get("result"):
                self._turn_text(str(ev["result"]))
                await bridge.push({"type": "chat", "kind": "text", "delta": str(ev["result"])})
            self._turn_done(f"Claude Code reported an error: {ev.get('result') or ev.get('subtype')}" if ev.get("is_error") else None)
            if ev.get("is_error"):
                await bridge.push({"type": "chat", "kind": "error", "text": f"Claude Code reported an error: {ev.get('result') or ev.get('subtype')}"})
            else:
                await bridge.push({"type": "chat", "kind": "done"})

    async def send(self, text, context, image_b64, model):
        if self.busy:
            await bridge.push({"type": "chat", "kind": "error", "text": "Claude is still answering the previous message."})
            return
        self.busy, self.got_text = True, False
        self.turn = {"text": "", "tools": [], "done": False, "status": None, "error": None}
        try:
            if self.proc is None or self.proc.returncode is not None or (model or None) != (self.model or None):
                await self._kill()
                await bridge.push({"type": "chat", "kind": "status", "text": "Starting Claude…"})
                await self.start(model)
            content = []
            if image_b64:
                content.append({"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": image_b64}})
            prime = ""
            if self.primer:
                prime = ("## Earlier conversation (restored from a saved chat; continue from where it left off)\n"
                         + self.primer.strip()[-60000:] + "\n\n")
                self.primer = None
            content.append({"type": "text", "text": prime + (context.strip() + "\n\n" if context.strip() else "") + "## My message\n" + text})
            line = json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n"
            self.proc.stdin.write(line.encode("utf-8"))
            await self.proc.stdin.drain()
        except Exception as e:  # noqa: BLE001 (shown in the chat)
            self.busy = False
            self._turn_done(str(e))
            await bridge.push({"type": "chat", "kind": "error", "text": str(e)})

    def _turn_text(self, s):
        if self.turn is not None:
            self.turn["text"] += s

    def _turn_done(self, error=None, stopped=False):
        if self.turn is not None:
            self.turn.update(done=True, error=error, stopped=stopped, status=None)

    def view_state(self):
        """What a newly opened (reloaded) page needs to show this conversation again."""
        v = self.view or {}
        return {"sid": self.sid, "messages": v.get("messages") or [], "images": v.get("images") or {},
                "models": model_urls(v.get("models")), "model": self.model or v.get("model") or "",
                "busy": self.busy, "turn": self.turn}

    def save_view(self, messages, images, models, model=""):
        self.view = {"messages": messages or [], "models": models or [], "model": model or "",
                     "images": {safe_name(i.get("name") or "image"): i.get("b64") or "" for i in (images or [])[:200]}}
        if not self.busy:
            self.turn = None   # the page has the finished reply in its messages now

    async def _kill(self):
        p, self.proc = self.proc, None
        if p is not None and p.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                p.kill()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(p.wait(), 10)

    async def stop(self):   # the conversation continues (resumed) with the next message
        was = self.busy
        self.busy = False
        await self._kill()
        if was:
            self._turn_done(stopped=True)
            await bridge.push({"type": "chat", "kind": "done", "stopped": True})

    async def reset(self):
        await self.stop()
        self.sid, self.used = str(uuid.uuid4()), False
        self.scripts = []
        self.primer = None
        self.view = self.turn = None


chat = ChatSession()


# ---------------------------------------------------------------- main
async def main():
    WORK.mkdir(parents=True, exist_ok=True)
    runner = await start_web()
    mcp_server, _ = await start_mcp_http()
    try:
        if "--serve" in sys.argv:   # the page with its chat, no terminal Claude
            if "--no-browser" not in sys.argv:
                webbrowser.open(bridge.url)
            bridge.opened_browser = True
            log.info("serving the viewer with its chat panel; Ctrl+C to stop")
            await asyncio.Event().wait()
        else:
            await mcp.run_stdio_async()
    finally:
        await chat._kill()
        mcp_server.should_exit = True
        await runner.cleanup()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
