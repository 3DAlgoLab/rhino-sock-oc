# rhino-sock-skill — a CAD agent skill for Rhino

One TCP socket. Full control of the Rhino app. **No MCP, no HTTP, no
middle layer.**

`rhino-sock-skill` is the lean control plane for driving Rhino (v7+,
verified on Rhino 7 / IronPython 2.7) from scripts and coding agents.
A single self-contained script runs inside Rhino and listens on a
socket; any host-side Python — or any other language — talks to it
with plain TCP JSON. That socket *is* the interface: simpler than MCP,
fully observable (every command lands in the Rhino-side log), and
usable from Windows, WSL, or any other host that can reach the port.

It is packaged as an [Agent Skills](https://agentskills.io) skill:
drop it (or a symlink) into a coding agent's skills directory and the
agent gets the whole control plane, the wire protocol, the payload
rules, and an offline Rhino.Python doc mirror.

```
 agent / script / CLI              Rhino 7 (Windows)
┌─────────────────────┐   TCP JSON   ┌──────────────────────────────┐
│ rhino_sock_skill    │◄────────────►│  rhino_server.py (IronPython) │
│ client (stdlib)     │  0.0.0.0:9876 │  inside the Python editor    │
└─────────────────────┘              └──────────────────────────────┘
```

## What you can do

| Command | What it does |
|---|---|
| `ping` | liveness + Rhino/Python versions |
| `scene_info` | document path, units, object count, layer summary |
| `layers` | all layers with counts/flags |
| `objects` | objects with bbox + user text; glob filters on layer/name |
| `selected` | what's selected in the viewport |
| `execute_code` | run IronPython inside Rhino — **unbounded control** (any RhinoCommon API) |
| `capture_viewport` | active viewport as JPEG (base64) |
| `open_document` / `save_document` | document management |
| `run_command` | drive the Rhino command line (`_-Sphere _Radius=50 _Enter`) |

Anything the Rhino API can do, an `execute_code` payload can do. The
`examples/` folder shows the full range, up to an 8-minute 70-cell
Voronoi web panel built entirely through the socket.

## Requirements

- Rhino 7+ with its embedded Python (IronPython 2.7 on Rhino 7)
- Python 3.10+ on the client host — **zero dependencies** (stdlib only)

## Install as an agent skill

This is a standard [Agent Skills](https://agentskills.io) skill: one
directory with `SKILL.md` at the root. Put that directory into your
agent's skills folder — pick whichever route fits your setup
(verified with **pi** and **Prime Agent**).

### General way: any agent that reads `SKILL.md`

```bash
ln -s /path/to/rhino-sock-skill <agent-skills-dir>/rhino-sock-skill
```

| Agent | Global (user) skills dir | Project-level dir |
|---|---|---|
| pi | `~/.pi/agent/skills/` | `.pi/skills/` |
| Prime Agent | `~/.prime/agent/skills/` | `.prime/agent/skills/` |
| Claude Code | `~/.claude/skills/` | `.claude/skills/` |

(Any other agent: use its documented skills directory.)

Use `cp -r /path/to/rhino-sock-skill <agent-skills-dir>/` instead of
`ln -s` if the loader does not follow symlinks; symlinks are nicer for
development because repo edits apply immediately. Two rules either
way:

- The **directory name must be `rhino-sock-skill`** — it has to match
  the `name` in `SKILL.md`'s frontmatter (Prime Agent rejects a
  mismatch).
- `SKILL.md` must sit at the **root** of that directory, so point at
  this repo root, not a subdirectory.

How the agents use it once installed:

- **Prime Agent** additionally detects the `pyproject.toml` and
  installs the `rhino_sock_skill` package editable into its kernel
  venv at session start, so the agent can `import rhino_sock_skill`
  (or call it: `await rhino_sock_skill("ping")`) directly from the
  IPython kernel. Every install route above satisfies that contract —
  the installed directory carries the identical `pyproject.toml` +
  `src/` layout.
- **pi** (and other markdown-only agents) follow `SKILL.md` and shell
  out to `python -m rhino_sock_skill ...`.

### One-liner for pi: capability package

```bash
pi install git:github.com/3DAlgoLab/rhino-sock-skill
pi install /path/to/rhino-sock-skill        # or a local clone
pi remove git:github.com/3DAlgoLab/rhino-sock-skill

# for prime-agent
prime-agent package install git:github.com/3DAlgoLab/rhino-sock-skill
```

The repo doubles as a pi capability package: `pi install`
clones git sources into `~/.pi/agent/git/...`, and the root
`package.json` (`pi.skills: ["./"]`) registers the skill from the
repo root itself.

### install.sh: pi + Prime Agent convenience

```bash
./install/install.sh                # auto-detects pi + prime-agent, symlinks globally
./install/install.sh prime-agent    # one target at a time
./install/install.sh pi
./install/install.sh --copy         # copy instead of symlink
./install/install.sh --project      # install into .pi/skills / .prime/agent/skills of $PWD
```

## Quickstart

1. **Start the server inside Rhino.**
   Tools → Python Editor → Open → select `rhino_server.py` → Run.
   You should see `rhino-sock-skill server started on 0.0.0.0:9876`
   in the Rhino command line. Stop it later with `stop_server()` in
   the editor.

2. **Talk to it** from any host that can reach that port:

   ```bash
   python -m rhino_sock_skill ping
   python -m rhino_sock_skill scene
   python -m rhino_sock_skill objects --layer "Voronoi"
   python -m rhino_sock_skill eval "result = 6 * 7"
   python -m rhino_sock_skill exec payload.py
   python -m rhino_sock_skill capture shot.jpg
   ```

   (Run from this directory, or `pip install .` / `pip install -e .`
   first to get the `rhino-sock-skill` console command.)

   Or use the client as a library:

   ```python
   from rhino_sock_skill import Rhino

   with Rhino("127.0.0.1", 9876) as r:
       r.ping()
       r.execute("result = 1 + 1")     # assign to `result` to return
       r.capture("viewport.jpg")
       r.run_command("_-ZoomExtents")
   ```

## Repository layout

```
SKILL.md                  Agent-skill entry point (read this first, agent)
rhino_server.py           Rhino side: the socket server (IronPython 2.7)
src/rhino_sock_skill/     Host side: client package + CLI (stdlib only)
install/install.sh        Installer for pi / Prime Agent skill directories
examples/                 Working payloads: sphere, scene query, voronoi panel
docs/PROTOCOL.md          The wire protocol (the whole contract)
docs/rhino_docs/          Offline mirror of the official Rhino.Python guides
AGENTS.md                 Working guide + landmines for agents driving Rhino
tests/                    Offline client tests (mock server, no Rhino needed)
```

## Design notes

- **The socket is the API.** The MCP wrapper that inspired this
  project added value only for LLM clients that speak MCP; everything
  else just needed TCP. `rhino-sock-skill` drops the middle layer
  entirely.
- **One command at a time.** Commands run on Rhino's main thread, so
  the protocol is request/response on a persistent connection.
- **Observability.** Every command and reply is logged to
  `%LOCALAPPDATA%\rhino-sock-skill\logs\rhino_sock_skill.log`
  (Windows) — check it to see what Rhino actually saw before
  debugging a client.
- **The payload rules are the hard part** on this Rhino build
  (modified RhinoCommon, exec-scope quirks, boolean failures). They
  are all documented in `AGENTS.md` — read it before writing
  `execute_code` payloads.

## History

The project started as a direct-socket control plane (v0.1.0) and was
repackaged as an agent skill in v0.2.0. Extended from
[3DAlgoLab/rhino_mcp](https://github.com/3DAlgoLab/rhino_mcp) (fork of
[reer-ide/rhino_mcp](https://github.com/reer-ide/rhino_mcp)), which
kept the MCP stdio/SSE layers for Claude-Desktop-style clients;
`rhino-sock-skill` strips everything except what matters: the socket,
the protocol, the Rhino-side server, the client, and the docs.
v0.2.1 documented first-run client setup in SKILL.md (pip install /
PYTHONPATH fallback) so fresh agents don't hit the src-layout wall.
