// Mock Rhino-side server speaking the rhino-sock-skill wire protocol:
// keeps connections open, handles many commands per connection, echoes
// large payloads, and reports errors for unknown commands. Mirrors
// tests/test_protocol.py in the rhino-sock-skill repo.

import * as net from "node:net";

export interface MockServer {
  port: number;
  commandsSeen: string[];
  close(): Promise<void>;
}

export function startMockServer(options: { chunkReplies?: boolean; failCommands?: Set<string> } = {}): Promise<MockServer> {
  const chunkReplies = options.chunkReplies ?? true;
  const failCommands = options.failCommands ?? new Set<string>();
  const commandsSeen: string[] = [];
  const sockets = new Set<net.Socket>();

  const server = net.createServer((socket) => {
    sockets.add(socket);
    socket.on("close", () => sockets.delete(socket));
    let buffer = "";
    socket.on("data", (chunk) => {
      buffer += chunk.toString("utf-8");
      for (;;) {
        let cmd: { type?: string; params?: Record<string, unknown> };
        try {
          cmd = JSON.parse(buffer);
        } catch {
          break; // incomplete JSON so far
        }
        if (typeof cmd !== "object" || cmd === null || typeof cmd.type !== "string") break;
        const type: string = cmd.type;
        buffer = "";
        commandsSeen.push(type);
        const reply = failCommands.has(type)
          ? { status: "error", message: `mock failure for ${type}` }
          : respond({ type, params: cmd.params });
        const payload = JSON.stringify(reply);
        if (chunkReplies && payload.length > 4) {
          // Split the reply across two writes so the client's
          // accumulate-until-complete-JSON path is exercised.
          const half = Math.floor(payload.length / 2);
          socket.write(payload.slice(0, half));
          setTimeout(() => {
            if (!socket.destroyed) socket.write(payload.slice(half));
          }, 5);
        } else {
          socket.write(payload);
        }
        break;
      }
    });
  });

  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      resolve({
        port: (server.address() as net.AddressInfo).port,
        commandsSeen,
        close: () =>
          new Promise<void>((done) => {
            for (const s of sockets) s.destroy();
            server.close(() => done());
          }),
      });
    });
  });
}

function respond(cmd: { type: string; params?: Record<string, unknown> }): Record<string, unknown> {
  const t = cmd.type;
  const p = cmd.params ?? {};
  switch (t) {
    case "ping":
      return { status: "success", pong: true };
    case "scene_info":
      return { status: "success", object_count: 1, layers: [] };
    case "layers":
      return { status: "success", layers: [{ id: 0, name: "0" }] };
    case "objects":
      return { status: "success", count: 0, objects: [] };
    case "selected":
      return { status: "success", count: 0, objects: [] };
    case "execute_code": {
      const code = typeof p.code === "string" ? p.code : "";
      if (code.includes("boom")) {
        return {
          status: "error",
          message: "Traceback: boom",
          printed_output: ["pre-crash line"],
        };
      }
      if (code.includes("big")) {
        return { status: "success", result: "x".repeat(2_000_000), printed_output: [] };
      }
      return {
        status: "success",
        result: `ok:${code.trim().slice(0, 40)}`,
        printed_output: ["printed 1", "printed 2"],
      };
    }
    case "capture_viewport":
      return {
        status: "success",
        format: "jpeg",
        width: 10,
        height: 10,
        data: Buffer.from("fakejpeg").toString("base64"),
      };
    case "save_document":
      return { status: "success", path: "x.3dm" };
    case "open_document":
      return { status: "success", path: String(p.path ?? "") };
    case "run_command":
      return { status: "success", command: String(p.command ?? "") };
    default:
      return { status: "error", message: `Unknown command type: ${t}` };
  }
}
