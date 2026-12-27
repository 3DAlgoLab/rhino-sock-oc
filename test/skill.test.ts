import { describe, expect, test } from "bun:test";
import * as fs from "node:fs";
import * as path from "node:path";
import plugin, { SKILL_ID, skillDir } from "../src/index.js";

// Capture what the plugin registers through a minimal fake ctx, the
// same way plugin.test.ts does for tools.
async function loadSkillRegistration(preexisting: boolean) {
  const added: unknown[] = [];
  const fakeCtx = {
    options: {},
    skill: {
      transform: async (
        callback: (editor: {
          get: (id: string) => unknown;
          add: (skill: unknown) => void;
        }) => void,
      ) => {
        callback({
          get: (id) => (preexisting && id === SKILL_ID ? { id } : undefined),
          add: (skill) => added.push(skill),
        });
        return { dispose: async () => {} };
      },
    },
    tool: {
      transform: async () => ({ dispose: async () => {} }),
    },
  };
  const setup = plugin.setup as (ctx: unknown) => Promise<unknown>;
  await setup(fakeCtx);
  return added;
}

describe("skill auto-registration", () => {
  test("the bundled skill directory ships a SKILL.md", () => {
    expect(fs.existsSync(path.join(skillDir(), "SKILL.md"))).toBe(true);
    expect(fs.existsSync(path.join(skillDir(), "AGENTS.md"))).toBe(true);
    expect(fs.existsSync(path.join(skillDir(), "rhino_server.py"))).toBe(true);
  });

  test("registers the bundled skill when none exists yet", async () => {
    const added = await loadSkillRegistration(false);
    expect(added.length).toBe(1);
    const skill = added[0] as {
      id: string;
      name: string;
      description: string;
      autoinvoke: boolean;
      path: string;
      content: string;
    };
    expect(skill.id).toBe(SKILL_ID);
    expect(skill.name).toBe(SKILL_ID);
    expect(skill.autoinvoke).toBe(true);
    expect(skill.path.endsWith(path.join("skill", "SKILL.md"))).toBe(true);
    expect(skill.content).toContain("name: rhino-sock-skill");
    expect(skill.description).toContain("Rhino 7");
  });

  test("does not duplicate a skill that is already available", async () => {
    const added = await loadSkillRegistration(true);
    expect(added).toEqual([]);
  });
});
