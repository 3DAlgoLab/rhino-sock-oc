# rhino-sock-oc — Rhino control for OpenCode

One TCP socket. Full control of the Rhino app. **No MCP, no HTTP, no
Python subprocess.**

`rhino-sock-oc` is the OpenCode counterpart of
[3DAlgoLab/rhino-sock-skill](https://github.com/3DAlgoLab/rhino-sock-skill)
(the pi / Prime Agent capability package). It registers the `rhino` tool
namespace in OpenCode and speaks the same wire protocol directly in
TypeScript — one JSON command per message over a persistent TCP
connection to `rhino_server.py` running inside Rhino (Rhino 7 /
IronPython 2.7, default bind `0.0.0.0:9876`).

```
  OpenCode agent                 Rhino 7 (Windows)
┌─────────────────────┐   TCP JSON   ┌──────────────────────────────┐
│ rhino_* tools       │◄────────────►│  rhino_server.py (IronPython) │
│ (TypeScript, net)   │  0.0.0.0:9876 │  inside the Python editor    │
└─────────────────────┘              └──────────────────────────────┘
```

## Tools

| Tool | What it does |
|---|---|
| `rhino_ping` | liveness + Rhino/Python versions |
| `rhino_scene` | document path, units, object/layer counts |
| `rhino_layers` | all layers with counts/flags |
| `rhino_objects` | objects with bbox + user text; glob filters on layer/name |
| `rhino_selected` | what's selected in the viewport |
| `rhino_eval` | run an IronPython code string (unbounded control) |
| `rhino_exec` | run an IronPython payload from a file or inline code |
| `rhino_capture` | active viewport as JPEG, written to a host path |
| `rhino_command` | drive the Rhino command line (`_-ZoomExtents`) |
| `rhino_open` / `rhino_save` | open / export .3dm files |

Every tool returns JSON text — the same shapes as the Python CLI's
stdout — and reports failures as JSON error objects (with a start-up
hint on connection refusal) instead of throwing.

## Install

Globally, from the published package:

```jsonc
// ~/.config/opencode/opencode.jsonc
{
  "plugins": ["github:3DAlgoLab/rhino-sock-oc"]
}
```

Or from a local checkout (development):

```jsonc
{
  "plugins": ["file:///D:/dev_repo/rhino-sock-oc"]
}
```

Default host/port can be set per installation:

```jsonc
{
  "plugins": [
    {
      "package": "github:3DAlgoLab/rhino-sock-oc",
      "options": { "host": "127.0.0.1", "port": 9876 }
    }
  ]
}
```

…or with `RHINO_SOCK_HOST` / `RHINO_SOCK_PORT` environment variables.
Individual tool calls can override `host`/`port` per call.

## The skill

The agent-facing guidance ships **inside the plugin** (`skill/` in
this repo): the payload rules, the wire protocol (`docs/PROTOCOL.md`),
the Rhino-build landmines (`AGENTS.md`), working examples, and the
offline Rhino.Python doc mirror. On setup the plugin registers the
skill with OpenCode via `ctx.skill.transform` — installing the plugin
installs the skill automatically. If a skill with the same ID is
already available (e.g. a manual skills-directory install), the
plugin leaves it alone.

The bundled `SKILL.md` is adapted for OpenCode (tools-first; the
Python CLI is the fallback), while `AGENTS.md`, `docs/`, and
`examples/` are shared verbatim with the pi package.

## Quickstart

1. **Start the server inside Rhino.** Tools → Python Editor → Open →
   select `rhino_server.py` → Run. You should see
   `rhino-sock-skill server started on 0.0.0.0:9876` in the command
   line.
2. **Ask OpenCode** to `rhino_ping` — or use the tools directly.

## Development

```bash
npm install
bun test          # mock-server tests, no Rhino needed
npm run typecheck
```

Layout:

```
src/index.ts    Plugin entry (registers the rhino namespace + the skill)
src/tools.ts    One tool per rhino-sock-skill command
src/client.ts   Wire-protocol client (net, no framing)
skill/          Bundled companion skill (auto-registered on setup)
test/           Mock-server tests for the client, tools, and skill
```

## License

MIT — see `LICENSE`. Built on the wire protocol and server of
[3DAlgoLab/rhino-sock-skill](https://github.com/3DAlgoLab/rhino-sock-skill).
