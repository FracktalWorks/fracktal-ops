import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react-swc";
import path from "path";
import { componentTagger } from "lovable-tagger";

// https://vitejs.dev/config/
export default defineConfig(({ mode }) => {
  // Loaded so the /api proxy target can follow VITE_BACKEND_URL instead of a
  // hardcoded port — found live 2026-08-08: any relative `/api/...` fetch
  // (bypassing lib/api.ts's apiClient, which does read VITE_API_URL) was
  // silently proxied to a hardcoded 127.0.0.1:8001 regardless of what the
  // real backend's actual port was, so pointing .env at a different port
  // only fixed half the app's requests.
  const env = loadEnv(mode, process.cwd(), "");
  const backendTarget = env.VITE_BACKEND_URL || "http://127.0.0.1:8001";

  return {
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
        // Proxy /api → FastAPI backend. Defaults to 8001 (unset VITE_BACKEND_URL
        // matches lib/api.ts's own fallback), but follows .env like every other
        // backend-URL reference in this app once set.
        "/api": {
          target: backendTarget,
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
  };
});


