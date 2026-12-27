'''Load (or hot-swap) rhino_server.py inside a running Rhino process.

Connects to an ALREADY-RUNNING server instance and asks it to exec the
server file into the editor's real global namespace:

  * default (replace): stops the instance answering on --port, then
    execs the file (it rebinds the same port). If the stop leaves a
    zombie listener (known IronPython/.NET quirk), the rebind can fail;
    in that case a Rhino restart is the clean fix.
  * --shadow-port N: leaves the running instance alone and starts a
    second instance on port N (zero risk to the live endpoint).

After loading, verifies the target answers ping (the ping command only
exists in this codebase, so a pong proves the new code is serving).

Usage:
    python scripts/load_server.py                        # replace on 9876
    python scripts/load_server.py --shadow-port 9877     # shadow instance
    python scripts/load_server.py --host 127.0.0.1 --port 9876

Default host is the WSL-HNS gateway IP because, while a zombie listener
from a previous server generation lingers, 127.0.0.1 traffic may be
hijacked on Windows. From WSL both 172.22.160.1 and 127.0.0.1 (mirrored
mode) work; from native Windows use the HNS IP or the LAN IP until the
zombie is cleared (Rhino restart).
'''
import argparse
import json
import os
import socket
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from rhino_sock_skill.client import to_rhino_path  # noqa: E402

DEFAULT_HOST = "172.22.160.1"  # WSL-HNS gateway (see module docstring)
DEFAULT_PORT = 9876

PAYLOAD_TEMPLATE = '''
import json

def f():
    real_globals = log_message.__globals__
    if "server" not in real_globals:
        return json.dumps({"error": "no server in real globals"})
    new_path = r"%s"
    with open(new_path) as fp:
        new_src = fp.read()
    compile(new_src, new_path, "exec")
%s    old_server = real_globals["server"]
%s    try:
        exec(new_src, real_globals)
        new_server = real_globals["server"]
        return json.dumps({"error": None,
                           "running": new_server.running,
                           "port": new_server.port,
                           "host": new_server.host,
                           "swapped": new_server is not old_server})
    except Exception:
        import traceback
        return json.dumps({"error": traceback.format_exc(),
                           "rolled_back": None})

result = f()
'''

def build_payload(server_file, shadow_port):
    port_line = ""
    if shadow_port:
        port_line = "    real_globals['RHINO_SOCK_PORT'] = %d\n" % shadow_port
    stop_line = "" if shadow_port else "    old_server.stop()\n"
    return PAYLOAD_TEMPLATE % (server_file, port_line, stop_line)

def send(sock, obj):
    sock.sendall(json.dumps(obj).encode("utf-8"))

def read_reply(sock):
    buf = b""
    dec = json.JSONDecoder()
    while True:
        chunk = sock.recv(65536)
        if not chunk:
            raise RuntimeError("connection closed before response")
        buf += chunk
        try:
            reply, _ = dec.raw_decode(buf.decode("utf-8", "replace"))
            return reply
        except ValueError:
            continue

def main():
    ap = argparse.ArgumentParser(description="hot-load rhino_server.py into Rhino")
    ap.add_argument("--host", default=DEFAULT_HOST)
    ap.add_argument("--port", type=int, default=DEFAULT_PORT,
                    help="port of the RUNNING instance to connect to")
    ap.add_argument("--server-file",
                    default=os.path.join(
                        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "rhino_server.py"))
    ap.add_argument("--shadow-port", type=int, default=0,
                    help="start a second instance on this port instead of "
                         "replacing the running one")
    args = ap.parse_args()

    server_file = os.path.abspath(args.server_file)
    if not os.path.exists(server_file):
        print("server file not found: %s" % server_file)
        return 2

    # The payload opens the file inside the Rhino-side process: convert
    # to the path that side sees (WSL /mnt/d/... -> D:\... etc.).
    rhino_side_file = to_rhino_path(server_file)
    if not rhino_side_file:
        print("cannot map %s to a Rhino-side path" % server_file)
        return 2
    payload = build_payload(rhino_side_file, args.shadow_port or None)
    if rhino_side_file != server_file:
        print("Rhino-side server file: %s" % rhino_side_file)

    s = socket.create_connection((args.host, args.port), timeout=10)
    s.settimeout(120)
    send(s, {"type": "execute_code", "params": {"code": payload}})
    reply = read_reply(s)
    s.close()
    if reply.get("status") != "success":
        print("LOAD FAILED:", reply.get("message"))
        sys.exit(1)
    info = json.loads(reply["result"])
    print("load result:", json.dumps(info))
    if info.get("error"):
        print("NEW INSTANCE FAILED TO START (running instance untouched "
              "in shadow mode):")
        print(info["error"])
        sys.exit(2)
    if not info.get("running"):
        print("instance not running after load")
        sys.exit(2)

    target_port = info["port"]
    ok = False
    for _ in range(10):
        try:
            s2 = socket.create_connection((args.host, target_port), timeout=5)
            s2.settimeout(15)
            send(s2, {"type": "ping", "params": {}})
            ping = read_reply(s2)
            s2.close()
            if ping.get("status") == "success":
                ok = True
                print("pong from %s:%d -- %s" % (
                    args.host, target_port, ping.get("rhino_version")))
                break
        except Exception:
            time.sleep(0.5)
    if not ok:
        print("verification failed: no pong on %s:%d" % (args.host, target_port))
        sys.exit(3)
    print("LOAD OK -- rhino-sock-skill server serving on port %d" % target_port)

if __name__ == "__main__":
    main()
