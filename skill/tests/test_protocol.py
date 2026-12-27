"""Offline tests for the rhino-sock-skill client against a mock Rhino server.

Runs with zero dependencies:  python -m unittest discover -s tests
"""
import base64
import json
import socket
import threading
import unittest

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from rhino_sock_skill import Rhino, ExecuteResult, ProtocolError, RhinoCommandError  # noqa: E402


class MockRhinoServer:
    """Speaks the rhino-sock-skill protocol well enough to test the client:
    keeps the connection open, handles many commands per connection,
    echoes large payloads, and reports errors for unknown commands."""

    def __init__(self):
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(5)
        self.port = self.listener.getsockname()[1]
        self.commands_seen = []
        self._stop = False
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        while not self._stop:
            try:
                client, _ = self.listener.accept()
            except OSError:
                break
            threading.Thread(target=self._handle, args=(client,), daemon=True).start()

    def _handle(self, client):
        buf = b""
        dec = json.JSONDecoder()
        try:
            while not self._stop:
                chunk = client.recv(65536)
                if not chunk:
                    break
                buf += chunk
                while True:
                    try:
                        cmd, consumed = dec.raw_decode(buf.decode("utf-8"))
                    except ValueError:
                        break
                    buf = buf[consumed:]
                    self.commands_seen.append(cmd["type"])
                    reply = self._respond(cmd)
                    client.sendall(json.dumps(reply).encode("utf-8"))
        finally:
            try:
                client.close()
            except OSError:
                pass

    def _respond(self, cmd):
        t = cmd["type"]
        p = cmd.get("params", {})
        if t == "ping":
            return {"status": "success", "pong": True}
        if t == "scene_info":
            return {"status": "success", "object_count": 1, "layers": []}
        if t == "layers":
            return {"status": "success", "layers": [{"id": 0, "name": "0"}]}
        if t == "objects":
            return {"status": "success", "count": 0, "objects": []}
        if t == "selected":
            return {"status": "success", "count": 0, "objects": []}
        if t == "execute_code":
            code = p.get("code", "")
            if "boom" in code:
                return {"status": "error", "message": "Traceback: boom",
                        "printed_output": ["pre-crash line"]}
            if "big" in code:
                return {"status": "success", "result": "x" * 2_000_000,
                        "printed_output": []}
            return {"status": "success", "result": "ok:" + code.strip()[:40],
                    "printed_output": ["printed 1", "printed 2"]}
        if t == "capture_viewport":
            return {"status": "success", "format": "jpeg",
                    "width": 10, "height": 10,
                    "data": base64.b64encode(b"fakejpeg").decode("utf-8")}
        if t == "save_document":
            return {"status": "success", "path": "x.3dm"}
        return {"status": "error", "message": "Unknown command type: {0}".format(t)}

    def close(self):
        self._stop = True
        try:
            self.listener.close()
        except OSError:
            pass
        self.thread.join(timeout=2.0)


class TestProtocol(unittest.TestCase):
    def setUp(self):
        self.mock = MockRhinoServer()
        self.rhino = Rhino("127.0.0.1", self.mock.port)
        self.rhino.connect()

    def tearDown(self):
        self.rhino.close()
        self.mock.close()

    def test_ping(self):
        reply = self.rhino.ping()
        self.assertTrue(reply["pong"])

    def test_many_commands_one_connection(self):
        """The protocol keeps the connection open across commands."""
        fd1 = self.rhino._sock._sock.fileno()
        self.rhino.ping()
        self.rhino.ping()
        self.rhino.scene_info()
        self.rhino.layers()
        self.rhino.selected()
        # same socket object throughout: the connection was reused
        self.assertEqual(fd1, self.rhino._sock._sock.fileno())
        self.assertEqual(
            self.mock.commands_seen[-4:],
            ["ping", "scene_info", "layers", "selected"],
        )

    def test_execute_result(self):
        res = self.rhino.execute("result = 6*7")
        self.assertIsInstance(res, ExecuteResult)
        self.assertTrue(res.ok)
        self.assertEqual(res.printed_output, ["printed 1", "printed 2"])

    def test_execute_code_failure_does_not_raise(self):
        """Code-level failures surface via ExecuteResult, not exceptions."""
        res = self.rhino.execute("boom")
        self.assertFalse(res.ok)
        self.assertIn("boom", res.message)
        self.assertEqual(res.printed_output, ["pre-crash line"])
        # connection still usable afterwards
        self.assertTrue(self.rhino.ping()["pong"])

    def test_large_response_across_chunks(self):
        res = self.rhino.execute("big")
        self.assertTrue(res.ok)
        self.assertEqual(len(res.result), 2_000_000)

    def test_simple_command_error_raises(self):
        with self.assertRaises(RhinoCommandError):
            self.rhino._require("nope")

    def test_capture_returns_bytes(self):
        data = self.rhino.capture()
        self.assertEqual(data, b"fakejpeg")

    def test_capture_writes_file(self):
        import tempfile, os
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "shot.jpg")
            self.assertEqual(self.rhino.capture(path=out), out)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), b"fakejpeg")

    def test_save_document(self):
        reply = self.rhino.save_document("D:\\tmp\\x.3dm")
        self.assertEqual(reply["path"], "x.3dm")

    def test_save_document_requires_path(self):
        with self.assertRaises(ValueError):
            self.rhino.save_document("")

    def test_context_manager_closes(self):
        self.rhino.close()
        self.assertFalse(self.rhino.connected)


if __name__ == "__main__":
    unittest.main()
