"""Rhino — high-level client for a Rhino instance running
rhino_server.py (rhino-sock-skill).

Pure standard library. No MCP, no HTTP, no middle layer: just TCP JSON
to wherever the Rhino-side server is bound.

    from rhino_sock_skill import Rhino

    r = Rhino()                            # 127.0.0.1:9876
    r.ping()
    info = r.scene_info()
    r.execute("result = 40 + 2")
    r.capture("shot.jpg")
"""
import base64
import os

from .protocol import (DEFAULT_HOST, DEFAULT_PORT, ProtocolError,
                       RhinoCommandError, RhinoSocket)

__all__ = [
    "Rhino", "ExecuteResult", "RhinoCommandError",
    "ProtocolError", "to_rhino_path",
    "DEFAULT_HOST", "DEFAULT_PORT",
]


class ExecuteResult:
    """Outcome of an execute_code call."""

    def __init__(self, reply):
        self.ok = reply.get("status") == "success"
        self.result = reply.get("result", "")
        self.printed_output = reply.get("printed_output", [])
        self.message = reply.get("message", "")

    def __repr__(self):
        state = "ok" if self.ok else "error: {0}".format(self.message)
        return "ExecuteResult({0}, result={1!r})".format(state, self.result)


def to_rhino_path(path):
    """Convert a path on THIS host to the path the Rhino-side process sees.

    The client may run on a different OS than Rhino. On a WSL2 host,
    /mnt/d/... maps to D:\\... on Windows. Used for every path that the
    Rhino-side process must open (save_document, open_document). Paths
    for LOCAL file writes (e.g. capture) stay in host form. On the same
    OS the path is returned unchanged.
    """
    if os.name == "posix" and isinstance(path, str) and path.startswith("/mnt/"):
        parts = path.split("/")
        # parts: ['', 'mnt', 'd', ...rest]
        if len(parts) >= 4 and len(parts[2]) == 1:
            drive = parts[2].upper()
            rest = parts[3:]
            return drive + ":" + chr(92) + chr(92).join(rest)
    return path


class Rhino:
    """Full-control facade over the rhino-sock-skill wire protocol.

    The connection is created lazily on the first command and reused for
    all subsequent commands (the server keeps it open).

    Works as a context manager:

        with Rhino() as r:
            r.run_command("_-ZoomExtents")
    """

    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT,
                 timeout=120.0, connect_timeout=10.0):
        self._sock = RhinoSocket(host, port, timeout, connect_timeout)
        self.host = host
        self.port = port

    # -- lifecycle --
    @property
    def connected(self):
        return self._sock._sock is not None

    def connect(self):
        self._sock.connect()
        return self

    def close(self):
        self._sock.close()

    def __enter__(self):
        return self.connect()

    def __exit__(self, *exc):
        self.close()

    # -- low level --
    def raw(self, command, params=None):
        """Send any command, return the reply dict unmodified."""
        return self._sock.send(command, params)

    def _require(self, command, params=None):
        """Send a command and raise RhinoCommandError unless success."""
        reply = self._sock.send(command, params)
        if reply.get("status") != "success":
            raise RhinoCommandError(command, reply)
        return reply

    # -- commands --
    def ping(self):
        """Liveness check. Returns rhino_version, python, time."""
        return self._require("ping")

    def scene_info(self):
        """Document path, unit system, object count, per-layer summary."""
        return self._require("scene_info")

    def layers(self):
        """All layers with object counts and flags."""
        return self._require("layers")["layers"]

    def objects(self, layer=None, name=None, object_id=None,
                user_text=False, limit=0):
        """Object list with bbox; glob filters on layer/name.

        Returns {"count": n, "objects": [{id, name, type, layer, bbox}]}.
        """
        params = {"user_text": user_text, "limit": limit}
        if layer is not None:
            params["layer"] = layer
        if name is not None:
            params["name"] = name
        if object_id is not None:
            params["id"] = str(object_id)
        return self._require("objects", params)

    def selected(self, include_grips=False):
        """Objects currently selected in the viewport."""
        return self._require("selected", {"include_grips": include_grips})

    def execute(self, code):
        """Run IronPython code inside Rhino (see docs for payload rules).

        The payload runs with rs, sc, Rhino, System, json, ... pre-
        injected and a capturing print(). Return a value by assigning
        to `result`. Never raises for code-level failures: inspect
        ExecuteResult.ok / .message / .printed_output.
        """
        reply = self._sock.send("execute_code", {"code": code})
        return ExecuteResult(reply)

    def capture(self, max_size=1400, path=None):
        """Capture the active viewport as JPEG.

        With path: writes the file and returns the path.
        Without path: returns the JPEG bytes.
        """
        reply = self._require("capture_viewport", {"max_size": max_size})
        data = base64.b64decode(reply["data"])
        if path:
            d = os.path.dirname(os.path.abspath(path))
            if d and not os.path.isdir(d):
                os.makedirs(d)
            with open(path, "wb") as f:
                f.write(data)
            return path
        return data

    def open_document(self, path):
        """Open a .3dm file; it becomes the active document.

        Other open documents are untouched (RhinoDoc.Open semantics).
        """
        return self._require("open_document", {"path": path})

    def save_document(self, path):
        """Export the active document to a .3dm file.

        `path` is required: it must be a path visible to the Rhino-side
        process (on Windows: D:\\... — never a /mnt/... WSL path). The
        in-memory document is left untouched (no path assigned).
        Returns {path, objects_exported, objects_skipped, bytes}.
        """
        if not path:
            raise ValueError("save_document requires a target path "
                             "(visible from the Rhino-side host)")
        return self._require("save_document", {"path": path})

    def run_command(self, command, echo=False):
        """Drive the Rhino command line (e.g. "_-Sphere _Radius=50 _Enter").

        The command must be fully scriptable; anything that waits for
        interactive GUI input will hang Rhino.
        """
        return self._require("run_command",
                             {"command": command, "echo": echo})
