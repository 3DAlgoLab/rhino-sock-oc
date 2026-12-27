"""Command-line interface for rhino-sock-skill.

Every command prints JSON to stdout (agent-friendly) and exits 0 on
success, 1 on command error, 2 on connection/protocol error.

Examples:
    python -m rhino_sock_skill ping
    python -m rhino_sock_skill scene
    python -m rhino_sock_skill layers
    python -m rhino_sock_skill objects --layer "Voronoi" --name "Web*"
    python -m rhino_sock_skill selected
    python -m rhino_sock_skill exec payload.py        # run an IronPython file in Rhino
    python -m rhino_sock_skill eval "result = 6*7"
    python -m rhino_sock_skill capture shot.jpg --max-size 1400
    python -m rhino_sock_skill command "_-ZoomExtents"
    python -m rhino_sock_skill open model.3dm
    python -m rhino_sock_skill save [model.3dm]
"""
import argparse
import json
import sys


def _print(obj):
    print(json.dumps(obj, indent=2))


def _fail(message, code=1):
    print(json.dumps({"status": "error", "message": message}))
    sys.exit(code)


def _connect(args):
    from .client import Rhino
    try:
        r = Rhino(args.host, args.port)
        r.connect()
    except OSError as e:
        _fail("cannot connect to {0}:{1}: {2}".format(args.host, args.port, e), 2)
    return r


def cmd_ping(args):
    r = _connect(args)
    try:
        _print(r.ping())
    finally:
        r.close()


def cmd_scene(args):
    r = _connect(args)
    try:
        _print(r.scene_info())
    except Exception as e:
        _fail(str(e))
    finally:
        r.close()


def cmd_layers(args):
    r = _connect(args)
    try:
        _print({"count": len(r.layers()), "layers": r.layers()})
    except Exception as e:
        _fail(str(e))
    finally:
        r.close()


def cmd_objects(args):
    r = _connect(args)
    try:
        _print(r.objects(layer=args.layer, name=args.name,
                         object_id=args.id, user_text=args.user_text,
                         limit=args.limit))
    except Exception as e:
        _fail(str(e))
    finally:
        r.close()


def cmd_selected(args):
    r = _connect(args)
    try:
        _print(r.selected(include_grips=args.grips))
    except Exception as e:
        _fail(str(e))
    finally:
        r.close()


def cmd_exec(args):
    if args.code == "-":
        code = sys.stdin.read()
    else:
        try:
            with open(args.code) as f:
                code = f.read()
        except OSError as e:
            _fail("cannot read {0}: {1}".format(args.code, e))
    r = _connect(args)
    try:
        res = r.execute(code)
        out = {"ok": res.ok, "result": res.result, "printed_output": res.printed_output}
        if not res.ok:
            out["message"] = res.message
        _print(out)
        if not res.ok:
            sys.exit(1)
    finally:
        r.close()


def cmd_eval(args):
    r = _connect(args)
    try:
        res = r.execute(args.code)
        out = {"ok": res.ok, "result": res.result, "printed_output": res.printed_output}
        if not res.ok:
            out["message"] = res.message
        _print(out)
        if not res.ok:
            sys.exit(1)
    finally:
        r.close()


def cmd_capture(args):
    r = _connect(args)
    try:
        if args.out:
            path = r.capture(max_size=args.max_size, path=args.out)
            _print({"status": "success", "saved": path})
        else:
            data = r.capture(max_size=args.max_size)
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
    except Exception as e:
        _fail(str(e))
    finally:
        r.close()


def cmd_command(args):
    r = _connect(args)
    try:
        _print(r.run_command(args.command, echo=args.echo))
    except Exception as e:
        _fail(str(e))
    finally:
        r.close()


def cmd_open(args):
    r = _connect(args)
    try:
        _print(r.open_document(args.path))
    except Exception as e:
        _fail(str(e))
    finally:
        r.close()


def cmd_save(args):
    r = _connect(args)
    try:
        _print(r.save_document(args.path))
    except Exception as e:
        _fail(str(e))
    finally:
        r.close()


def build_parser():
    p = argparse.ArgumentParser(prog="rhino-sock-skill",
                                description="Drive a Rhino instance over the rhino-sock-skill socket.")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=9876)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("ping", help="liveness check").set_defaults(func=cmd_ping)
    sub.add_parser("scene", help="document/layer summary").set_defaults(func=cmd_scene)
    sub.add_parser("layers", help="list layers").set_defaults(func=cmd_layers)

    po = sub.add_parser("objects", help="list objects (glob filters)")
    po.add_argument("--layer")
    po.add_argument("--name")
    po.add_argument("--id")
    po.add_argument("--user-text", action="store_true")
    po.add_argument("--limit", type=int, default=0)
    po.set_defaults(func=cmd_objects)

    ps = sub.add_parser("selected", help="selected objects")
    ps.add_argument("--grips", action="store_true")
    ps.set_defaults(func=cmd_selected)

    pe = sub.add_parser("exec", help="run an IronPython payload file ('-' = stdin)")
    pe.add_argument("code")
    pe.set_defaults(func=cmd_exec)

    pv = sub.add_parser("eval", help="run an IronPython code string")
    pv.add_argument("code")
    pv.set_defaults(func=cmd_eval)

    pc = sub.add_parser("capture", help="capture active viewport (JPEG)")
    pc.add_argument("out", nargs="?", help="output file (stdout if omitted)")
    pc.add_argument("--max-size", type=int, default=1400)
    pc.set_defaults(func=cmd_capture)

    pr = sub.add_parser("command", help="run a Rhino command-line command")
    pr.add_argument("command", help='e.g. "_-Sphere _Radius=50 _Enter"')
    pr.add_argument("--echo", action="store_true")
    pr.set_defaults(func=cmd_command)

    po2 = sub.add_parser("open", help="open a .3dm (becomes active document)")
    po2.add_argument("path")
    po2.set_defaults(func=cmd_open)

    ps2 = sub.add_parser("save", help="save the active document")
    ps2.add_argument("path", nargs="?")
    ps2.set_defaults(func=cmd_save)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
