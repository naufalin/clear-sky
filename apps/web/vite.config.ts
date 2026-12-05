import { defineConfig } from "vite";

export default defineConfig(({ mode }) => ({
  cacheDir: mode === "test" ? "node_modules/.vite-test" : undefined,
  server: {
    proxy: {
      "/api": {
        target: process.env.CLEAR_SKY_API_URL ?? "http://127.0.0.1:8000",
        changeOrigin: false,
      },
    },
  },
}));
