"""Wire protocol for rhino-sock-skill (see docs/PROTOCOL.md).

One TCP connection. The client sends one command as raw UTF-8 JSON:

    {"type": "<command>", "params": {...}}

The server replies with a single JSON object and KEEPS THE CONNECTION
OPEN. Replies are not length-framed, so the client accumulates recv
chunks and decodes the first complete JSON object out of the stream.
"""
import json
import socket

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 9876


class ProtocolError(Exception):
    """Raised when the wire protocol misbehaves."""


class RhinoSocket:
    """A single TCP connection speaking the rhino-sock-skill protocol.

    Reusable: one connection can carry many commands (the server keeps
    it open after each reply).

        with RhinoSocket("127.0.0.1", 9876) as sock:
            print(sock.send("ping"))
            print(sock.send("layers"))
    """

    def __init__(self, host=DEFAULT_HOST, port=DEFAULT_PORT,
                 timeout=120.0, connect_timeout=10.0):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.connect_timeout = connect_timeout
        self._sock = None

    # -- lifecycle --
    def connect(self):
        if self._sock is None:
            self._sock = socket.create_connection((self.host, self.port),
                                                  timeout=self.connect_timeout)
        return self

    def close(self):
        if self._sock is not None:
            try:
                self._sock.close()
            finally:
                self._sock = None

    def __enter__(self):
        return self.connect()

    def __exit__(self, *exc):
        self.close()

    # -- request / response --
    def send(self, command, params=None, timeout=None):
        """Send one command, return the reply dict as-is.

        The reply always carries "status": "success" | "error". Check it
        (or use the Rhino facade, which raises RhinoCommandError
        for non-success replies on simple commands).
        """
        self.connect()
        sock = self._sock
        request = json.dumps({"type": command, "params": params or {}}).encode("utf-8")
        sock.sendall(request)
        sock.settimeout(timeout if timeout is not None else self.timeout)
        return self.read_reply(sock)

    @staticmethod
    def read_reply(sock):
        """Accumulate recv chunks until one complete JSON object is in
        the buffer, then decode it (the server does not close the
        connection, so never wait for EOF)."""
        buf = b""
        decoder = json.JSONDecoder()
        while True:
            chunk = sock.recv(65536)
            if not chunk:
                raise ProtocolError("connection closed before response")
            buf += chunk
            try:
                obj, _ = decoder.raw_decode(buf.decode("utf-8", "replace"))
                return obj
            except ValueError:
                continue


class RhinoCommandError(Exception):
    """The server replied with {"status": "error", ...}."""

    def __init__(self, command, reply):
        self.command = command
        self.reply = reply
        super(RhinoCommandError, self).__init__(
            "command {0!r} failed: {1}".format(
                command, reply.get("message", "unknown error")))
