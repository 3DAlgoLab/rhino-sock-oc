# -*- coding: utf-8 -*-
"""rhino-sock-skill — Rhino side of the direct-socket control layer.

Run this inside Rhino's Python editor (Tools -> Python Editor -> Open ->
Run, or _RunPythonScript). It listens on HOST:PORT and answers the
rhino-sock-skill wire protocol (docs/PROTOCOL.md):

    one TCP connection
    one JSON command per message:  {"type": "<command>", "params": {...}}
    one JSON reply:                 {"status": "success"|"error", ...}
    the connection stays open for more commands

Commands:
    ping              liveness + server info
    scene_info        document path, units, object count, layer summary
    layers            per-layer index
    objects           object list with bbox / user text, glob filters
    selected          currently selected objects
    execute_code      run IronPython inside Rhino (the workhorse)
    capture_viewport  active viewport as JPEG (base64)
    open_document     open a .3dm (becomes the active document)
    save_document     export active document to a .3dm path
    run_command       drive the Rhino command line (_-Command "input")

Stop it from the Python editor with:  stop_server()

IronPython 2.7 (Rhino 7) and CPython (Rhino 8) compatible.
"""
import os
import sys
import time
import json
import socket
import base64
import platform
import threading
import traceback
import datetime

import Rhino
import System
import scriptcontext as sc
import rhinoscriptsyntax as rs
from System.Drawing import Bitmap
from System.Drawing.Imaging import ImageFormat
from System.IO import MemoryStream

# ----------------------------- configuration -----------------------------
# Bind all interfaces by default: clients on other hosts (e.g. WSL2 in NAT
# mode, which cannot reach the Windows loopback) connect through the
# WSL-HNS gateway IP. Restrict to "127.0.0.1" if this box is on an
# untrusted network.
HOST = "0.0.0.0"

# Optional per-session override: in the Python editor, type
#     RHINO_SOCK_PORT = 9877
# before running this file (to run a second instance alongside another).
PORT = int(globals().get("RHINO_SOCK_PORT", 9876))

UNIT_SYSTEM_NAMES = {
    0: "none", 1: "microns", 2: "millimeters", 3: "centimeters",
    4: "meters", 5: "kilometers", 6: "microinches", 7: "mils",
    8: "inches", 9: "feet", 10: "miles", 11: "custom", 12: "angstroms",
    13: "nanometers", 14: "decimeters", 15: "dekameters", 16: "hectometers",
    17: "megameters", 18: "gigameters", 19: "yards", 20: "printer_point",
    21: "printer_pica", 22: "nautical_mile", 23: "astronomical",
    24: "lightyears", 25: "parsecs",
}

RECV_BUF = 14485760  # 10 MB: viewport captures and payloads are large


# ----------------------------- logging -----------------------------------
def get_log_dir():
    home = os.path.expanduser("~")
    if platform.system() == "Windows":
        return os.path.join(home, "AppData", "Local", "rhino-sock-skill", "logs")
    if platform.system() == "Darwin":
        return os.path.join(home, "Library", "Application Support", "rhino-sock-skill", "logs")
    return os.path.join(home, ".rhino-sock-skill", "logs")


def log_message(message):
    """Log to the Rhino command line and to the log file."""
    Rhino.RhinoApp.WriteLine(message)
    try:
        log_dir = get_log_dir()
        if not os.path.exists(log_dir):
            os.makedirs(log_dir)
        log_file = os.path.join(log_dir, "rhino_sock_skill.log")
        if not os.path.exists(log_file):
            with open(log_file, "w") as f:
                f.write("=== rhino-sock-skill log ===\n")
                f.write("Platform: {0}\n".format(platform.system()))
                f.write("Python: {0}\n".format(sys.version))
                f.write("Rhino: {0}\n".format(Rhino.RhinoApp.Version))
                f.write("====================\n\n")
        with open(log_file, "a") as f:
            f.write("[{0}] {1}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), message))
    except Exception as e:
        Rhino.RhinoApp.WriteLine("Failed to write log file: {0}".format(str(e)))


# ----------------------------- server ------------------------------------
class RhinoSockServer:
    def __init__(self, host=HOST, port=PORT):
        self.host = host
        self.port = port
        self.running = False
        self.socket = None
        self.server_thread = None

    # -- lifecycle --
    def start(self):
        if self.running:
            log_message("rhino-sock-skill server already running on {0}:{1}".format(self.host, self.port))
            return
        self.running = True
        try:
            self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.socket.bind((self.host, self.port))
            self.socket.listen(1)
            self.server_thread = threading.Thread(target=self._server_loop)
            self.server_thread.daemon = True
            self.server_thread.start()
            log_message("rhino-sock-skill server started on {0}:{1}".format(self.host, self.port))
        except Exception as e:
            log_message("FAILED to start server: {0}".format(str(e)))
            log_message("Hint: another server is already listening on this port "
                        "(stop it with stop_server() first) or the port is taken.")
            self.stop()

    def stop(self):
        self.running = False
        if self.socket:
            try:
                self.socket.close()
            except:
                pass
            self.socket = None
        if self.server_thread:
            try:
                if self.server_thread.is_alive():
                    self.server_thread.join(timeout=1.0)
            except:
                pass
            self.server_thread = None
        log_message("rhino-sock-skill server stopped")

    # -- connection handling --
    def _server_loop(self):
        while self.running:
            try:
                client, addr = self.socket.accept()
                log_message("Client connected from {0}:{1}".format(addr[0], addr[1]))
                t = threading.Thread(target=self._handle_client, args=(client,))
                t.daemon = True
                t.start()
            except Exception as e:
                if self.running:
                    log_message("Error accepting connection: {0}".format(str(e)))
                    time.sleep(0.5)

    def _handle_client(self, client):
        try:
            client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RECV_BUF)
            client.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, RECV_BUF)
            while self.running:
                try:
                    data = client.recv(RECV_BUF)
                except (socket.error, OSError):
                    log_message("Client disconnected")
                    break
                if not data:
                    log_message("Client disconnected")
                    break
                try:
                    command = json.loads(data.decode("utf-8"))
                except ValueError as e:
                    log_message("Invalid JSON received: {0}".format(str(e)))
                    try:
                        client.sendall(json.dumps(
                            {"status": "error", "message": "Invalid JSON format"}
                        ).encode("utf-8"))
                    except:
                        break
                    continue
                log_message("Received command: {0}".format(command))

                def execute_wrapper(conn=client, cmd=command):
                    try:
                        response = self.execute_command(cmd)
                        payload = json.dumps(response).encode("utf-8")
                        conn.sendall(payload)
                        log_message("Response sent ({0} bytes)".format(len(payload)))
                    except Exception as e:
                        log_message("Error executing command: {0}".format(str(e)))
                        traceback.print_exc()
                        try:
                            conn.sendall(json.dumps(
                                {"status": "error", "message": str(e)}
                            ).encode("utf-8"))
                        except:
                            pass
                        return False
                    return True

                # Rhino commands must run on the main thread (IronPython 2.7).
                def idle_handler(sender, e):
                    keep_open = execute_wrapper()
                    if not keep_open:
                        try:
                            client.close()
                        except:
                            pass
                    Rhino.RhinoApp.Idle -= idle_handler

                Rhino.RhinoApp.Idle += idle_handler
        except Exception as e:
            log_message("Error handling client: {0}".format(str(e)))
            traceback.print_exc()
        finally:
            try:
                client.close()
            except:
                pass

    # -- dispatch --
    def execute_command(self, command):
        try:
            t = command.get("type")
            p = command.get("params", {})
            handlers = {
                "ping": self._ping,
                "scene_info": self._scene_info,
                "layers": self._layers,
                "objects": self._objects,
                "selected": self._selected,
                "execute_code": self._execute_code,
                "capture_viewport": self._capture_viewport,
                "open_document": self._open_document,
                "save_document": self._save_document,
                "run_command": self._run_command,
            }
            handler = handlers.get(t)
            if handler is None:
                return {"status": "error",
                        "message": "Unknown command type: {0}".format(t)}
            return handler(p)
        except Exception as e:
            log_message("Error executing command: {0}".format(str(e)))
            traceback.print_exc()
            return {"status": "error", "message": str(e)}

    # -- commands --
    def _ping(self, params):
        return {
            "status": "success",
            "pong": True,
            "rhino_version": Rhino.RhinoApp.Version.ToString(),
            "python": platform.python_version(),
            "time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    def _active_doc_or_error(self):
        doc = sc.doc
        if not doc:
            return None, {"status": "error", "message": "No active document"}
        return doc, None

    def _layer_name(self, doc, index):
        if index >= 0 and index < doc.Layers.Count:
            return doc.Layers[index].Name
        return "Layer {0}".format(index)

    def _scene_info(self, params):
        doc, err = self._active_doc_or_error()
        if err:
            return err
        counts = {}
        total = 0
        for obj in doc.Objects:
            li = obj.Attributes.LayerIndex
            counts[li] = counts.get(li, 0) + 1
            total += 1
        layers = []
        for layer in doc.Layers:
            layers.append({
                "id": layer.Index,
                "name": layer.Name,
                "object_count": counts.get(layer.Index, 0),
                "is_visible": layer.IsVisible,
                "is_locked": layer.IsLocked,
            })
        unit_code = rs.UnitSystem()
        return {
            "status": "success",
            "document_path": doc.Path or "",
            "unit_system": UNIT_SYSTEM_NAMES.get(unit_code, "unknown"),
            "object_count": total,
            "layer_count": doc.Layers.Count,
            "layers": layers,
        }

    def _layers(self, params):
        doc, err = self._active_doc_or_error()
        if err:
            return err
        counts = {}
        for obj in doc.Objects:
            li = obj.Attributes.LayerIndex
            counts[li] = counts.get(li, 0) + 1
        layers = []
        for layer in doc.Layers:
            layers.append({
                "id": layer.Index,
                "name": layer.Name,
                "object_count": counts.get(layer.Index, 0),
                "is_visible": layer.IsVisible,
                "is_locked": layer.IsLocked,
            })
        return {"status": "success", "layers": layers}

    def _glob_match(self, pattern, value):
        import re
        rx = "^" + pattern.replace("*", ".*") + "$"
        return re.match(rx, value or "", re.IGNORECASE) is not None

    def _objects(self, params):
        doc, err = self._active_doc_or_error()
        if err:
            return err
        layer_filter = params.get("layer")
        name_filter = params.get("name")
        id_filter = params.get("id")
        include_user_text = bool(params.get("user_text", False))
        limit = int(params.get("limit", 0) or 0)

        objects = []
        for obj in doc.Objects:
            oid = obj.Id
            if id_filter and str(oid) != str(id_filter):
                continue
            layer = self._layer_name(doc, obj.Attributes.LayerIndex)
            name = obj.Attributes.Name or ""
            if layer_filter and not self._glob_match(layer_filter, layer):
                continue
            if name_filter and not self._glob_match(name_filter, name):
                continue
            try:
                bb = obj.Geometry.GetBoundingBox(True)
                bbox = [[bb.Min.X, bb.Min.Y, bb.Min.Z],
                        [bb.Max.X, bb.Max.Y, bb.Max.Z]]
            except Exception:
                bbox = []
            entry = {
                "id": str(oid),
                "name": name,
                "type": obj.Geometry.GetType().Name,
                "layer": layer,
                "bbox": bbox,
            }
            if include_user_text:
                us = {}
                try:
                    for key in obj.Attributes.GetUserStrings():
                        us[key] = obj.Attributes.GetUserString(key)
                except Exception:
                    pass
                if us:
                    entry["user_text"] = us
            objects.append(entry)
            if limit and len(objects) >= limit:
                break
        return {"status": "success", "count": len(objects), "objects": objects}

    def _selected(self, params):
        doc, err = self._active_doc_or_error()
        if err:
            return err
        include_grips = bool(params.get("include_grips", False))
        objects = []
        for obj in doc.Objects.GetSelectedObjects(include_grips, False):
            objects.append({
                "id": str(obj.Id),
                "name": obj.Attributes.Name or "",
                "type": obj.Geometry.GetType().Name,
                "layer": self._layer_name(doc, obj.Attributes.LayerIndex),
            })
        return {"status": "success", "count": len(objects), "objects": objects}

    def _execute_code(self, params):
        """Execute arbitrary Python inside Rhino (IronPython 2.7 payload).

        The payload runs with this module's globals (so rs, sc, Rhino,
        System, json, ... are pre-injected) plus a capturing print().
        Return a value by assigning to `result`.
        """
        code = params.get("code", "")
        if not code:
            return {"status": "error", "message": "No code provided"}
        log_message("Executing code: {0}".format(code))

        printed_output = []

        def custom_print(*args):
            output = " ".join(str(a) for a in args)
            printed_output.append(output)
            Rhino.RhinoApp.WriteLine(output)

        exec_globals = globals().copy()
        exec_globals["print"] = custom_print
        exec_globals["printed_output"] = printed_output
        local_dict = {"print": custom_print, "printed_output": printed_output}

        try:
            exec(code, exec_globals, local_dict)
            result = local_dict.get("result", "Code executed successfully")
            log_message("Code execution completed. Result: {0}".format(result))
            return {
                "status": "success",
                "result": str(result),
                "printed_output": printed_output,
            }
        except Exception as e:
            error_response = {
                "status": "error",
                "message": str(e),
                "printed_output": printed_output,
            }
            log_message("Code execution error: {0}".format(str(e)))
            return error_response

    def _capture_viewport(self, params):
        """Active viewport as JPEG. No current-layer requirement (fixed)."""
        doc, err = self._active_doc_or_error()
        if err:
            return err
        max_size = int(params.get("max_size", 1400))
        try:
            view = doc.Views.ActiveView
            bitmap = view.CaptureToBitmap()
            width, height = bitmap.Width, bitmap.Height
            if width > height:
                new_width = max_size
                new_height = int(height * (max_size / float(width)))
            else:
                new_height = max_size
                new_width = int(width * (max_size / float(height)))
            ms = MemoryStream()
            Bitmap(bitmap, new_width, new_height).Save(ms, ImageFormat.Jpeg)
            data = base64.b64encode(bytes(bytearray(ms.ToArray()))).decode("utf-8")
            bitmap.Dispose()
            ms.Dispose()
            return {"status": "success", "format": "jpeg",
                    "width": new_width, "height": new_height, "data": data}
        except Exception as e:
            log_message("Error capturing viewport: {0}".format(str(e)))
            return {"status": "error", "message": str(e)}

    def _open_document(self, params):
        path = params.get("path")
        if not path:
            return {"status": "error", "message": "No path provided"}
        if not os.path.exists(path):
            return {"status": "error", "message": "File not found: {0}".format(path)}
        try:
            # RhinoDoc.Open(path, ref bool): IronPython needs an explicit
            # .NET value type for the ref parameter (StrongBox[bool]).
            from System import Boolean
            already = Boolean()
            doc = Rhino.RhinoDoc.Open(path, already)
            if doc is None:
                return {"status": "error", "message": "Failed to open: {0}".format(path)}
            return {"status": "success", "path": doc.Path,
                    "object_count": doc.Objects.Count,
                    "was_already_open": bool(already)}
        except Exception as e:
            log_message("Error opening document: {0}".format(str(e)))
            return {"status": "error", "message": str(e)}

    def _save_document(self, params):
        """Export the active document to a .3dm file.

        This Rhino build's native save pipeline is broken: Document.SaveAs,
        Document.WriteFile, Document.Write3dmFile -- and even the
        _-FileSave command -- silently no-op without writing a file
        (the modified RhinoCommon is missing File3dmIO). Exporting through
        Rhino.FileIO.File3dm + Write() does work (verified live).
        The in-memory document is NOT modified (no path is assigned to it).
        Layer-table fidelity is not exported: objects keep their attributes
        but land on the default layer of the written file.
        """
        doc, err = self._active_doc_or_error()
        if err:
            return err
        path = params.get("path")
        if not path:
            return {"status": "error",
                    "message": "No path provided: Document.SaveAs is broken "
                               "in this build, export needs a target file"}
        try:
            import Rhino
            from Rhino.FileIO import File3dm
            f3 = File3dm()
            try:
                f3.Settings.ModelUnitSystem = doc.ModelUnitSystem
            except Exception:
                pass
            added = 0
            skipped = []
            for obj in doc.Objects:
                geo = obj.Geometry
                attrs = obj.Attributes
                done = False
                # No IsSameType/Cast in this build: dispatch by trying the
                # typed adders (IronPython raises on a type mismatch).
                for kind in ("brep", "surface", "curve", "mesh", "point"):
                    try:
                        if kind == "brep":
                            f3.Objects.AddBrep(geo, attrs)
                        elif kind == "surface":
                            f3.Objects.AddSurface(geo, attrs)
                        elif kind == "curve":
                            f3.Objects.AddCurve(geo, attrs)
                        elif kind == "mesh":
                            f3.Objects.AddMesh(geo, attrs)
                        else:
                            f3.Objects.AddPoint(geo.Location, attrs)
                        done = True
                        break
                    except Exception:
                        continue
                if done:
                    added += 1
                else:
                    skipped.append(geo.GetType().Name)
            f3.Write(path, 7)
            if not os.path.exists(path):
                return {"status": "error",
                        "message": "Write reported success but file missing: "
                                   "{0}".format(path)}
            return {"status": "success", "path": path,
                    "objects_exported": added,
                    "objects_skipped": skipped,
                    "bytes": os.path.getsize(path)}
        except Exception as e:
            log_message("Error saving document: {0}".format(str(e)))
            return {"status": "error", "message": str(e)}

    def _run_command(self, params):
        """Drive the Rhino command line. The command must be fully
        scriptable (pipable input, e.g. '_-Sphere _Radius=50 _Enter');
        commands that wait for interactive GUI input will hang Rhino."""
        cmd = params.get("command")
        if not cmd:
            return {"status": "error", "message": "No command provided"}
        echo = bool(params.get("echo", False))
        try:
            Rhino.RhinoApp.RunScript(cmd, echo)
            doc, _ = self._active_doc_or_error()
            return {"status": "success", "command": cmd,
                    "object_count": doc.Objects.Count if doc else 0}
        except Exception as e:
            log_message("Error running command: {0}".format(str(e)))
            return {"status": "error", "message": str(e)}


# ----------------------------- entry point -------------------------------
server = RhinoSockServer(HOST, PORT)


def start_server():
    """(Re)start the rhino-sock-skill server. Editor helper."""
    server.start()


def stop_server():
    """Stop the rhino-sock-skill server. Editor helper."""
    server.stop()


start_server()
log_message("rhino-sock-skill loaded on {0}:{1}. Stop with stop_server().".format(HOST, PORT))
