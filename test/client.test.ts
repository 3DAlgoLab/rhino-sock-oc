import { describe, expect, test, beforeEach, afterEach } from "bun:test";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import {
  Rhino,
  RhinoCommandError,
  ProtocolError,
  ExecuteResult,
  toRhinoPath,
} from "../src/client.js";
import { startMockServer, type MockServer } from "./mock-server.js";

describe("Rhino client against a mock server", () => {
  let mock: MockServer;
  let rhino: Rhino;

  beforeEach(async () => {
    mock = await startMockServer();
    rhino = new Rhino({ host: "127.0.0.1", port: mock.port });
    await rhino.connect();
  });

  afterEach(async () => {
    rhino.close();
    await mock.close();
  });

  test("ping", async () => {
    const reply = await rhino.ping();
    expect(reply.pong).toBe(true);
  });

  test("many commands on one connection", async () => {
    await rhino.ping();
    await rhino.ping();
    await rhino.sceneInfo();
    await rhino.layers();
    await rhino.selected();
    expect(rhino.connected).toBe(true);
    expect(mock.commandsSeen.slice(-4)).toEqual([
      "ping",
      "scene_info",
      "layers",
      "selected",
    ]);
  });

  test("execute returns ExecuteResult with printed output", async () => {
    const res = await rhino.execute("result = 6*7");
    expect(res).toBeInstanceOf(ExecuteResult);
    expect(res.ok).toBe(true);
    expect(res.printedOutput).toEqual(["printed 1", "printed 2"]);
  });

  test("code-level failure surfaces via ExecuteResult, not exceptions", async () => {
    const res = await rhino.execute("boom");
    expect(res.ok).toBe(false);
    expect(res.message).toContain("boom");
    expect(res.printedOutput).toEqual(["pre-crash line"]);
    // connection still usable afterwards
    expect((await rhino.ping()).pong).toBe(true);
  });

  test("large response across chunks", async () => {
    const res = await rhino.execute("big");
    expect(res.ok).toBe(true);
    expect(res.result.length).toBe(2_000_000);
  });

  test("raw() passes error replies through unmodified", async () => {
    await expect(rhino.raw("nope")).resolves.toEqual({
      status: "error",
      message: "Unknown command type: nope",
    });
  });

  test("simple command error raises RhinoCommandError", async () => {
    const failingMock = await startMockServer({
      failCommands: new Set(["layers"]),
    });
    const failing = new Rhino({ host: "127.0.0.1", port: failingMock.port });
    await failing.connect();
    try {
      await expect(failing.layers()).rejects.toBeInstanceOf(RhinoCommandError);
    } finally {
      failing.close();
      await failingMock.close();
    }
  });

  test("capture returns bytes", async () => {
    const data = await rhino.capture();
    expect(Buffer.isBuffer(data)).toBe(true);
    expect((data as Buffer).toString()).toBe("fakejpeg");
  });

  test("capture writes a file", async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rhino-sock-oc-"));
    const out = path.join(dir, "shot.jpg");
    const returned = await rhino.capture(1400, out);
    expect(returned).toBe(out);
    expect(fs.readFileSync(out, "utf-8")).toBe("fakejpeg");
  });

  test("save_document", async () => {
    const reply = await rhino.saveDocument("D:\\tmp\\x.3dm");
    expect(reply.path).toBe("x.3dm");
  });

  test("save_document requires a path", () => {
    expect(() => rhino.saveDocument("")).toThrow();
  });

  test("close clears the connection", async () => {
    rhino.close();
    expect(rhino.connected).toBe(false);
  });

  test("connection refused is a ProtocolError naming the target", async () => {
    const dead = new Rhino({ host: "127.0.0.1", port: 1, connectTimeout: 500 });
    await expect(dead.connect()).rejects.toBeInstanceOf(ProtocolError);
    dead.close();
  });

  test("toRhinoPath converts WSL paths only", () => {
    if (process.platform !== "win32") {
      expect(toRhinoPath("/mnt/d/models/panel.3dm")).toBe("D:\\models\\panel.3dm");
      expect(toRhinoPath("/home/user/x.3dm")).toBe("/home/user/x.3dm");
    } else {
      expect(toRhinoPath("D:\\models\\panel.3dm")).toBe("D:\\models\\panel.3dm");
    }
  });
});
