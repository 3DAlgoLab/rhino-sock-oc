// Tool definitions for the rhino namespace. One tool per rhino-sock-skill
// command (the same set as `python -m rhino_sock_skill`), each speaking
// the wire protocol directly through src/client.ts — no Python involved.
//
// Every execute() returns JSON text on stdout-equivalent: {"status": ...}
// objects, exactly like the Python CLI. Failures (connection refused,
// server-side errors, code-level errors) come back as JSON error objects
// instead of exceptions, so the model sees what Rhino actually said.

import * as fs from "node:fs";
import { Rhino, ExecuteResult, DEFAULT_HOST, DEFAULT_PORT } from "./client.js";

export interface RhinoDefaults {
  host: string;
  port: number;
}

type ToolResult = { content: string; metadata?: Record<string, unknown> };

function json(obj: unknown): string {
  return JSON.stringify(obj, null, 2);
}

function errorJson(message: string, hint?: string): string {
  const out: Record<string, unknown> = { status: "error", message };
  if (hint) out.hint = hint;
  return json(out);
}

const SERVER_HINT =
  "Start rhino_server.py in Rhino's Python editor (Tools → Python Editor → Open → rhino_server.py → Run), then retry. On WSL NAT mode, use the HNS gateway IP (ip route show default → the 'via' address) as host instead of 127.0.0.1.";

const targetOf = (input: Record<string, unknown>, defaults: RhinoDefaults) => ({
  host: typeof input.host === "string" && input.host ? input.host : defaults.host,
  port:
    typeof input.port === "number" && Number.isInteger(input.port)
      ? input.port
      : defaults.port,
});

/**
 * Run a Rhino operation and shape the reply as JSON text. Connection
 * and protocol failures become error JSON with a start-up hint; server
 * command errors are surfaced as-is.
 */
async function withRhino(
  input: Record<string, unknown>,
  defaults: RhinoDefaults,
  fn: (r: Rhino) => Promise<unknown>,
): Promise<ToolResult> {
  const { host, port } = targetOf(input, defaults);
  const r = new Rhino({ host, port });
  try {
    await r.connect();
    const out = await fn(r);
    return { content: json(out) };
  } catch (err) {
    const message = err instanceof Error ? err.message : String(err);
    const looksLikeConnection =
      /cannot connect|timed out|ECONNREFUSED|socket error/i.test(message);
    return {
      content: errorJson(message, looksLikeConnection ? SERVER_HINT : undefined),
      metadata: { status: "error" },
    };
  } finally {
    r.close();
  }
}

function executeResultJson(res: ExecuteResult): Record<string, unknown> {
  const out: Record<string, unknown> = {
    ok: res.ok,
    result: res.result,
    printed_output: res.printedOutput,
  };
  if (!res.ok) out.message = res.message;
  return out;
}

const hostPortFields = {
  host: {
    type: "string",
    description: "Rhino-side host (default 127.0.0.1; on WSL NAT use the HNS gateway IP).",
  },
  port: { type: "integer", description: "Rhino-side port (default 9876)." },
} as const;

export interface ToolDefinition {
  name: string;
  description: string;
  input: Record<string, unknown>;
  execute: (raw: unknown) => Promise<ToolResult>;
}

export function buildTools(defaults: RhinoDefaults): ToolDefinition[] {
  const base = (extra: Record<string, unknown>) => ({
    type: "object",
    properties: { ...hostPortFields, ...extra },
    additionalProperties: false,
  });

  return [
    {
      name: "ping",
      description:
        "Liveness check for the Rhino-side rhino-sock-skill server. Returns rhino_version, python, and time. Use first to confirm Rhino is up and reachable.",
      input: base({}),
      execute: (raw) =>
        withRhino(raw as Record<string, unknown>, defaults, (r) => r.ping()),
    },
    {
      name: "scene",
      description:
        "Document/layer summary: document path, unit system, object count, and per-layer summary.",
      input: base({}),
      execute: (raw) =>
        withRhino(raw as Record<string, unknown>, defaults, (r) =>
          r.sceneInfo(),
        ),
    },
    {
      name: "layers",
      description: "List all layers with object counts and flags.",
      input: base({}),
      execute: async (raw) => {
        const res = await withRhino(raw as Record<string, unknown>, defaults, (r) =>
          r.layers(),
        );
        // layers() returns the array; the CLI wraps it as {count, layers}.
        try {
          const parsed = JSON.parse(res.content);
          if (Array.isArray(parsed)) {
            return { content: json({ count: parsed.length, layers: parsed }) };
          }
        } catch {
          // fall through, return as-is
        }
        return res;
      },
    },
    {
      name: "objects",
      description:
        "List objects with bbox and user text. Glob filters on layer/name, optional id and limit.",
      input: base({
        layer: { type: "string", description: "Glob filter on layer name, e.g. 'Vor*'." },
        name: { type: "string", description: "Glob filter on object name, e.g. 'Web*'." },
        id: { type: "string", description: "Filter by object id." },
        user_text: { type: "boolean", description: "Include user text (default false)." },
        limit: { type: "integer", description: "Max objects to return (default 0 = all)." },
      }),
      execute: (raw) => {
        const input = raw as Record<string, unknown>;
        return withRhino(input, defaults, (r) =>
          r.objects({
            layer: typeof input.layer === "string" ? input.layer : undefined,
            name: typeof input.name === "string" ? input.name : undefined,
            objectId: typeof input.id === "string" ? input.id : undefined,
            userText: input.user_text === true,
            limit: typeof input.limit === "number" ? input.limit : 0,
          }),
        );
      },
    },
    {
      name: "selected",
      description: "Objects currently selected in the viewport.",
      input: base({
        grips: { type: "boolean", description: "Include grip information (default false)." },
      }),
      execute: (raw) => {
        const input = raw as Record<string, unknown>;
        return withRhino(input, defaults, (r) =>
          r.selected(input.grips === true),
        );
      },
    },
    {
      name: "eval",
      description:
        "Run an IronPython code string inside Rhino (execute_code). Assign to `result` to return a value. IronPython 2.7 rules: no f-strings, wrap the payload in one function, rs/sc/Rhino/System/json/time/base64 are pre-injected. Read the rhino-sock-skill skill's AGENTS.md before nontrivial payloads.",
      input: base({
        code: { type: "string", description: "IronPython code to run in Rhino." },
      }),
      execute: async (raw) => {
        const input = raw as Record<string, unknown>;
        if (typeof input.code !== "string" || !input.code) {
          return { content: errorJson("eval needs a non-empty 'code' string.") };
        }
        return withRhino(input, defaults, async (r) =>
          executeResultJson(await r.execute(input.code as string)),
        );
      },
    },
    {
      name: "exec",
      description:
        "Run an IronPython payload in Rhino from a file (read from disk here, then sent as code) or from an inline code string. Same IronPython 2.7 payload rules as eval.",
      input: base({
        code: { type: "string", description: "Inline IronPython code (alternative to file)." },
        file: { type: "string", description: "Path to a payload .py file on this host." },
      }),
      execute: async (raw) => {
        const input = raw as Record<string, unknown>;
        let code: string | undefined;
        if (typeof input.file === "string" && input.file) {
          try {
            code = fs.readFileSync(input.file, "utf-8");
          } catch (err) {
            return {
              content: errorJson(
                `cannot read ${input.file}: ${err instanceof Error ? err.message : String(err)}`,
              ),
            };
          }
        } else if (typeof input.code === "string" && input.code) {
          code = input.code;
        }
        if (code === undefined) {
          return { content: errorJson("exec needs 'code' or 'file'.") };
        }
        return withRhino(input, defaults, async (r) =>
          executeResultJson(await r.execute(code as string)),
        );
      },
    },
    {
      name: "capture",
      description:
        "Capture the active viewport as a JPEG and write it to `path` on this host. View the file to verify geometry visually.",
      input: base({
        path: { type: "string", description: "Output file path on this host, e.g. shot.jpg." },
        max_size: { type: "integer", description: "Max image dimension in pixels (default 1400)." },
      }),
      execute: async (raw) => {
        const input = raw as Record<string, unknown>;
        if (typeof input.path !== "string" || !input.path) {
          return { content: errorJson("capture needs a 'path' output file.") };
        }
        const outPath = input.path;
        return withRhino(input, defaults, async (r) => {
          await r.capture(
            typeof input.max_size === "number" ? input.max_size : 1400,
            outPath,
          );
          return { status: "success", saved: outPath };
        });
      },
    },
    {
      name: "command",
      description:
        "Drive the Rhino command line, e.g. '_-Sphere _Radius=50 _Enter' or '_-ZoomExtents'. The command must be fully scriptable — anything waiting for interactive GUI input will hang Rhino.",
      input: base({
        command: { type: "string", description: "Rhino command-line string." },
        echo: { type: "boolean", description: "Echo the command in the command line (default false)." },
      }),
      execute: async (raw) => {
        const input = raw as Record<string, unknown>;
        if (typeof input.command !== "string" || !input.command) {
          return { content: errorJson("command needs a non-empty 'command' string.") };
        }
        return withRhino(input, defaults, (r) =>
          r.runCommand(input.command as string, input.echo === true),
        );
      },
    },
    {
      name: "open",
      description:
        "Open a .3dm file; it becomes the active document. Path must be visible to the Rhino-side process (on Windows: D:\\... — never /mnt/...).",
      input: base({
        path: { type: "string", description: "Rhino-side path of the .3dm file." },
      }),
      execute: async (raw) => {
        const input = raw as Record<string, unknown>;
        if (typeof input.path !== "string" || !input.path) {
          return { content: errorJson("open needs a 'path'.") };
        }
        return withRhino(input, defaults, (r) =>
          r.openDocument(input.path as string),
        );
      },
    },
    {
      name: "save",
      description:
        "Export the active document to a .3dm file. Path must be visible to the Rhino-side process (on Windows: D:\\...). The in-memory document is left untouched.",
      input: base({
        path: { type: "string", description: "Rhino-side export target path." },
      }),
      execute: async (raw) => {
        const input = raw as Record<string, unknown>;
        if (typeof input.path !== "string" || !input.path) {
          return { content: errorJson("save needs a 'path'.") };
        }
        return withRhino(input, defaults, (r) =>
          r.saveDocument(input.path as string),
        );
      },
    },
  ];
}

export { DEFAULT_HOST, DEFAULT_PORT };
