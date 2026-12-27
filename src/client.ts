// Wire protocol for rhino-sock-oc (see docs/PROTOCOL.md in the rhino-sock-skill repo).
//
// One TCP connection. The client sends one command as raw UTF-8 JSON:
//
//     {"type": "<command>", "params": {...}}
//
// The server replies with a single JSON object and KEEPS THE CONNECTION
// OPEN. Replies are not length-framed, so the client accumulates recv
// chunks and decodes the first complete JSON object out of the stream.
//
// This is a TypeScript port of the Python client's protocol.py / client.py
// (rhino-sock-skill). Same wire contract, same command set — the only
// difference is the runtime. No Python subprocess, no MCP, no HTTP.

import * as net from "node:net";
import * as fs from "node:fs";
import * as path from "node:path";

export const DEFAULT_HOST = "127.0.0.1";
export const DEFAULT_PORT = 9876;

/** Raised when the wire protocol misbehaves (closed early, timeout, bad JSON). */
export class ProtocolError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "ProtocolError";
  }
}

/** The server replied with {"status": "error", ...}. */
export class RhinoCommandError extends Error {
  readonly command: string;
  readonly reply: Record<string, unknown>;

  constructor(command: string, reply: Record<string, unknown>) {
    super(
      `command ${JSON.stringify(command)} failed: ${String(
        reply.message ?? "unknown error",
      )}`,
    );
    this.name = "RhinoCommandError";
    this.command = command;
    this.reply = reply;
  }
}

export interface RhinoSocketOptions {
  host?: string;
  port?: number;
  /** Idle timeout while waiting for a reply, in milliseconds. */
  timeout?: number;
  /** Connect timeout, in milliseconds. */
  connectTimeout?: number;
}

export class RhinoSocket {
  readonly host: string;
  readonly port: number;
  readonly timeout: number;
  readonly connectTimeout: number;
  private socket: net.Socket | null = null;
  private buffer = "";
  private waiters: Array<() => void> = [];

  constructor(options: RhinoSocketOptions = {}) {
    this.host = options.host ?? DEFAULT_HOST;
    this.port = options.port ?? DEFAULT_PORT;
    this.timeout = options.timeout ?? 120_000;
    this.connectTimeout = options.connectTimeout ?? 10_000;
  }

  get connected(): boolean {
    return this.socket !== null;
  }

  connect(): Promise<this> {
    if (this.socket) return Promise.resolve(this);
    return new Promise((resolve, reject) => {
      const socket = net.createConnection({
        host: this.host,
        port: this.port,
        timeout: this.connectTimeout,
      });
      const onError = (err: Error) => {
        cleanup();
        reject(
          new ProtocolError(
            `cannot connect to ${this.host}:${this.port}: ${err.message}`,
          ),
        );
      };
      const onTimeout = () => {
        cleanup();
        reject(
          new ProtocolError(
            `connect to ${this.host}:${this.port} timed out after ${this.connectTimeout}ms`,
          ),
        );
      };
      const onConnect = () => {
        cleanup();
        socket.setTimeout(0); // per-reply timeouts are managed in send()
        this.socket = socket;
        socket.on("data", (chunk: Buffer) => {
          this.buffer += chunk.toString("utf-8");
          this.notifyWaiters();
        });
        socket.on("error", (err) => {
          this.socket = null;
          this.failWaiters(
            new ProtocolError(`socket error: ${err.message}`),
          );
        });
        socket.on("close", () => {
          this.socket = null;
          this.failWaiters(
            new ProtocolError("connection closed before response"),
          );
        });
        resolve(this);
      };
      const cleanup = () => {
        socket.removeListener("error", onError);
        socket.removeListener("timeout", onTimeout);
        socket.removeListener("connect", onConnect);
      };
      socket.once("error", onError);
      socket.once("timeout", onTimeout);
      socket.once("connect", onConnect);
    });
  }

  close(): void {
    if (this.socket) {
      this.socket.destroy();
      this.socket = null;
    }
    this.buffer = "";
  }

  /** Send one command, return the reply object as-is. */
  async send(
    command: string,
    params: Record<string, unknown> = {},
    timeout?: number,
  ): Promise<Record<string, unknown>> {
    await this.connect();
    const socket = this.socket;
    if (!socket) throw new ProtocolError("not connected");
    const request = JSON.stringify({ type: command, params });
    socket.write(request, "utf-8");
    return this.readReply(socket, timeout ?? this.timeout);
  }

  private notifyWaiters(): void {
    const waiters = this.waiters;
    this.waiters = [];
    for (const wake of waiters) wake();
  }

  private failWaiters(error: Error): void {
    const waiters = this.waiters;
    this.waiters = [];
    for (const wake of waiters) wake();
    // Any pending readReply will see the closed socket and reject itself.
    void error;
  }

  private waitForData(): Promise<void> {
    return new Promise((resolve) => this.waiters.push(resolve));
  }

  /**
   * Accumulate recv chunks until one complete JSON object is in the
   * buffer, then decode it (the server does not close the connection,
   * so never wait for EOF).
   */
  private async readReply(
    socket: net.Socket,
    timeoutMs: number,
  ): Promise<Record<string, unknown>> {
    const deadline = Date.now() + timeoutMs;
    for (;;) {
      try {
        const parsed = JSON.parse(this.buffer);
        if (typeof parsed === "object" && parsed !== null) {
          // One reply per command; anything buffered past it belongs to
          // the next reply only if the server pipelined (it does not).
          this.buffer = "";
          return parsed as Record<string, unknown>;
        }
      } catch {
        // Incomplete JSON so far — wait for more chunks.
      }
      if (!this.socket || this.socket !== socket) {
        throw new ProtocolError("connection closed before response");
      }
      const remaining = deadline - Date.now();
      if (remaining <= 0) {
        throw new ProtocolError(
          `timed out after ${timeoutMs}ms waiting for a reply from ${this.host}:${this.port}`,
        );
      }
      await Promise.race([
        this.waitForData(),
        new Promise<void>((resolve) => setTimeout(resolve, remaining)),
      ]);
    }
  }
}

/** Outcome of an execute_code call. */
export class ExecuteResult {
  readonly ok: boolean;
  readonly result: string;
  readonly printedOutput: unknown[];
  readonly message: string;

  constructor(reply: Record<string, unknown>) {
    this.ok = reply.status === "success";
    this.result = typeof reply.result === "string" ? reply.result : "";
    this.printedOutput = Array.isArray(reply.printed_output)
      ? (reply.printed_output as unknown[])
      : [];
    this.message = typeof reply.message === "string" ? reply.message : "";
  }
}

/**
 * Convert a path on THIS host to the path the Rhino-side process sees.
 *
 * The client may run on a different OS than Rhino. On a WSL2 host,
 * /mnt/d/... maps to D:\... on Windows. Used for every path that the
 * Rhino-side process must open (save_document, open_document). Paths
 * for LOCAL file writes (e.g. capture) stay in host form. On the same
 * OS the path is returned unchanged.
 */
export function toRhinoPath(p: string): string {
  if (process.platform !== "win32" && p.startsWith("/mnt/")) {
    const parts = p.split("/");
    // parts: ['', 'mnt', 'd', ...rest]
    if (parts.length >= 4 && parts[2]!.length === 1) {
      const drive = parts[2]!.toUpperCase();
      const rest = parts.slice(3);
      return `${drive}:\\${rest.join("\\")}`;
    }
  }
  return p;
}

export interface RhinoOptions extends RhinoSocketOptions {}

export class Rhino {
  readonly host: string;
  readonly port: number;
  private readonly sock: RhinoSocket;

  constructor(options: RhinoOptions = {}) {
    this.host = options.host ?? DEFAULT_HOST;
    this.port = options.port ?? DEFAULT_PORT;
    this.sock = new RhinoSocket(options);
  }

  get connected(): boolean {
    return this.sock.connected;
  }

  async connect(): Promise<this> {
    await this.sock.connect();
    return this;
  }

  close(): void {
    this.sock.close();
  }

  async raw(
    command: string,
    params: Record<string, unknown> = {},
  ): Promise<Record<string, unknown>> {
    return this.sock.send(command, params);
  }

  private async require(
    command: string,
    params: Record<string, unknown> = {},
  ): Promise<Record<string, unknown>> {
    const reply = await this.sock.send(command, params);
    if (reply.status !== "success") throw new RhinoCommandError(command, reply);
    return reply;
  }

  /** Liveness check. Returns rhino_version, python, time. */
  ping(): Promise<Record<string, unknown>> {
    return this.require("ping");
  }

  /** Document path, unit system, object count, per-layer summary. */
  sceneInfo(): Promise<Record<string, unknown>> {
    return this.require("scene_info");
  }

  /** All layers with object counts and flags. */
  async layers(): Promise<unknown[]> {
    const reply = await this.require("layers");
    return (reply.layers as unknown[]) ?? [];
  }

  /** Object list with bbox; glob filters on layer/name. */
  objects(options: {
    layer?: string;
    name?: string;
    objectId?: string;
    userText?: boolean;
    limit?: number;
  } = {}): Promise<Record<string, unknown>> {
    const params: Record<string, unknown> = {
      user_text: options.userText ?? false,
      limit: options.limit ?? 0,
    };
    if (options.layer !== undefined) params.layer = options.layer;
    if (options.name !== undefined) params.name = options.name;
    if (options.objectId !== undefined) params.id = String(options.objectId);
    return this.require("objects", params);
  }

  /** Objects currently selected in the viewport. */
  selected(includeGrips = false): Promise<Record<string, unknown>> {
    return this.require("selected", { include_grips: includeGrips });
  }

  /**
   * Run IronPython code inside Rhino (see the rhino-sock-skill skill for
   * payload rules). Return a value by assigning to `result`. Never throws
   * for code-level failures: inspect ExecuteResult.ok / .message /
   * .printedOutput.
   */
  async execute(code: string): Promise<ExecuteResult> {
    const reply = await this.sock.send("execute_code", { code });
    return new ExecuteResult(reply);
  }

  /**
   * Capture the active viewport as JPEG.
   * With path: writes the file and returns the path.
   * Without path: returns the JPEG bytes.
   */
  async capture(maxSize = 1400, outPath?: string): Promise<string | Buffer> {
    const reply = await this.require("capture_viewport", {
      max_size: maxSize,
    });
    const data = Buffer.from(String(reply.data ?? ""), "base64");
    if (outPath) {
      const dir = path.dirname(path.resolve(outPath));
      if (dir && !fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
      fs.writeFileSync(outPath, data);
      return outPath;
    }
    return data;
  }

  /** Open a .3dm file; it becomes the active document. */
  openDocument(p: string): Promise<Record<string, unknown>> {
    return this.require("open_document", { path: toRhinoPath(p) });
  }

  /**
   * Export the active document to a .3dm file. `p` is required and must
   * be a path visible to the Rhino-side process (on Windows: D:\...).
   */
  saveDocument(p: string): Promise<Record<string, unknown>> {
    if (!p) throw new Error("saveDocument requires a target path");
    return this.require("save_document", { path: toRhinoPath(p) });
  }

  /** Drive the Rhino command line (e.g. "_-Sphere _Radius=50 _Enter"). */
  runCommand(command: string, echo = false): Promise<Record<string, unknown>> {
    return this.require("run_command", { command, echo });
  }
}
