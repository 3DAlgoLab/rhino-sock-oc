# rhino-sock-skill wire protocol

The entire contract between the Rhino-side server (`rhino_server.py`) and
any host-side client (`src/rhino_sock_skill/`, scripts, or any other language).

## Transport

- **TCP**, default `0.0.0.0:9876` on the Rhino machine (port override:
  set `RHINO_SOCK_PORT` in the Python editor before running the server).
- One command per message. **No framing, no length prefix, no
  keepalive.**
- The server **keeps the connection open** after each reply. A client
  may issue many commands over one connection (each request/response
  is self-delimited: you sent exactly one command, you receive exactly
  one reply).
- Commands execute on **Rhino's main thread** (via `RhinoApp.Idle`), so
  while a command runs, the server cannot accept the next one on any
  connection. Send one command, read its reply, send the next.

## Message format

Request — one raw UTF-8 JSON object:

```json
{"type": "<command>", "params": {}}
```

Reply — one raw UTF-8 JSON object, **no framing**, then the stream
stays open:

```json
{"status": "success", "...": "..."}
{"status": "error", "message": "..."}
```

### Reading a reply (client rule)

Because the connection is not closed after a reply, **never wait for
EOF**. Accumulate `recv` chunks and decode the first complete JSON
object out of the stream:

```python
buf = b""
dec = json.JSONDecoder()
while True:
    buf += sock.recv(65536)
    try:
        reply, _ = dec.raw_decode(buf.decode("utf-8", "replace"))
        break
    except ValueError:
        continue
```

## Commands

### `ping`
No params.
Reply: `{"status": "success", "pong": true, "rhino_version": "...", "python": "...", "time": "..."}`

### `scene_info`
No params.
Reply: `{"status", "document_path", "unit_system", "object_count", "layer_count", "layers": [{id, name, object_count, is_visible, is_locked}]}`

### `layers`
No params.
Reply: `{"status", "layers": [{id, name, object_count, is_visible, is_locked}]}`

### `objects`
Params (all optional):
| param | type | meaning |
|---|---|---|
| `layer` | str | glob filter on layer name (`"Vor*"`) |
| `name` | str | glob filter on object name |
| `id` | str | exact object id (GUID string) |
| `user_text` | bool | include user-text key/value pairs |
| `limit` | int | stop after N objects (0 = all) |

Reply: `{"status", "count", "objects": [{id, name, type, layer, bbox: [[min],[max]], user_text?}]}`

### `selected`
Params: `include_grips` (bool, default false).
Reply: `{"status", "count", "objects": [{id, name, type, layer}]}`

### `execute_code`
Params: `code` (str) — an **IronPython 2.7** payload (see AGENTS.md
for the payload rules of this Rhino build).

Execution environment:
- Runs via 3-arg `exec` with the server module's globals (so `rs`,
  `sc`, `Rhino`, `System`, `json`, `time`, `base64`, ... are
  **pre-injected** — do NOT `import RhinoScript`; just use `rs`).
- `print()` is captured and echoed to the Rhino command line.
- Return a value by assigning to **`result`**.

Reply: `{"status": "success"|"error", "result": "<str>", "printed_output": [str, ...]}`
(Code-level failures return `status: "error"` with the exception
message plus whatever was printed before the crash.)

### `capture_viewport`
Params: `max_size` (int, default 1400) — longest edge of the output.
Captures the active viewport. No current-layer requirement.
Reply: `{"status", "format": "jpeg", "width", "height", "data": "<base64 jpeg>"}`

### `open_document`
Params: `path` (str, absolute path to a `.3dm`).
Opens the file and makes it the active document.
**On Windows the previously active document is saved and closed first.**
Reply: `{"status", "path", "object_count"}`

### `save_document`
Params: `path` (str, optional — save in place if omitted).
Reply: `{"status", "path"}`

### `run_command`
Params: `command` (str), `echo` (bool, default false).
Drives the Rhino command line via `RhinoApp.RunScript`. The command
must be **fully scriptable** (pipable input). Commands that wait for
interactive GUI input will hang Rhino until the user intervenes.
Reply: `{"status", "command", "object_count"}`

## Command names vs. the old RhinoMCP server

| rhino-sock-skill | old rhino_mcp `rhino_script.py` |
|---|---|
| `ping` | — |
| `scene_info` | `get_rhino_scene_info` |
| `layers` | `get_rhino_layers` |
| `objects` | `get_rhino_objects_with_metadata` |
| `selected` | `get_rhino_selected_objects` |
| `execute_code` | `execute_code` (same) |
| `capture_viewport` | `capture_rhino_viewport` (fixed: no current-layer requirement, no annotation dots) |
| `open_document` / `save_document` | — |
| `run_command` | — |

The old `add_rhino_object_metadata` command is **gone**: in this
Rhino build the `rs.SetUserText` / object-identity flow is broken
(see AGENTS.md). Set names via `ObjectAttributes.Name` inside
`execute_code` payloads instead.
