import { spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const mode = process.argv[2] === "host" ? "host" : "worker";
const args = ["tauri", "build", "--features", "custom-protocol"];
if (mode === "host") args.push("--config", "src-tauri/tauri.host.conf.json");

const result = spawnSync("npx", args, { cwd: root, stdio: "inherit", shell: true });
if (result.error) throw result.error;
if (result.status !== 0) process.exit(result.status ?? 1);

const source = path.join(root, "src-tauri", "target", "release", process.platform === "win32" ? "chaco-worker-desktop.exe" : "chaco-worker-desktop");
const targetName = mode === "host"
  ? (process.platform === "win32" ? "chaco-panel-host.exe" : "chaco-panel-host")
  : (process.platform === "win32" ? "chaco-worker-standalone.exe" : "chaco-worker-standalone");
const target = path.join(path.dirname(source), targetName);
if (!fs.existsSync(source)) throw new Error(`panel executable not found: ${source}`);
fs.copyFileSync(source, target);
console.log(`[panel:${mode}] ${target}`);
