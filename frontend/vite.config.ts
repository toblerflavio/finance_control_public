import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  build: { chunkSizeWarningLimit: 1000 }, // local app, one bundle is fine
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" } },
});
