import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdirSync, mkdtempSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";

const runner = join(process.cwd(), "scripts/repository-analysis/runner-preflight.cjs");

const entryPoint = "scripts/repository-analysis/maintenance-risk-survey.ts";
const fixture = (options: { runtime?: boolean; script?: boolean; sentinel?: boolean; wrapper?: boolean; entryPoint?: boolean } = {}) => {
  const root = mkdtempSync(join(tmpdir(), "runner-preflight-"));
  const skill = join(root, "skills", "maintenance-risk", "SKILL.md");
  mkdirSync(join(root, "skills", "maintenance-risk"), { recursive: true });
  writeFileSync(skill, "# fixture\n");
  writeFileSync(join(root, "package.json"), JSON.stringify({ scripts: options.script === false ? {} : { "maintenance-risk:survey": `node scripts/repository-analysis/run-node-with-userinfo-preflight.cjs node_modules/tsx/dist/cli.mjs ${entryPoint}` } }));
  if (options.sentinel !== false) {
    mkdirSync(join(root, "scripts", "repository-analysis"), { recursive: true });
    writeFileSync(join(root, "scripts", "repository-analysis", "runner-preflight.cjs"), "");
    if (options.entryPoint !== false) writeFileSync(join(root, entryPoint), "");
    if (options.wrapper !== false) writeFileSync(join(root, "scripts", "repository-analysis", "run-node-with-userinfo-preflight.cjs"), "");
  }
  if (options.runtime !== false) mkdirSync(join(root, "node_modules", "tsx", "dist"), { recursive: true });
  if (options.runtime !== false) writeFileSync(join(root, "node_modules", "tsx", "dist", "cli.mjs"), "");
  return { root, skill };
};

const run = (skill: string) => {
  const result = spawnSync(process.execPath, [runner, "--skill", skill, "--scripts", "maintenance-risk:survey"], { encoding: "utf8" });
  return JSON.parse(result.stdout);
};

test("preflight resolves a junctioned skill to its package runner", () => {
  const { root, skill } = fixture();
  const link = join(tmpdir(), `runner-preflight-link-${Date.now()}-${Math.random()}`);
  symlinkSync(join(root, "skills", "maintenance-risk"), link, "junction");
  const result = run(join(link, "SKILL.md"));
  assert.equal(result.status, "ready");
  assert.equal(result.root, root);
  assert.ok(result.omen === "available" || result.omen === "unavailable");
});

test("preflight reports missing scripts and runtime without installing anything", () => {
  const missingScript = run(fixture({ script: false }).skill);
  assert.equal(missingScript.status, "unavailable");
  assert.deepEqual(missingScript.missingScripts, ["maintenance-risk:survey"]);

  const missingRuntime = run(fixture({ runtime: false }).skill);
  assert.equal(missingRuntime.status, "unavailable");
  assert.match(missingRuntime.missingRuntime, /tsx/);

  const missingWrapper = run(fixture({ wrapper: false }).skill);
  assert.equal(missingWrapper.status, "unavailable");
  assert.match(missingWrapper.missingWrapper, /wrapper/);
});

test("preflight rejects a copied skill under an unrelated lookalike package", () => {
  const result = run(fixture({ sentinel: false }).skill);
  assert.equal(result.status, "unavailable");
  assert.match(result.reason, /not linked/);
});
test("preflight rejects a named script whose entry point is missing", () => {
  const result = run(fixture({ entryPoint: false }).skill);
  assert.equal(result.status, "unavailable");
  assert.deepEqual(result.missingEntryPoints, [entryPoint]);
});
