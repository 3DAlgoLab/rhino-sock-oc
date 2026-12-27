// rhino-sock-oc — OpenCode plugin counterpart of the rhino-sock-skill
// pi capability package (3DAlgoLab/rhino-sock-skill).
//
// Registers the `rhino` tool namespace (rhino_ping, rhino_scene,
// rhino_layers, rhino_objects, rhino_selected, rhino_eval, rhino_exec,
// rhino_capture, rhino_command, rhino_open, rhino_save). Each tool speaks
// the rhino-sock-skill wire protocol (TCP JSON, one command per message,
// connection kept open) directly — no Python subprocess, no MCP.
//
// Requires rhino_server.py running inside Rhino (IronPython 2.7, default
// bind 0.0.0.0:9876 on the Rhino machine).
//
// Configure defaults with plugin options or environment:
//   plugins: [ { "package": "...", "options": { "host": "...", "port": 9876 } } ]
//   RHINO_SOCK_HOST / RHINO_SOCK_PORT

import * as fs from "node:fs";
import * as path from "node:path";
import { fileURLToPath } from "node:url";
import { Plugin, Skill } from "@opencode/plugin";
import { DEFAULT_HOST, DEFAULT_PORT } from "./client.js";
import { buildTools, type RhinoDefaults } from "./tools.js";

/** The companion skill's ID — the same as the directory name it ships in. */
export const SKILL_ID = "rhino-sock-skill";
export const SKILL_DESCRIPTION =
  "Drive a live Rhino 3D CAD instance (Rhino 7 / IronPython 2.7) over one plain TCP JSON socket — query scene/layers/objects, run arbitrary RhinoCommon Python, capture the viewport, open/save .3dm files, and drive Rhino's command line. No MCP, no HTTP. Use when a task must model, inspect, modify, or verify geometry inside a running Rhino, or when the user mentions rhino-sock-skill, rhino_server, .3dm modeling, or the Rhino Python editor.";

/** Directory of the skill bundled with this plugin (package root / skill). */
export function skillDir(): string {
  return path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "skill");
}

function resolveDefaults(options: Record<string, unknown>): RhinoDefaults {
  const host =
    typeof options.host === "string" && options.host
      ? options.host
      : process.env.RHINO_SOCK_HOST || DEFAULT_HOST;
  const portRaw = options.port ?? process.env.RHINO_SOCK_PORT;
  const port =
    typeof portRaw === "number" && Number.isInteger(portRaw)
      ? portRaw
      : typeof portRaw === "string" && /^\d+$/.test(portRaw.trim())
        ? Number(portRaw)
        : DEFAULT_PORT;
  return { host, port };
}

export default Plugin.define({
  id: "rhino-sock",
  async setup(ctx) {
    const defaults = resolveDefaults(
      (ctx.options ?? {}) as Record<string, unknown>,
    );
    // Install the companion skill automatically: register the SKILL.md
    // bundled with this package. If a skill with the same ID is already
    // available (e.g. a skills-directory install), leave it alone.
    await ctx.skill.transform((editor) => {
      if (editor.get(SKILL_ID)) return;
      const skillPath = path.join(skillDir(), "SKILL.md");
      if (!fs.existsSync(skillPath)) return;
      editor.add({
        id: Skill.ID.make(SKILL_ID),
        name: Skill.Name.make(SKILL_ID),
        description: SKILL_DESCRIPTION,
        autoinvoke: true,
        path: Skill.Info.fields.path.make(skillPath),
        content: fs.readFileSync(skillPath, "utf-8"),
      });
    });

    await ctx.tool.transform((editor) => {
      editor.namespace({
        name: "rhino",
        description:
          "Drive a live Rhino 3D CAD instance (Rhino 7 / IronPython 2.7) over one plain TCP JSON socket. Requires rhino_server.py running inside Rhino. See the rhino-sock-skill skill before writing execute_code payloads.",
      });
      for (const tool of buildTools(defaults)) {
        editor.add(tool as never);
      }
    });
  },
});
