const { existsSync, realpathSync, readFileSync, statSync } = require("node:fs");
const { dirname, join, resolve } = require("node:path");
const { spawnSync } = require("node:child_process");

const valueFor = (name) => {
  const index = process.argv.indexOf(name);
  return index === -1 ? undefined : process.argv[index + 1];
};

const skillPath = valueFor("--skill");
const scriptsValue = valueFor("--scripts");
if (skillPath === undefined || scriptsValue === undefined) {
  process.stderr.write("Usage: --skill <SKILL.md> --scripts <name,name>\n");
  process.exitCode = 1;
  return;
}

let current;
try {
  current = dirname(realpathSync(skillPath));
} catch {
  process.stdout.write(JSON.stringify({ status: "unavailable", reason: `Cannot resolve skill path: ${skillPath}`, nextAction: "Use the absolute path to the invoked SKILL.md." }) + "\n");
  process.exitCode = 2;
  return;
}

let root;
let packageJson;
while (dirname(current) !== current) {
  const candidate = join(current, "package.json");
  if (existsSync(candidate)) {
    const parsed = JSON.parse(readFileSync(candidate, "utf8"));
    if (
      parsed.scripts !== undefined &&
      existsSync(join(current, "scripts", "repository-analysis", "runner-preflight.cjs"))
    ) {
      root = current;
      packageJson = parsed;
      break;
    }
  }
  current = dirname(current);
}

if (root === undefined || packageJson === undefined) {
  process.stdout.write(JSON.stringify({ status: "unavailable", reason: "The invoked skill is not linked to a skills package root.", nextAction: "Install the managed plugin or run from a full source checkout with existing dependencies. A copied skill folder does not include the shared repository-analysis runner." }) + "\n");
  process.exitCode = 2;
  return;
}

const requestedScripts = scriptsValue.split(",").filter(Boolean);
const missingScripts = requestedScripts.filter((name) => packageJson.scripts?.[name] === undefined);
const missingEntryPoints = new Set();
for (const name of requestedScripts) {
  const command = packageJson.scripts[name] ?? "";
  for (const [, path] of command.matchAll(/(?:^|\s)(scripts\/[^\s&|*]+\.ts)(?=\s|$)/g)) {
    if (!statSync(join(root, path), { throwIfNoEntry: false })?.isFile()) {
      missingEntryPoints.add(path);
    }
  }
}
const missingRuntime = !existsSync(join(root, "node_modules", "tsx", "dist", "cli.mjs"));
const missingWrapper = !existsSync(join(root, "scripts", "repository-analysis", "run-node-with-userinfo-preflight.cjs"));
const omen = spawnSync("omen", ["--version"], { encoding: "utf8", timeout: 2_000, killSignal: "SIGKILL" });
const result = {
  status: missingScripts.length === 0 && missingEntryPoints.size === 0 && !missingRuntime && !missingWrapper
    ? "ready"
    : "unavailable",
  root: resolve(root),
  scripts: requestedScripts,
  missingScripts,
  missingEntryPoints: [...missingEntryPoints],
  missingRuntime: missingRuntime ? "tsx is not installed at the skills package root" : undefined,
  missingWrapper: missingWrapper ? "repository-analysis Node wrapper is missing from the skills package root" : undefined,
  omen: omen.error === undefined && omen.status === 0 ? "available" : "unavailable",
  omenDetail: omen.error?.message,
};
process.stdout.write(JSON.stringify(result) + "\n");
process.exitCode = result.status === "ready" ? 0 : 2;
