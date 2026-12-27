import { describe, expect, test, beforeEach, afterEach } from "bun:test";
import * as fs from "node:fs";
import * as os from "node:os";
import * as path from "node:path";
import plugin from "../src/index.js";
import { startMockServer, type MockServer } from "./mock-server.js";

// Capture the tools the plugin registers through a minimal fake ctx.
async function loadTools(options: Record<string, unknown> = {}) {
  const tools: Record<string, { execute: (raw: unknown) => Promise<{ content: string }> }> = {};
  const namespaces: string[] = [];
  const fakeCtx = {
    options,
    skill: {
      transform: async () => ({ dispose: async () => {} }),
    },
    tool: {
      transform: async (
        callback: (editor: {
          namespace: (n: { name: string }) => void;
          add: (t: { name: string; execute: unknown }) => void;
        }) => void,
      ) => {
        callback({
          namespace: (n) => namespaces.push(n.name),
          add: (t) => {
            tools[t.name] = t as never;
          },
        });
        return { dispose: async () => {} };
      },
    },
  };
  const setup = plugin.setup as (ctx: unknown) => Promise<unknown>;
  await setup(fakeCtx);
  return { tools, namespaces };
}

describe("rhino-sock plugin tools", () => {
  let mock: MockServer;

  beforeEach(async () => {
    mock = await startMockServer();
  });

  afterEach(async () => {
    await mock.close();
  });

  test("registers the rhino namespace with the full command set", async () => {
    const { tools, namespaces } = await loadTools();
    expect(namespaces).toEqual(["rhino"]);
    expect(Object.keys(tools).sort()).toEqual(
      ["capture", "command", "eval", "exec", "layers", "objects", "open", "ping", "save", "scene", "selected"].sort(),
    );
  });

  test("rhino_ping hits the mock server", async () => {
    const { tools } = await loadTools();
    const out = await tools.ping!.execute({ host: "127.0.0.1", port: mock.port });
    expect(JSON.parse(out.content).pong).toBe(true);
  });

  test("rhino_layers wraps the array as {count, layers}", async () => {
    const { tools } = await loadTools();
    const out = await tools.layers!.execute({ host: "127.0.0.1", port: mock.port });
    const parsed = JSON.parse(out.content);
    expect(parsed.count).toBe(1);
    expect(parsed.layers[0].name).toBe("0");
  });

  test("rhino_eval returns ok + printed_output", async () => {
    const { tools } = await loadTools();
    const out = await tools.eval!.execute({
      host: "127.0.0.1",
      port: mock.port,
      code: "result = 6*7",
    });
    const parsed = JSON.parse(out.content);
    expect(parsed.ok).toBe(true);
    expect(parsed.printed_output).toEqual(["printed 1", "printed 2"]);
  });

  test("rhino_exec reads a payload file", async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rhino-sock-oc-"));
    const file = path.join(dir, "payload.py");
    fs.writeFileSync(file, "result = 40 + 2");
    const { tools } = await loadTools();
    const out = await tools.exec!.execute({ host: "127.0.0.1", port: mock.port, file });
    expect(JSON.parse(out.content).ok).toBe(true);
  });

  test("rhino_capture writes the JPEG file", async () => {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rhino-sock-oc-"));
    const outPath = path.join(dir, "shot.jpg");
    const { tools } = await loadTools();
    const out = await tools.capture!.execute({
      host: "127.0.0.1",
      port: mock.port,
      path: outPath,
    });
    expect(JSON.parse(out.content)).toEqual({ status: "success", saved: outPath });
    expect(fs.readFileSync(outPath, "utf-8")).toBe("fakejpeg");
  });

  test("connection refused returns JSON error with a start-up hint", async () => {
    const { tools } = await loadTools();
    const out = await tools.ping!.execute({ host: "127.0.0.1", port: 1 });
    const parsed = JSON.parse(out.content);
    expect(parsed.status).toBe("error");
    expect(parsed.hint).toContain("rhino_server.py");
  });

  test("plugin options set the default host/port", async () => {
    const { tools } = await loadTools({ host: "127.0.0.1", port: mock.port });
    const out = await tools.ping!.execute({});
    expect(JSON.parse(out.content).pong).toBe(true);
  });
});
