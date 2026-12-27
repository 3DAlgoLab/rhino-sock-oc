"""rhino-sock-skill — drive a live Rhino (CAD) over one TCP JSON socket.

A CAD agent skill (pi / Prime Agent). One self-contained script runs
inside Rhino (rhino_server.py); any host-side Python — this package,
stdlib only — drives it over the wire protocol defined in
docs/PROTOCOL.md. No MCP, no HTTP, no middle layer.

    from rhino_sock_skill import Rhino

    with Rhino("127.0.0.1", 9876) as r:
        r.ping()
        r.execute("result = 6 * 7")     # assign to `result` to return
        r.capture("viewport.jpg")
        r.run_command("_-ZoomExtents")

Prime Agent installs this skill into the kernel, where the module is
also directly callable (one-shot, JSON string in/out):

    import rhino_sock_skill as rsk
    await rsk("ping")
    await rsk("capture", path="/tmp/shot.jpg")
"""
import json
import os

from .protocol import (DEFAULT_HOST, DEFAULT_PORT, ProtocolError,
                       RhinoCommandError, RhinoSocket)
from .client import ExecuteResult, Rhino, to_rhino_path

__version__ = "0.2.0"

__all__ = [
    "Rhino", "ExecuteResult", "RhinoSocket",
    "RhinoCommandError", "ProtocolError", "to_rhino_path",
    "DEFAULT_HOST", "DEFAULT_PORT", "run", "__version__",
]

_COMMANDS = ("ping", "scene", "layers", "objects", "selected", "exec",
             "eval", "capture", "command", "open", "save")


def run(
    command: str = "ping",
    host: str = "127.0.0.1",
    port: int = 9876,
    code: str = "",
    path: str = "",
    layer: str = "",
    name: str = "",
    object_id: str = "",
    user_text: bool = False,
    limit: int = 0,
    max_size: int = 1400,
    grips: bool = False,
    echo: bool = False,
) -> str:
    """Drive a Rhino instance over the rhino-sock-skill socket (JSON out).

    command:
        ping | scene | layers | objects | selected | exec | eval |
        capture | command | open | save
    code: code string for eval; code string or payload file path for
        exec; the Rhino command-line string (e.g. "_-ZoomExtents") for
        command.
    path: output file for capture; .3dm to open for open; export target
        for save. Paths for open/save are Rhino-side paths (D:\\... —
        the client converts WSL /mnt/... paths automatically).
    """
    def fail(message):
        return json.dumps({"status": "error", "message": message})

    if command not in _COMMANDS:
        return fail("unknown command {0!r}; use one of: {1}".format(
            command, " ".join(_COMMANDS)))
    if command in ("eval", "command") and not code:
        return fail("command {0!r} needs code".format(command))
    if command == "exec" and not code:
        return fail("exec needs code (a code string or a payload file path)")
    if command == "capture" and not path:
        return fail("capture needs path (file to write the JPEG to)")
    if command in ("open", "save") and not path:
        return fail("command {0!r} needs path".format(command))
    if command == "exec" and os.path.isfile(code):
        with open(code) as f:
            code = f.read()

    client = None
    try:
        client = Rhino(host, port)
        client.connect()
        if command == "ping":
            out = client.ping()
        elif command == "scene":
            out = client.scene_info()
        elif command == "layers":
            layers = client.layers()
            out = {"count": len(layers), "layers": layers}
        elif command == "objects":
            out = client.objects(layer=layer or None, name=name or None,
                                 object_id=object_id or None,
                                 user_text=user_text, limit=limit)
        elif command == "selected":
            out = client.selected(include_grips=grips)
        elif command in ("eval", "exec"):
            res = client.execute(code)
            out = {"ok": res.ok, "result": res.result,
                   "printed_output": res.printed_output}
            if not res.ok:
                out["message"] = res.message
        elif command == "capture":
            client.capture(max_size=max_size, path=path)
            out = {"status": "success", "saved": path}
        elif command == "command":
            out = client.run_command(code, echo=echo)
        elif command == "open":
            out = client.open_document(path)
        else:  # save
            out = client.save_document(path)
    except Exception as e:
        return fail(str(e))
    finally:
        if client is not None:
            try:
                client.close()
            except Exception:
                pass
    return json.dumps(out, indent=2)
