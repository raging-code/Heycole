import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` serves the page on :5173 and forwards /api (including the live WebSocket) to the dashboard
// server on :8000, so you can edit the page and see it change. `npm run build` writes dist/, which
// `python -m app.dashboard_backend` then serves by itself.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8000", ws: true } },
  },
  build: { outDir: "dist", sourcemap: false },
});
