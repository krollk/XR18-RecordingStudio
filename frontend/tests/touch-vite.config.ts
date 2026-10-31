import { defineConfig } from "vite";
export default defineConfig({
  base: "/",
  build: {
    outDir: "../artifacts/touch/site",
    rollupOptions: { input: "touch-check.html" },
  },
});
