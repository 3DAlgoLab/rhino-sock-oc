"""Build a Voronoi web panel in Rhino via the rhino-sock-skill socket.

The full-control showcase: a 300x150x10 mm 70-cell Voronoi web panel
with a 1 mm rolled edge, built ~entirely by booleans through one
socket connection. (Copied from the rhino_mcp build; the socket
protocol is identical.)

Run:  python examples/voronoi_panel.py
Saves a viewport capture to examples/voronoi-web-result.jpg
(~8 min; Rhino is frozen the whole time — no cancel in the protocol.)

Profile: every top/bottom edge carries a rolled 1 mm fillet. It is NOT made
with Brep.CreateFilletEdges (this kernel build fails batches >~200 edges and
per-edge fillets freeze Rhino for ~1h on this web); the round is built by
construction: a 2-step approximation (inset 0.5 / 1.0) of the 1 mm quarter
circle, where each step's void = the union of all Voronoi wall half-space
boxes at offset WEB+r plus the r-mm ring inside the outer stadium edge.
Deviates <= 0.5 mm from the true arc, in a 0.13 mm tall outer band.
"""
import base64
import os
import json
import socket
import sys
import time

HOST, PORT = "127.0.0.1", 9876

# IronPython 2.7 payload, executed inside Rhino.
# Environment quirks (this Rhino 7 build, custom RhinoCommon):
#   * rhino_script.py execs code with a separate locals dict, so module-level
#     names are invisible to functions (__globals__ = exec_globals). The whole
#     payload is therefore wrapped in one build() function: every name is
#     closure-local, and one globals().update() exposes the imported modules
#     to it. Errors are reported as a full traceback in `result`.
#   * No Rhino.Geometry.Tolerance type: boolean APIs take a plain double.
#   * No BrepExtrusion / Box.ToBrep / Curve.CreateJoinCurves /
#     Curve.CreateOffsetCurve: use PolyCurve+Append,
#     Extrusion.Create(profile, height, True).ToBrep(), Brep.CreateFromBox(box).
#   * Vector3d has Unitize(), no Normalize(). LayerTable.FindName returns a
#     Layer or None (not an int index); CurrentLayer* properties are read-only.
CODE = r"""
import Rhino
import Rhino.Geometry as rg
import Rhino.DocObjects as rd
import System
import json
import random
globals().update({"Rhino": Rhino, "rg": rg, "rd": rd, "System": System, "json": json, "random": random})

def build():
    # ---------------- parameters (mm) ----------------
    L    = 300.0   # panel overall length (stadium)
    W    = 150.0   # panel overall width
    T    = 10.0    # slab thickness
    N    = 70      # voronoi seeds
    WEB  = 1.25    # web offset per cell side (rib width = 2*WEB)
    RIM  = 12.0    # rim band target width (inset cut at RIM-3 for overlap)
    SEED = 7       # rng seed
    TOL  = 0.001   # boolean tolerance (double in this RhinoCommon build)
    FIL  = 1.0     # fillet radius rolled onto every top/bottom edge
    R1   = 0.5     # 2-step round: inner band inset (outer band inset = FIL)

    doc = Rhino.RhinoDoc.ActiveDoc
    for o in list(doc.Objects):
        if o.Attributes.Name == "Voronoi Web Panel":
            doc.Objects.Delete(o)
    random.seed(SEED)
    R = W / 2.0
    A = (L - W) / 2.0
    T0 = System.DateTime.Now

    def pt(x, y, z=0.0):
        return rg.Point3d(x, y, z)

    def stadium_profile(Lx, Rx):
        Ax = (Lx - 2.0 * Rx) / 2.0
        tl = rg.LineCurve(pt(-Ax, Rx), pt(Ax, Rx))
        ra = rg.ArcCurve(rg.Arc(pt(Ax, Rx), pt(Ax + Rx, 0), pt(Ax, -Rx)))
        bl = rg.LineCurve(pt(Ax, -Rx), pt(-Ax, -Rx))
        la = rg.ArcCurve(rg.Arc(pt(-Ax, -Rx), pt(-Ax - Rx, 0), pt(-Ax, Rx)))
        pc = rg.PolyCurve()
        for c in (tl, ra, bl, la):
            pc.Append(c)
        return pc

    def stadium_solid(Lx, Rx, ztop, zbot):
        # extruded stadium slab spanning z in [zbot, ztop]
        pc = stadium_profile(Lx, Rx)
        ex = rg.Extrusion.Create(pc, ztop - zbot, True)
        b = ex.ToBrep(False)
        bb = b.GetBoundingBox(True)
        b.Translate(rg.Vector3d(0, 0, zbot - bb.Min.Z))
        return b

    def uni(a, b):
        for tol in (0.001, 0.01, 0.1, 1.0):
            r = rg.Brep.CreateBooleanUnion([a, b], tol)
            if r is not None and len(r) > 0:
                return r[0]
        return None

    def inte(a, b):
        for tol in (0.001, 0.01, 0.1, 1.0):
            r = rg.Brep.CreateBooleanIntersection([a], [b], tol)
            if r is not None and len(r) > 0:
                return r[0]
        return None

    def sub(a, b):
        for tol in (0.001, 0.01, 0.1, 1.0):
            res = rg.Brep.CreateBooleanDifference([a], [b], tol)
            if res is None:
                continue
            out = [x for x in res if x is not None and x.IsValid and x.GetArea() > 1e-6]
            if not out:
                continue
            if len(out) == 1:
                return out[0]
            jj = rg.Brep.JoinBreps(out, tol)
            if jj is not None and len(jj) > 0:
                return jj[0]
            return out[0]
        return None

    H = 450.0  # half-space cutter half-size; slab diagonal is ~335 mm

    def halfspace(p_i, p_j, offset):
        # solid on the side of the bisector (offset toward seed i) that
        # contains seed j; subtracting it clips toward seed i
        n = rg.Vector3d(p_j[0] - p_i[0], p_j[1] - p_i[1], p_j[2] - p_i[2])
        n.Unitize()
        mx = (p_i[0] + p_j[0]) / 2.0 - n.X * offset
        my = (p_i[1] + p_j[1]) / 2.0 - n.Y * offset
        mz = (p_i[2] + p_j[2]) / 2.0 - n.Z * offset
        ax = rg.Vector3d(1, 0, 0) if abs(n.X) < 0.9 else rg.Vector3d(0, 1, 0)
        u = rg.Vector3d.CrossProduct(n, ax)
        u.Unitize()
        v = rg.Vector3d.CrossProduct(n, u)
        box = rg.Box(rg.Plane(rg.Point3d(mx, my, mz), u, v),
                     rg.Interval(-H, H), rg.Interval(-H, H), rg.Interval(0, 2.0 * H))
        return rg.Brep.CreateFromBox(box)

    def elapsed():
        return int((System.DateTime.Now - T0).TotalSeconds)

    # ---------------- seeds (rejection sampling, min spacing) ----------------
    PI = System.Math.PI
    area = (L - 2.0 * R) * 2.0 * R + PI * R * R
    s = (area / N) ** 0.5
    dmin = 0.55 * s

    def in_stadium(x, y, Ax, Rx):
        if abs(x) <= Ax:
            return abs(y) <= Rx
        if x > 0:
            return (x - Ax) * (x - Ax) + y * y <= Rx * Rx + 1e-9
        return (x + Ax) * (x + Ax) + y * y <= Rx * Rx + 1e-9

    seeds = []
    attempts = 0
    while len(seeds) < N and attempts < 40000:
        attempts += 1
        x = random.uniform(-(A + R), A + R)
        y = random.uniform(-R, R)
        if not in_stadium(x, y, A, R):
            continue
        ok = True  # plain loop: Py2 genexps mis-resolve free vars at module level
        for (sx, sy) in seeds:
            if (x - sx) * (x - sx) + (y - sy) * (y - sy) < dmin * dmin:
                ok = False
                break
        if ok:
            seeds.append((x, y))
    nseeds = len(seeds)
    print("seeds %d, target spacing %.1f mm" % (nseeds, s))

    R_CUT = 3.0 * s  # ponytail: planes farther than 3*spacing cannot clip a cell
    bools = 0
    ufails = 0
    efails = 0
    wfails = 0

    # ---------------- phase 1: flat web ----------------
    solid = stadium_solid(L, R, 0.0, -T)
    web = solid
    eroded_list = []
    for i in range(nseeds):
        p_i = (seeds[i][0], seeds[i][1], 0.0)
        # union this cell's neighbor cutters into one solid first:
        # chaining successive differences corrupts the source brep for later cuts
        cutter = None
        for j in range(nseeds):
            if i == j:
                continue
            dx = seeds[j][0] - seeds[i][0]
            dy = seeds[j][1] - seeds[i][1]
            if dx * dx + dy * dy > R_CUT * R_CUT:
                continue
            bools += 1
            bx = halfspace(p_i, (seeds[j][0], seeds[j][1], 0.0), WEB)
            if cutter is None:
                cutter = bx
            else:
                u = uni(cutter, bx)
                if u is not None:
                    cutter = u
                else:
                    ufails += 1
        if cutter is None:
            continue  # isolated seed (impossible at N=70); skip rather than wipe the web
        bools += 1
        eroded = sub(solid, cutter)
        if eroded is None:
            efails += 1
            continue
        eroded_list.append(eroded)
        bools += 1
        w2 = sub(web, eroded)
        if w2 is None:
            wfails += 1
        else:
            web = w2
        if (i + 1) % 20 == 0:
            print("cell %d/%d booleans=%d u=%d e=%d w=%d t=%ds" % (i + 1, nseeds, bools, ufails, efails, wfails, elapsed()))
    print("phase1 web done: booleans=%d u=%d e=%d w=%d t=%ds" % (bools, ufails, efails, wfails, elapsed()))

    # ---------------- phase 2: staircase voids, subtracted from the web ----------------
    # face-adjacent (coplanar) slab unions corrupt the kernel here, so the
    # fillet is a single difference: web minus a staircase void, whose z-bands
    # OVERLAP by OV (volumetric, no shared faces)
    OV = 0.02

    pairs = []
    for i in range(nseeds):
        for j in range(nseeds):
            if i == j:
                continue
            dx = seeds[j][0] - seeds[i][0]
            dy = seeds[j][1] - seeds[i][1]
            if dx * dx + dy * dy > R_CUT * R_CUT:
                continue
            pairs.append((seeds[i][0], seeds[i][1], seeds[j][0], seeds[j][1]))
    print("wall pairs: %d" % len(pairs))

    def wall_union(offset):
        u = None
        for (xi, yi, xj, yj) in pairs:
            bx = halfspace((xi, yi, 0.0), (xj, yj, 0.0), offset)
            if u is None:
                u = bx
            else:
                u2 = uni(u, bx)
                if u2 is not None:
                    u = u2
        return u
    tB = (1.0 - (1.0 - R1) * (1.0 - R1)) ** 0.5  # 0.866: inner band height in 1mm
    U = {}
    for r in (R1, FIL):
        print("wall union r=%.2f start t=%ds" % (r, elapsed()))
        U[r] = wall_union(WEB + r)
        bools += len(pairs) - 1
        if U[r] is None:
            print("wall union FAILED r=%.2f t=%ds" % (r, elapsed()))
        else:
            print("wall union r=%.2f done faces=%d t=%ds" % (r, U[r].Faces.Count, elapsed()))

    def ring_void(r, ztop, zbot):
        # r-mm band inside the outer stadium edge, in this z range
        return sub(stadium_solid(L, R, ztop, zbot),
                   stadium_solid(L - 2.0 * r, R - r, ztop, zbot))

    # top:  inner band [ztA0,ztA1] inset R1, outer band [ztB0,0] inset FIL
    # bot:  mirrored; outer faces stay exact (z=0 / z=-T)
    ztA0, ztA1 = -1.0 - OV, -1.0 + tB + OV
    ztB0, ztB1 = -1.0 + tB - OV, 0.0
    zbA0, zbA1 = -T, -T + tB + OV
    zbB0, zbB1 = -T + tB - OV, -1.0 - OV

    V_top = None
    V_bot = None
    for (r, zt, zb) in ((R1, ztA0, ztA1), (FIL, ztB0, ztB1), (R1, zbA0, zbA1), (FIL, zbB0, zbB1)):
        if U[r] is None:
            continue
        uv = inte(U[r], stadium_solid(L, R, zt, zb))
        rv = ring_void(r, zt, zb)
        v = uv
        if rv is not None:
            v = rv if v is None else uni(v, rv)
        if v is None:
            continue
        if (zt + zb) > -5.0:  # top bands
            V_top = v if V_top is None else uni(V_top, v)
        else:  # bottom bands
            V_bot = v if V_bot is None else uni(V_bot, v)
        bools += 3
    print("void bands done t=%ds" % elapsed())
    V_all = V_top
    if V_bot is not None:
        V_all = V_bot if V_all is None else uni(V_all, V_bot)
        bools += 1
    if V_all is None:
        F = web  # sharp-edge fallback
        print("WARNING: void assembly failed, web left sharp")
    else:
        bools += 1
        F = sub(web, V_all)
        if F is None:
            F = web
            print("WARNING: web-void difference failed, web left sharp")
    print("phase2 web filleted t=%ds faces=%d" % (elapsed(), F.Faces.Count))

    # ---------------- phase 3: filleted rim frame ----------------
    inset_d = RIM - 3.0  # 3 mm overlap with the web so the union merges cleanly
    Li = L - 2.0 * inset_d
    Ri = R - inset_d
    RING_FULL = sub(stadium_solid(L, R, 0.0, -T), stadium_solid(Li, Ri, 0.0, -T))
    bools += 1
    V_fr = None
    for (r, zt, zb) in ((R1, ztA0, ztA1), (FIL, ztB0, ztB1), (R1, zbA0, zbA1), (FIL, zbB0, zbB1)):
        ro = ring_void(r, zt, zb)  # outer edge of the ring
        ri = sub(stadium_solid(Li, Ri, zt, zb), stadium_solid(Li - 2.0 * r, Ri - r, zt, zb))  # inner edge
        v = ro if ro is not None else ri
        if ro is not None and ri is not None:
            v = uni(ro, ri)
        if v is None:
            continue
        V_fr = v if V_fr is None else uni(V_fr, v)
        bools += 3
    if V_fr is not None:
        bools += 1
        FRAME = sub(RING_FULL, V_fr)
        if FRAME is None:
            FRAME = RING_FULL
            print("WARNING: frame void difference failed, frame left sharp")
    else:
        FRAME = RING_FULL
    print("phase3 frame done t=%ds" % elapsed())

    # ---------------- phase 4: assemble + add ----------------
    if FRAME is not None:
        bools += 1
        final = uni(F, FRAME)
        if final is None:
            final = F
    else:
        final = F
    pieces = [final]

    lname = "Voronoi"
    # this build: FindName returns a Layer or None (not an int index)
    if doc.Layers.FindName(lname) is None:
        doc.Layers.Add(lname, System.Drawing.Color.FromArgb(40, 200, 80))
    li = 0
    for k in range(doc.Layers.Count):
        if doc.Layers[k].Name == lname:
            li = k
    attr = rd.ObjectAttributes()
    attr.LayerIndex = li
    attr.Name = "Voronoi Web Panel"

    ids = []
    minx = miny = minz = 1e18
    maxx = maxy = maxz = -1e18
    for b in pieces:
        oid = doc.Objects.AddBrep(b, attr)
        if oid != System.Guid.Empty:
            ids.append(str(oid))
        bb = b.GetBoundingBox(True)
        minx = min(minx, bb.Min.X); miny = min(miny, bb.Min.Y); minz = min(minz, bb.Min.Z)
        maxx = max(maxx, bb.Max.X); maxy = max(maxy, bb.Max.Y); maxz = max(maxz, bb.Max.Z)
    rs.ZoomExtents()
    doc.Views.Redraw()
    return json.dumps({"ids": ids, "seeds": nseeds, "booleans": bools, "ufails": ufails,
                       "efails": efails, "wfails": wfails, "fillet": FIL,
                       "solid": final.IsSolid, "valid": final.IsValid, "seconds": elapsed(),
                       "bounds": [round(minx, 2), round(miny, 2), round(minz, 2),
                                  round(maxx, 2), round(maxy, 2), round(maxz, 2)]})

try:
    result = build()
except Exception:
    result = "BUILD-FAIL: " + traceback.format_exc()
"""


def send(cmd, params=None, timeout=1800):
    # Server keeps the connection open after replying, so detect completion
    # by parsing the (single) JSON object out of the byte stream.
    s = socket.create_connection((HOST, PORT), timeout=10)
    try:
        s.sendall(json.dumps({"type": cmd, "params": params or {}}).encode("utf-8"))
        s.settimeout(timeout)
        buf = b""
        dec = json.JSONDecoder()
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            buf += chunk
            try:
                obj, _ = dec.raw_decode(buf.decode("utf-8", "replace"))
                return obj
            except ValueError:
                continue
        raise RuntimeError("connection closed before response")
    except socket.timeout:
        raise RuntimeError("timeout waiting for response after %ss" % timeout)
    finally:
        s.close()


def main():
    t0 = time.time()
    r = send("execute_code", {"code": CODE})
    dt = time.time() - t0
    print("execute_code: %s (%.0fs)" % (r.get("status"), dt))
    for line in r.get("printed_output", []):
        print("  |", line)
    if r.get("status") != "success":
        print("ERROR:", r.get("message"))
        sys.exit(1)
    info_raw = r["result"]
    if info_raw.startswith("BUILD-FAIL"):
        print(info_raw)
        sys.exit(1)
    info = json.loads(info_raw)
    if "error" in info:
        print("BUILD ERROR:", info["error"])
        sys.exit(1)
    print("info:", json.dumps(info))

    # name set via ObjectAttributes in-payload (the server's metadata handler
    # chokes on GUIDs in this environment)

    # capture in-payload: the server's capture handler needs a readable current
    # layer, which this template doc lacks until one is set
    cap = send("execute_code", {"code": r"""
import Rhino
import System.IO as sio
import System.Drawing as sd
import System.Drawing.Imaging as sdi
import base64 as b64
view = Rhino.RhinoDoc.ActiveDoc.Views.ActiveView
bitmap = view.CaptureToBitmap()
w, h = bitmap.Width, bitmap.Height
max_size = 1400
if w > h:
    nw, nh = max_size, int(h * (max_size / float(w)))
else:
    nh, nw = max_size, int(w * (max_size / float(h)))
ms = sio.MemoryStream()
sd.Bitmap(bitmap, nw, nh).Save(ms, sdi.ImageFormat.Jpeg)
result = b64.b64encode(bytes(bytearray(ms.ToArray()))).decode("utf-8")
"""})
    src = cap.get("result")
    if cap.get("status") == "success" and src:
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "voronoi-web-result.jpg")
        with open(out, "wb") as f:
            f.write(base64.b64decode(src))
        print("saved", out)
    else:
        print("capture failed:", json.dumps(cap)[:400])


if __name__ == "__main__":
    main()
