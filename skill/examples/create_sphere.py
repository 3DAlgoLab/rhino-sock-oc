"""Create a 50 mm radius sphere in Rhino through the rhino-sock-skill socket.

The minimal end-to-end interface test: connect, build, verify geometry,
capture the viewport. Run from any host that can reach the server:

    python examples/create_sphere.py            # against 127.0.0.1:9876
    python examples/create_sphere.py --port 9877
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from rhino_sock_skill import Rhino  # noqa: E402

# IronPython 2.7 payload (see AGENTS.md payload rules): one wrapper
# function, globals().update() for extra modules, result for return.
CODE = r"""
import Rhino
import Rhino.Geometry as rg
import Rhino.DocObjects as rd
import System
import json
globals().update({"Rhino": Rhino, "rg": rg, "rd": rd, "System": System, "json": json})

def build():
    doc = Rhino.RhinoDoc.ActiveDoc
    if doc is None:
        return json.dumps({"error": "no active document"})
    for o in list(doc.Objects):
        if o.Attributes.Name == "Test Sphere R50":
            doc.Objects.Delete(o)
    sph = rg.Sphere(rg.Point3d(0.0, 0.0, 0.0), 50.0)
    attr = rd.ObjectAttributes()
    attr.Name = "Test Sphere R50"
    oid = doc.Objects.AddSphere(sph, attr)
    doc.Views.Redraw()
    o = doc.Objects.FindId(oid)
    bb = o.Geometry.GetBoundingBox(True)
    rs.ZoomExtents()
    return json.dumps({
        "id": str(oid),
        "geometry": o.Geometry.ObjectType.ToString(),
        "bbox_min": [bb.Min.X, bb.Min.Y, bb.Min.Z],
        "bbox_max": [bb.Max.X, bb.Max.Y, bb.Max.Z],
        "diameter": bb.Max.X - bb.Min.X,
        "object_count": doc.Objects.Count,
    })

try:
    result = build()
except:
    import traceback
    result = "SPHERE-FAIL: " + traceback.format_exc()
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9876)
    args = ap.parse_args()

    with Rhino(args.host, args.port) as r:
        print("ping:", r.ping())
        res = r.execute(CODE)
        if not res.ok:
            print("BUILD ERROR:", res.message)
            print(res.printed_output)
            sys.exit(1)
        info = json.loads(res.result)
        print("sphere:", json.dumps(info))
        ok = abs(info["diameter"] - 100.0) < 1e-6
        print("RADIUS CHECK: diameter=%.6f mm -> %s" %
              (info["diameter"], "PASS (50.000 mm radius)" if ok else "FAIL"))
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sphere.jpg")
        r.capture(path=out)
        print("viewport:", out)
    sys.exit(0 if ok else 2)


if __name__ == "__main__":
    main()
