import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("@xterm")) return "vendor-xterm";
          if (id.includes("lucide-react")) return "vendor-icons";
          if (id.includes("d3-") || id.includes("victory-vendor")) return "vendor-d3";
          if (id.includes("recharts")) return "vendor-charts";
          if (id.includes("node_modules")) return "vendor-libs";
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
      "/ws": {
        target: "ws://127.0.0.1:8000",
        ws: true,
      },
    },
  },
});
