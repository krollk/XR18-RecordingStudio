import { defineConfig } from "vite";
export default defineConfig({
  base: "/static/ui/",
  build: { outDir: "../studio/static/ui", emptyOutDir: true, manifest: "showtime-build.json" },
  server: {
    proxy: {
      "/api": "http://localhost:8080",
      "/ws": { target: "ws://localhost:8080", ws: true },
    },
  },
});
