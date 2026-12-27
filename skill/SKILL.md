---
name: rhino-sock-skill
description: Drive a live Rhino 3D CAD instance (Rhino 7 / IronPython 2.7) over one plain TCP JSON socket — query scene/layers/objects, run arbitrary RhinoCommon Python, capture the viewport, open/save .3dm files, and drive Rhino's command line. No MCP, no HTTP. Use when a task must model, inspect, modify, or verify geometry inside a running Rhino, or when the user mentions rhino-sock-skill, rhino_server, .3dm modeling, or the Rhino Python editor.
compatibility: Rhino 7+ (IronPython 2.7) on Windows with the bundled server running; the rhino-sock-oc OpenCode plugin (TypeScript, no Python needed) or Python 3.10+ on the client host for the CLI fallback.
---

# Rhino Sock Skill

Full control of a running Rhino over one TCP socket (default
`0.0.0.0:9876` on the Rhino machine). Everything is JSON over TCP:
one command per message, the connection stays open, every command is
logged Rhino-side. The whole contract is `docs/PROTOCOL.md`; the
hard-won payload rules are `AGENTS.md`.

In OpenCode, the `rhino-sock-oc` plugin exposes this as the `rhino`
tool namespace (`rhino_ping`, `rhino_scene`, `rhino_layers`,
`rhino_objects`, `rhino_selected`, `rhino_eval`, `rhino_exec`,
`rhino_capture`, `rhino_command`, `rhino_open`, `rhino_save`) — the
same wire protocol, spoken directly in TypeScript. Prefer those tools
over shelling out.

## 1. Make sure the Rhino-side server is running

The server is `rhino_server.py` in this skill directory. It runs
inside Rhino's Python editor (IronPython 2.7) and binds `0.0.0.0:9876`.

- Start: Rhino → Tools → Python Editor → Open →
  `<skill dir>/rhino_server.py` (use the Windows path Rhino sees) → Run.
  The command line should say `rhino-sock-skill server started on
  0.0.0.0:9876`. Stop: `stop_server()` in the editor.
- Verify: call `rhino_ping`.
- Connection refused from WSL? The server binds `0.0.0.0`, so in WSL
  NAT mode use the HNS gateway IP (`ip route show default` → the `via`
  address, e.g. `172.22.160.1:9876`) as the tool's `host` argument, not
  `127.0.0.1`. Full matrix in `AGENTS.md` → "Reaching Rhino".
- Server file changed / Rhino already running? Hot-load without a
  Rhino restart (from this skill directory):

  ```bash
  python scripts/load_server.py                  # replace instance on 9876
  python scripts/load_server.py --shadow-port 9877
  ```

## 2. Drive Rhino with the rhino tools

Tool calls return JSON text (same shapes as the Python CLI). Host/port
default to the plugin options (`RHINO_SOCK_HOST` / `RHINO_SOCK_PORT`,
else `127.0.0.1:9876`); pass `host`/`port` per call to override.

- `rhino_ping` — liveness + versions. Call first.
- `rhino_scene` — document path, units, object/layer counts.
- `rhino_layers` — all layers with counts/flags.
- `rhino_objects` — `layer`/`name` glob filters, `id`, `user_text`,
  `limit`.
- `rhino_selected` — what's selected; `grips` flag optional.
- `rhino_eval` — IronPython one-liner in `code` (assign to `result`).
- `rhino_exec` — payload from a `file` path or inline `code`.
- `rhino_capture` — viewport JPEG written to a host `path`.
- `rhino_command` — Rhino command line, e.g. `_-ZoomExtents`.
- `rhino_open` / `rhino_save` — .3dm paths visible to the Rhino-side
  process (`D:\...`, never `/mnt/...`).

Fallback (no plugin / scripting): the Python client in `src/`, run
from this directory with `PYTHONPATH=src python -m rhino_sock_skill
ping` (stdlib only, no install needed), or `pip install -e .` once.
The `Rhino` class works the same from any Python 3.10+ host:

```python
from rhino_sock_skill import Rhino

with Rhino("127.0.0.1", 9876) as r:
    r.ping()
    r.execute("result = 40 + 2")     # assign to `result` to return a value
    r.capture("viewport.jpg")
    r.run_command("_-ZoomExtents")
```

## 3. Writing `execute_code` payloads (IronPython 2.7) — the rules

- Wrap the WHOLE payload in ONE function; `def f(): ...` then
  `result = f()` at top level. Module-level imports/defs are invisible
  to function bodies (3-arg exec scope); a single top-level
  `globals().update({"rg": rg, ...})` exposes extra modules.
- Return by assigning to **`result`** at payload top level (never
  inside the function body).
- No f-strings, no walrus, no type hints. `str.format` or `%`.
- `rs` (rhinoscriptsyntax), `sc` (scriptcontext), `Rhino`, `System`,
  `json`, `time`, `base64` are PRE-INJECTED — do NOT `import
  RhinoScript`.
- Wrap in `try/except` and put `traceback.format_exc()` into
  `result` — instant error reporting.

**Before writing any nontrivial payload, read `AGENTS.md`** — this
Rhino 7 build has a modified RhinoCommon (missing
`BrepExtrusion`, `Box.ToBrep`, `Tolerance`, ...), broken coplanar
boolean unions, and other landmines, all documented with working
workarounds. Working patterns: `examples/create_sphere.py` (minimal
build), `examples/voronoi_panel.py` (full 70-cell panel).

## 4. Verify and debug

- `rhino_capture` writes a JPEG on the client host — view it to verify
  geometry visually.
- Rhino-side log (every command + reply):
  `%LOCALAPPDATA%\rhino-sock-skill\logs\rhino_sock_skill.log`
  (Windows user running Rhino). Check it before assuming a client bug.
- Paths: `open`/`save` take paths visible to the Rhino-side process —
  on a WSL client send `D:\...`, never `/mnt/d/...` (the client
  converts automatically).
- Rhino freezes while a command runs (main thread). Long builds take
  minutes; the socket protocol has no cancel.

## References

- `AGENTS.md` — reachability matrix, payload rules, Rhino-build landmines. **Read before payloads.**
- `docs/PROTOCOL.md` — full wire protocol (every command's params/reply).
- `docs/rhino_docs/INDEX.md` — offline mirror of the official Rhino.Python guides; grep the index first, then open the page.
- `examples/` — working end-to-end scripts.
