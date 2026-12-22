import { defineConfig } from "vite";

export default defineConfig({
  build: { rollupOptions: { onwarn(w, next) { if (w.code !== "MODULE_LEVEL_DIRECTIVE") next(w); } }, outDir: "dist", emptyOutDir: true, sourcemap: false, chunkSizeWarningLimit: 900 },
  server: { proxy: { "/api": "http://127.0.0.1:8800", "/enter": "http://127.0.0.1:8800" } },
});
