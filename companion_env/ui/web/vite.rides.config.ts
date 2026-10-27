import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Built bundle is committed under dist/rides and served by companion_env/ui/spa.py (images/fonts are served from public/).
export default defineConfig({
  plugins: [react()],
  publicDir: false,
  base: "/",
  build: {
    outDir: "dist/rides",
    emptyOutDir: true,
    assetsDir: "static",
    sourcemap: false,
    rollupOptions: { input: "rides.html" },
  },
  server: { proxy: { "/api": "http://127.0.0.1:8000", "/img": "http://127.0.0.1:8000" } },
});
