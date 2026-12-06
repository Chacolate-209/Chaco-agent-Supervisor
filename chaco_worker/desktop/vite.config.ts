import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

const panelMode =
  (globalThis as { process?: { env?: Record<string, string | undefined> } }).process?.env?.PANEL_MODE === "host"
    ? "host"
    : "worker";

export default defineConfig({
  define: { __PANEL_MODE__: JSON.stringify(panelMode) },
  plugins: [vue()],
  clearScreen: false,
  server: { port: 1420, strictPort: true, watch: { ignored: ["**/src-tauri/**"] } },
});
