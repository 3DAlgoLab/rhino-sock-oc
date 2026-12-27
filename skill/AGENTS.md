# AGENTS.md — rhino-sock-skill working notes for agents

## This repo IS an agent skill — do not break the packaging contract

The repo root is a skill directory (installed by symlink into
`~/.pi/agent/skills/rhino-sock-skill` and
`~/.prime/agent/skills/rhino-sock-skill` on this machine;
`install/install.sh` does that, also `--project`/`--copy`). Constraints a
future edit must respect:

- `SKILL.md` at the root; frontmatter `name` must equal the directory
  name (`rhino-sock-skill`) or Prime Agent rejects it.
- `pyproject.toml` at the root marks the skill as **Python-backed** for
  Prime Agent. Its detection contract: import name = skill name with
  hyphens→underscores, and `src/<import_name>/__init__.py` must exist.
  So the package lives in `src/rhino_sock_skill/` (src layout, hatchling
  wheel config) — do NOT move it back to a flat top-level dir or switch
  build backends without re-checking this.
- `package.json` at the root is the **pi capability-package manifest**
  (this is what makes `pi package install git:github.com/3DAlgoLab/
  rhino-sock-skill` work). `pi.skills: ["./"]` points at the REPO ROOT:
  the installer's skill scanner treats any directory containing
  `SKILL.md` as a skill root, so the root layout is what makes the
  one-liner installable. Keep the two in sync — if the skill ever moves
  (e.g. to `skills/rhino-sock-skill/`), update the manifest entry too.
  Git installs also run `npm install --omit=dev` in the checkout when
  `package.json` is present; keep the dependency list empty.
- `src/rhino_sock_skill/__init__.py` defines `run(...)`: that is the
  kernel one-shot API (`await rhino_sock_skill("ping")`) AND the source
  of the tyro console CLI (`rhino_sock_skill = "rlm.skill:cli"`). Keep
  `run()` sync-friendly, JSON-string-returning, and its docstring
  current — it is the CLI help.
- Second console script `rhino-sock-skill = rhino_sock_skill.__main__:
  main` is the human subcommand CLI; global flags (`--host/--port`) go
  BEFORE the subcommand (argparse).
- Prime Agent editable-installs the package into its kernel venv at
  session start (keyed on a `pyproject.toml` hash). Client edits need
  only a new kernel session; `pyproject.toml` edits trigger a reinstall.
- On WSL the repo sits on `/mnt/d` (drvfs): the editable install is pure
  `.pth`-based (no compilation) and works fine.

## Reaching Rhino: talk to the socket directly, from any OS

**Rule: when driving or verifying Rhino — from native Windows, WSL, or
any other host — connect straight to the Rhino-side socket server
(`rhino_server.py`). There is no other layer.** It is just TCP JSON to
wherever the server is bound (default `0.0.0.0:9876` on the Rhino
machine).

Why:
- The stack is exactly two parts: the host-side client (`src/rhino_sock_skill/`,
  stdlib only) and the Rhino-side server (`rhino_server.py`,
  IronPython 2.7 inside the Python editor). No MCP, no HTTP.
- The direct-socket method is OS-agnostic, simpler than any middle
  layer, and fully observable: every command lands in the Rhino-side
  log.

Reachability by client OS (what varies is *reachability of the bind
address*, not the method). Verified state of this machine:
- **Native Windows (same machine as Rhino)**: `127.0.0.1:9876` works
  as-is — zero friction, the canonical case.
- **WSL, mirrored networking**: `127.0.0.1:9876` reaches Rhino on
  Windows (loopback shared). Verified 2026-08-29.
- **WSL, NAT mode** (this machine as of 2026-08-30 — check with
  `ip -brief addr`; NAT = eth0 on a 172.x/20 HNS vswitch, mirrored =
  LAN 192.168.x.x): `127.0.0.1:9876` will NOT reach Windows. Symptom:
  connection refused. Because the server now binds `0.0.0.0`, WSL
  reaches it at the **HNS gateway IP** (`ip route show default` →
  the `via` address, e.g. `172.22.160.1:9876`). If that times out
  (Windows firewall), fall back to running the client as a
  **Windows-side process** — from WSL:
  `powershell.exe -Command "cd D:\dev\rhino-sock-skill; .venv\Scripts\python.exe -m rhino_sock_skill <cmd>"`
  (or the system python on PATH). Same machine as Rhino, so
  `127.0.0.1` works there.
- **Other machines on the LAN**: works by default now (server binds
  `0.0.0.0`) — which is also why you should not run this on an
  untrusted network (any client can drive Rhino).

## The wire protocol (full spec: `docs/PROTOCOL.md`)

- One TCP connection to the server (default port 9876).
- Send one command as raw UTF-8 JSON: `{"type": "<command>", "params": {...}}`.
- Reply is a single JSON object, no framing: `{"status": "success", ...}` or
  `{"status": "error", "message": "..."}`.
- The server keeps the connection open — **do not wait for EOF**;
  accumulate `recv` chunks and `json.JSONDecoder().raw_decode` the
  first complete object out of the stream.
- One command at a time: commands run on Rhino's main thread.
- Commands: `ping`, `scene_info`, `layers`, `objects`, `selected`,
  `execute_code` (params `{"code": str}`), `capture_viewport`
  (params `{"max_size": int}`), `open_document`, `save_document`,
  `run_command`.
- The `rhino_sock_skill` client package implements exactly this — prefer it
  over rewriting socket code: `python -m rhino_sock_skill <cmd>` for the CLI,
  `from rhino_sock_skill import Rhino` for libraries.

## Code sent to `execute_code` (IronPython 2.7, Rhino 7)

- No f-strings, no walrus, no type hints, no modern syntax. Return
  values by assigning to `result`.
- The server's exec pattern: 3-arg `exec(code, globals().copy(), local_dict)`.
  Module-level `import X` / `def` in a payload bind only into
  `local_dict`, so function bodies cannot see them (their `__globals__`
  is the exec dict). **Wrap the whole payload in ONE function** (all
  names become closure locals) and put a single top-level
  `globals().update({...modules...})` first. Bonus: wrap in try/except
  and put `traceback.format_exc()` into `result` — instant error
  reporting. Py2 genexps at module level mis-resolve free vars; use
  plain loops.
- `rs` is pre-injected by the server's exec globals — do NOT
  `import RhinoScript` in payloads (no such module); just use `rs`.
  Also pre-injected: `sc`, `Rhino`, `System`, `json`, `time`,
  `base64`.
- Naming objects: set `ObjectAttributes.Name` in-payload. The old
  mandated `add_rhino_object_metadata` flow is **gone from this
  server** — in this build `rs.SetUserText(id, ...)` fails
  ("does not exist in ObjectTable") for objects just added via
  `doc.Objects.AddBrep`, and `doc.Objects` iteration yields `BrepObject`
  (no `SetUserText`).
- Verified payload patterns: `examples/voronoi_panel.py` (a full
  working build), `examples/create_sphere.py`.

## Gotchas hit the hard way (this Rhino 7 build)

- `rhinoscriptsyntax` has **no** `rs.Point` — pass `(x, y, z)` tuples
  to geometry functions (e.g. `rs.AddBox(corners)` with 8 corner
  tuples).
- Zoom with `rs.ZoomExtents()` or `rs.ZoomBoundingBox(minpt, maxpt)` —
  `sc.doc.Views.ActiveView.ZoomExtents()` fails: `'RhinoView' object
  has no attribute 'ZoomExtents'`. `rs` has `ZoomBoundingBox` (no
  `ZoomBox`); `rs.ViewDisplayMode(view, mode)` signature is
  (view, mode-string), e.g. `rs.ViewDisplayMode(None, "Shaded")`.
- This Rhino 7 ships a **modified `RhinoCommon.dll`** — verify the
  real API surface in `C:\Program Files\Rhino 7\System\RhinoCommon.xml`
  before coding. Missing vs stock (so far): `Rhino.Geometry.Tolerance`
  (boolean APIs take a plain `double`), `BrepExtrusion`,
  `Box.ToBrep()`, `Curve.CreateJoinCurves`, `LayerTable.FindByName`,
  and this XML doc has no `File3dmIO`/`DocumentTable` entries (use
  `Rhino.RhinoDoc.Open(path, ref wasOpen)`, `.Save()`, `.SaveAs(path)`,
  `.Path` — all present and verified). `Vector3d` has `Unitize()`, no
  `Normalize()`. To extrude a planar outline: `rg.PolyCurve` +
  `Append`, then `rg.Extrusion.Create(profile, height, True).ToBrep(False)`,
  reposition with `Brep.Translate`.
- `LayerTable.FindName(str)` returns a `Layer` or `None` (NOT an int
  index); `CurrentLayer` / `CurrentLayerIndex` are read-only from
  IronPython. A fresh template doc starts with **no current layer
  set**, so `rs.CurrentLayer()` fails with "Could not find Layer with
  ID 00000000-...". (The old server's capture handler died on this —
  the new `capture_viewport` command does not touch the current layer
  at all.) If a payload needs a capture, do it in-payload:
  `doc.Views.ActiveView.CaptureToBitmap()` + `System.Drawing` JPEG save
  (pattern in `examples/voronoi_panel.py`).
- Boolean chaining: successive `Brep.CreateBooleanDifference` calls
  where each result feeds the next fail ~45% of the time on mm-scale
  solids (fresh differences from the original solid succeed 100%).
  Instead: `CreateBooleanUnion` the cutters into one solid first, then
  ONE difference per cell. Tolerance escalation (0.001 → 1.0) did NOT
  fix it — it was the chaining, not tolerance.
- **Coplanar-face boolean unions corrupt the kernel**: unioning solids
  that share an entire face plane (e.g. stacked z-bands meeting at
  z=-1) returns a "valid" brep with destroyed geometry (lost interior,
  wrong bbox). Always give boolean pieces a small VOLUMETRIC overlap
  (2e-2 mm worked) instead of exact face adjacency.

## Edge fillets: why they're built by construction, not CreateFilletEdges

- `Brep.CreateFilletEdges` exists here, but on the 798-edge web it is
  unusable: batches >~200 edges FAIL, and per-edge fillets (798 calls)
  freeze Rhino for 55+ min with no cancel in the socket protocol. Do
  not retry that path.
- The 1 mm rolled edge in `examples/voronoi_panel.py` is made by
  BOOLEANS: a 2-step staircase approximation of the 1 mm quarter circle
  (insets 0.5 / 1.0, split at 86.6% of the 1 mm band). Each step's
  void = the union of all Voronoi wall half-space boxes at offset
  WEB+r plus the r-mm ring inside the outer stadium edge; the
  staircase void is subtracted from the web in ONE difference (bands
  overlap 0.02 mm — see coplanar-union gotcha). Rim frame the same
  way. Full rebuild ≈ 8 min, zero boolean failures.
- Deviation from the true arc: the outer 0.134 mm band is inset the
  full 1 mm (a visible 0.5 mm step under the top face); inner 0.866 mm
  band inset 0.5. More steps (e.g. 0.25/0.5/0.75/1.0) = smoother,
  +~4 min per added wall-union.

## Rhino Python documentation (local mirror)

- `docs/rhino_docs/` — offline mirror of the official Rhino.Python
  guides (74 pages). **`INDEX.md`** = human-readable index,
  **`INDEX.json`** = machine-readable.
- `rhinopython/7/` = "Rhino.Python Version 7 Guides" — **matches this
  project's Rhino 7 / IronPython 2.7 stack. Prefer these.** Top-level
  pages = current guides (Rhino 5→8+, includes Python 3 / Rhino 8).
- Grep the index first (`grep -i <topic> docs/rhino_docs/INDEX.md`),
  then open the page or grep the bodies.

## Evidence first: the Rhino-side log

- Every command received and response sent is logged to
  `%LOCALAPPDATA%\rhino-sock-skill\logs\rhino_sock_skill.log` (Windows user
  that runs Rhino) — from WSL:
  `/mnt/c/Users/<user>/AppData/Local/rhino-sock-skill/logs/rhino_sock_skill.log`.
  Check it to confirm what Rhino actually saw before assuming a
  client-side bug.
- Log the same way when debugging: `Received command: {...}` lines
  include the full payload, and `Code execution completed. Result: ...`
  lines the reply.

## Server lifecycle (editor helpers)

- `rhino_server.py` auto-starts on run and exposes `start_server()` /
  `stop_server()` in the Python editor namespace.
- **Live instance on this machine (as of 2026-08-31):** still the
  pre-rename code — wire-compatible, so everything works — but it logs
  to the old pre-rename log path under `%LOCALAPPDATA%` (not the
  current one). Re-run `rhino_server.py` (or
  `python scripts/load_server.py`) to bring the current build up;
  `RHINO_SOCK_PORT` changes the port. Verify with `python -m
  rhino_sock_skill --host 172.22.160.1 ping` from WSL.
- The bind is per-process: a second `run` of the script (or a second
  server) fails the bind if the old thread still holds the port. Stop
  the old one first (`stop_server()` in the tab that started it) — or
  run a second instance on another port by typing
  `RHINO_SOCK_PORT = 9877` in the editor before running the file.

## Landmines found live 2026-08-30 (evidence-verified, this Rhino 7.38.24338 build)

- **`RhinoDoc.OpenFile(path)` FREEZES Rhino's main thread.** Window stays
  "Responding" (it pumps internally) but Idle callbacks never fire again,
  so every server command hangs and the socket servers go dark until a
  full Rhino restart. Do NOT call it. Use `RhinoDoc.Open(path, refBool)`
  (ref idiom below) — verified to open and switch documents without
  hanging.
- **Document save pipeline is broken: everything no-ops silently.**
  `Document.SaveAs(str)`, `Document.SaveAs(str,int)`, `Document.Save()`,
  `Document.WriteFile`, `Document.Write3dmFile` and even the
  `_-FileSave` command complete without writing a file, without
  exception, without setting `doc.Path`. Cause: the modified
  RhinoCommon ships no `File3dmIO`. Plain .NET `File.WriteAllText` to the
  same directory works fine, so it is the save subsystem, not the disk.
  **Working save = manual `Rhino.FileIO.File3dm` export** (importable,
  `File3dm.Write(path, 7)` verified, ~174 KB for the test sphere):
  iterate `doc.Objects`, dispatch by TRYING the typed adders
  `Objects.AddBrep/Surface/Curve/Mesh/Point(geo, attrs)` in that order
  and catching the type-mismatch exception — see `rhino_server.py
  _save_document` for the full pattern. Layers are not exported
  (objects land on the file's default layer).
- **`GeometryBase.IsSameType` and `*.Cast()` are MISSING** from this
  build (the try-chain above is the workaround; `geo.GetType().Name`
  still works for reporting).
- **IronPython ref-bool**: `RhinoDoc.Open(path, False)` fails with
  "expected StrongBox[bool], got bool", and passing `System.Boolean()`
  fails the same way. The planned idiom is a `StrongBox` instance:
  `from System import StrongBox, Boolean; sb = StrongBox[Boolean]();
  doc = RhinoDoc.Open(path, sb); was_already_open = bool(sb.Value)`
  (UNVERIFIED as of 2026-08-30 — test it first after the next Rhino
  restart; last-resort alternative is `RhinoApp.RunScript(
  "_-FileOpen " + path + " _Enter", False)`).
- **`RhinoApp.RunScript` return value is unreliable**: `_FileNew` and
  `_-Close` executed fine while returning `False`. Judge success by
  observable state (object counts, active document path), never by the
  return bool.
- **`DocumentTable` is missing**; there is no `RhinoDoc.New()`.
  Disposable documents: `RhinoApp.RunScript("_-FileNew", False)`, then
  `_-Close`. Rhino refuses to close the LAST open document
  (`_-Close` is a silent no-op there) — a useful safety net.
- **`ObjectTable` is not subscriptable** (`doc.Objects[i]` raises
  "'ObjectTable' object is not subscriptable"). Iterate
  `for obj in doc.Objects` and filter.
- **Zombie listeners**: `socket.close()` from the main thread while the
  accept thread is blocked in `accept()` does not reliably destroy the
  listener in this IronPython/.NET combo. A stopped server can leave a
  ghost LISTENING entry that hijacks `127.0.0.1:9876` (the specific
  address beats the `0.0.0.0` wildcard of the new instance), while
  non-loopback clients (WSL via the HNS IP) reach the real server fine.
  Only a Rhino restart clears it. Until then: Windows-side clients
  should use the HNS gateway IP or the LAN IP instead of 127.0.0.1.
- **Hot-loading the server into a live Rhino**: `scripts/load_server.py`
  (host-side; runs from WSL or Windows) execs `rhino_server.py` into the
  editor's REAL globals — reached via `log_message.__globals__`, because
  the server's `execute_code` runs payloads in a COPY of its globals
  (names bound in the copy die with the payload). Default mode replaces
  the instance on `--port`; `--shadow-port N` starts a second instance
  without touching the live one.
- **execute_code payload scoping**: `result = ...` must be assigned at
  PAYLOAD TOP LEVEL (e.g. `def f(): ...; result = f()`). The server
  execs with 3-arg exec; `result` assigned inside a function body never
  reaches the reply (you just get "Code executed successfully").
  `RhinoApp` is not pre-injected — `from Rhino import RhinoApp` inside
  the payload.
- **Path namespaces**: `save_document`/`open_document` take paths
  visible to the Rhino-side process. A WSL client must send `D:\...`,
  never `/mnt/d/...` (server-side `os.path.exists` simply fails, and a
  SaveAs to a nonexistent directory is one of the silent no-ops above).
  The client's `to_rhino_path()` does the WSL→Windows conversion;
  `capture` writes happen client-side (host path stays as-is).

## Publishing & verification (2026-08-31)

- **Public repo:** `https://github.com/3DAlgoLab/rhino-sock-skill`
  (account `3DAlgoLab`, the only GitHub credential on this machine, held
  by Windows Git Credential Manager — it works from WSL git via the
  global `credential.helper`). `origin` = plain HTTPS URL. Token
  hygiene: never write tokens into the repo, `.git/config`, or history;
  one-shot pushes use `https://x-access-token:$TOK@github.com/...`.
- **Offline verification (no Rhino needed):**
  `python3 -m unittest discover -s tests` (11 tests; the test file
  self-inserts `src/` into sys.path, so no install is required).
- **Packaging check:** `uv build --wheel` + editable install into a
  scratch venv mirrors exactly what the Prime Agent kernel does.
- **Live check:** server on `172.22.160.1:9876` (HNS gateway; see
  reachability matrix) — `ping`/`scene`/`eval`/`capture` are safe smoke
  commands; avoid `command` subcommands that mutate the user's viewport.
- **Content note:** `docs/rhino_docs/` mirrors the public repo
  `mcneel/developer.rhino3d.com` (no explicit license; source credited
  in `INDEX.md`). If a licensing concern is raised, that directory is
  the part to strip.
