import { defineConfig } from "vite";
import react from "@vitejs/plugin-react-swc";
import path from "path";
import { componentTagger } from "lovable-tagger";

// https://vitejs.dev/config/
export default defineConfig(({ mode }) => ({
  server: {
    host: "::",
    port: 8080,
<<<<<<< HEAD
    proxy: {
      // Proxy /slicer-api → slicer-service
      "/slicer-api": {
        target: "http://127.0.0.1:8003",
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
      // /dfm-check tool's direct calls in dfmCheckerApi.ts)
      "/dfm-api": {
        target: "http://127.0.0.1:8005",
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/dfm-api/, ""),
      },
      // Proxy /api → FastAPI Backend on 8001
      "/api": {
        target: "http://127.0.0.1:8001",
        changeOrigin: true,
      },
    },
=======
>>>>>>> 0e844a61 (first commit)
  },
  plugins: [react(), mode === "development" && componentTagger()].filter(Boolean),
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "./src"),
    },
  },
}));
