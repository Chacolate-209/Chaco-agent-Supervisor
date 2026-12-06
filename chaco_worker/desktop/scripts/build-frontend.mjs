import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const mode = process.argv[2] === "host" ? "host" : "worker";
const env = { ...process.env, PANEL_MODE: mode };

function run(command) {
  const result = spawnSync(command, { cwd: root, env, stdio: "inherit", shell: true });
  if (result.error) throw result.error;
  if (result.status !== 0) process.exit(result.status ?? 1);
}

run("vue-tsc --noEmit");
run(`vite build --outDir dist-${mode}`);
