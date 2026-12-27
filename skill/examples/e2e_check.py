"""Full end-to-end check of the rhino-sock-skill stack against a live Rhino.

Runs every wire command (ping, scene_info, layers, objects, selected,
execute_code, capture_viewport, save_document, open_document,
run_command) through the shipped client, then restores Rhino to the
document it started on.

Usage (from any host that can reach the server):
    python examples/e2e_check.py                     # 127.0.0.1:9876 (Windows)
    python examples/e2e_check.py --host 172.22.160.1 # WSL (NAT mode)

Paths that the Rhino-side process must open (save/open document) are
converted from host form to Rhino-side form automatically
(WSL /mnt/d/... -> D:\...); capture writes stay in host form.

Exit code = number of failed steps.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
from rhino_sock_skill.client import Rhino, RhinoCommandError, to_rhino_path  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SCRATCH_3DM = os.path.join(HERE, "e2e-roundtrip.3dm")
SCRATCH_JPG = os.path.join(HERE, "e2e-capture.jpg")

EVAL_CODE = """
def f():
    result = "units=%s objects=%d" % (
        sc.doc.ModelUnitSystem, len(sc.doc.Objects))
    return result
result = f()
"""


class Reporter:
    def __init__(self):
        self.failed = 0

    def ok(self, label, detail=""):
        print("[PASS] %s %s" % (label, detail))

    def bad(self, label, detail):
        self.failed += 1
        print("[FAIL] %s -- %s" % (label, detail))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9876)
    args = ap.parse_args()

    rep = Reporter()
    r = Rhino(args.host, args.port)
    try:
        r.connect()
    except Exception as e:
        print("[FATAL] cannot connect to %s:%d -- %s" % (args.host, args.port, e))
        return 10

    # 1 ping
    try:
        p = r.ping()
        rep.ok("ping", "rhino=%s python=%s" % (p["rhino_version"], p["python"]))
    except Exception as e:
        rep.bad("ping", e)

    # 2 scene_info
    try:
        scene = r.scene_info()
        rep.ok("scene_info", "objects=%s units=%s path=%r" % (
            scene.get("object_count"), scene.get("unit_system"),
            scene.get("document_path")))
    except Exception as e:
        rep.bad("scene_info", e)

    # 3 layers
    try:
        layers = r.layers()
        rep.ok("layers", "%d layers" % len(layers))
    except Exception as e:
        rep.bad("layers", e)

    # 4 objects (all + name filter)
    try:
        all_obj = r.objects()
        sphere = r.objects(name="Test Sphere R50")
        rep.ok("objects", "all=%d sphere_filter=%d" % (
            all_obj["count"], sphere["count"]))
    except Exception as e:
        rep.bad("objects", e)

    # 5 selected
    try:
        sel = r.selected()
        rep.ok("selected", "%d selected" % sel.get("count", 0))
    except Exception as e:
        rep.bad("selected", e)

    # 6 execute_code
    try:
        ex = r.execute(EVAL_CODE)
        if ex.ok:
            rep.ok("execute_code", ex.result)
        else:
            rep.bad("execute_code", ex.message + "|".join(ex.printed_output))
    except Exception as e:
        rep.bad("execute_code", e)

    # 7 run_command (harmless, transient)
    try:
        rc = r.run_command("_-Time")
        rep.ok("run_command", "command=%s" % rc.get("command"))
    except Exception as e:
        rep.bad("run_command", e)

    # 8 capture_viewport (host-side file write)
    try:
        cap = r.capture(path=SCRATCH_JPG, max_size=1400)
        size = os.path.getsize(SCRATCH_JPG) if os.path.exists(SCRATCH_JPG) else 0
        if size > 0:
            rep.ok("capture_viewport", "%d bytes" % size)
        else:
            rep.bad("capture_viewport", "no file written: %s" % cap)
    except Exception as e:
        rep.bad("capture_viewport", e)

    # 9 save_document (File3dm export to scratch path, Rhino-side visible)
    save_ok = False
    scratch_win = to_rhino_path(SCRATCH_3DM)
    try:
        res = r.save_document(scratch_win)
        if res.get("objects_exported", -1) >= 0 and res.get("bytes", 0) > 0:
            save_ok = True
            rep.ok("save_document", "exported=%d bytes=%d skipped=%s" % (
                res["objects_exported"], res["bytes"], res.get("objects_skipped")))
        else:
            rep.bad("save_document", str(res))
    except Exception as e:
        rep.bad("save_document", e)

    # 10 open_document (only meaningful if the export produced a file)
    opened = False
    if save_ok:
        try:
            r.open_document(scratch_win)
            scene2 = r.scene_info()
            active = scene2.get("document_path") or ""
            # guard: only consider it "opened" if the active doc is our file
            if os.path.basename(active) == os.path.basename(scratch_win):
                opened = True
                rep.ok("open_document", "active=%s objects=%s" % (
                    os.path.basename(active), scene2.get("object_count")))
            else:
                rep.bad("open_document", "active doc is not the opened file: %r" % active)
        except Exception as e:
            rep.bad("open_document", e)
    else:
        rep.bad("open_document", "skipped: save failed")

    # 11 close the opened copy (only if we opened one), back to the original
    if opened:
        try:
            r.run_command("_-Close")
            scene3 = r.scene_info()
            rep.ok("run_command _-Close", "active=%r" % scene3.get("document_path"))
        except Exception as e:
            rep.bad("run_command _-Close", e)
    else:
        rep.ok("run_command _-Close", "skipped (nothing opened)")

    r.close()

    # cleanup scratch 3dm (keep the capture as evidence)
    try:
        if os.path.exists(SCRATCH_3DM):
            os.remove(SCRATCH_3DM)
    except OSError:
        pass

    print("\n%d failed step(s)" % rep.failed)
    return rep.failed


if __name__ == "__main__":
    sys.exit(main())
