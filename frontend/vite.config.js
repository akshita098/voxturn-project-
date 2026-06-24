import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The frontend talks to the FastAPI backend. In dev we proxy API paths to the
// backend so the browser can use same-origin relative URLs.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/chat": "http://localhost:8000",
      "/voice-chat": "http://localhost:8000",
      "/orders": "http://localhost:8000",
      "/audio": "http://localhost:8000",
      "/api": "http://localhost:8000",
      // Phase 4: real-time voice WebSocket. `ws: true` upgrades the connection.
      "/ws": { target: "ws://localhost:8000", ws: true },
    },
  },
});
