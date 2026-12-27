"""Inspect the active Rhino document through the rhino-sock-skill socket.

    python examples/query_scene.py               # summary + all objects
    python examples/query_scene.py --layer Vor* --name "Web*"
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from rhino_sock_skill import Rhino  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=9876)
    ap.add_argument("--layer")
    ap.add_argument("--name")
    ap.add_argument("--user-text", action="store_true")
    args = ap.parse_args()

    with Rhino(args.host, args.port) as r:
        out = {
            "scene": r.scene_info(),
            "layers": r.layers(),
            "objects": r.objects(layer=args.layer, name=args.name,
                                 user_text=args.user_text)["objects"],
            "selected": r.selected()["objects"],
        }
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
