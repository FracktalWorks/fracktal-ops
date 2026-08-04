import { defineConfig } from "vite";
import react from "@vitejs/plugin-react-swc";
import path from "path";
import { componentTagger } from "lovable-tagger";

// https://vitejs.dev/config/
export default defineConfig(({ mode }) => ({
  server: {
    host: "::",
    port: 8080,
    proxy: {
      // Proxy /slicer-api → slicer-service
      "/slicer-api": {
        target: "http://127.0.0.1:8002",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/slicer-api/, ""),
      },
      // Proxy /pricing-api → pricing-engine on 8004
      "/pricing-api": {
        target: "http://127.0.0.1:8004",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/pricing-api/, ""),
      },
      // Proxy /dfm-api → the DFM engine on 8006 (also serves the public
      // /dfm-check tool's direct calls in dfmCheckerApi.ts). Requires a
      // FracktalWorks/DFM-Engine checkout running locally on this port, or
      // set VITE_DFM_API to bypass this proxy entirely (see .env.example).
      "/dfm-api": {
        target: "http://127.0.0.1:8006",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/dfm-api/, ""),
      },
      // Proxy /api → FastAPI Backend on 8001
      "/api": {
        target: "http://127.0.0.1:8001",
        changeOrigin: true,
      },
    },
  },
  plugins: [react(), mode === "development" && componentTagger()].filter(Boolean),
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
}));


