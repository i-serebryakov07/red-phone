import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const BRIDGE = "http://127.0.0.1:8765";

// The Bridge accepts only its own origin, so the development proxy replaces it.
const proxy = { target: BRIDGE, changeOrigin: true, headers: { origin: BRIDGE } };

export default defineConfig({
  plugins: [react()],
  build: { outDir: "../src/redphone/static", emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: { host: "127.0.0.1", proxy: { "/api": proxy, "/ws": { ...proxy, ws: true } } },
});
