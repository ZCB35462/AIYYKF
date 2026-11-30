import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    port: 5173,
    strictPort: true,
    proxy: {
      "/api": process.env.AIYYKF_DEV_API_TARGET || "http://127.0.0.1:8765",
      "/health": process.env.AIYYKF_DEV_API_TARGET || "http://127.0.0.1:8765",
    },
  },
});
