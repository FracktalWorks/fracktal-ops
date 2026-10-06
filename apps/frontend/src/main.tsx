import "./lib/blobRegistry";
import { createRoot } from "react-dom/client";
import App from "./App.tsx";
import "./index.css";
import { initSentry } from "./lib/sentry";

initSentry();

// Automatically reload the page if a lazy-loaded chunk fails to fetch
// (e.g. after a new deployment where chunk hashes have changed).
// Guarded with sessionStorage to prevent infinite reload loops if the chunk is
// genuinely missing and not just stale.
window.addEventListener('vite:preloadError', () => {
  const HAS_RELOADED_KEY = 'vite_preload_error_reloaded';
  if (!sessionStorage.getItem(HAS_RELOADED_KEY)) {
    sessionStorage.setItem(HAS_RELOADED_KEY, 'true');
    window.location.reload();
  } else {
    // We already reloaded once and it still failed, let it crash to the error boundary
    sessionStorage.removeItem(HAS_RELOADED_KEY);
  }
});

createRoot(document.getElementById("root")!).render(<App />);
