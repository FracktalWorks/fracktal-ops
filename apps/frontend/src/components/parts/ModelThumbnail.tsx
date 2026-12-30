import { useEffect, useRef, useState, useMemo } from 'react';
import { Box, RotateCcw } from 'lucide-react';
import { cn } from '@/lib/utils';
import * as THREE from 'three';
import { getCleanModelUrl } from '@/lib/blobRegistry';
import { fetchStlBuffer, isTerminalStlError, loadStlSafely, missingFileMessage, StlLoadError } from '@/lib/safeStlLoad';
import { frameThumbnail } from './thumbnailFraming';

interface ModelThumbnailProps {
  modelUrl?: string;
  className?: string;
  rotationDeg?: [number, number, number];
  onClick?: (e: React.MouseEvent<HTMLButtonElement>) => void;
}

// Cache for rendered thumbnails to avoid re-rendering
const thumbnailCache = new Map<string, string>();
// Bounded set of URLs that permanently failed (404 / invalid STL) so we don't
// repeatedly refetch missing files on remounts without leaking memory.
const MAX_TERMINAL_FAILED_URLS = 500;
// Value: the server's reason the file is gone (e.g. deleted under the
// retention policy), shown on the tile, or null.
const terminalFailedUrls = new Map<string, string | null>();

function rememberTerminalFailure(url: string, reason: string | null) {
  if (terminalFailedUrls.size >= MAX_TERMINAL_FAILED_URLS) {
    const oldest = terminalFailedUrls.keys().next().value;
    if (oldest !== undefined) terminalFailedUrls.delete(oldest);
  }
  terminalFailedUrls.set(url, reason);
}

// Render queue to process one at a time and avoid WebGL context issues.
// Previously declared but never actually used -- every thumbnail's
// fetch+parse+render+GPU-readback ran independently and immediately, so
// several parts loading together (the common case: a customer uploads a
// multi-part project) all did their synchronous scene-setup/render/
// toDataURL work back-to-back on the main thread with nothing to spread
// it across frames, which is exactly what "laggy" rendering looks like.
// Also fixed a real bug in this queue itself: `isRendering` used to be
// released synchronously right after calling `task()`, before an async
// task's fetch/parse/render had actually finished -- that never
// serialized anything, it just looked like it did. Now genuinely awaits
// each task before releasing the lock and starting the next.
let isRendering = false;
const renderQueue: Array<() => Promise<void>> = [];

async function processRenderQueue() {
  if (isRendering || renderQueue.length === 0) return;
  isRendering = true;
  const task = renderQueue.shift();
  if (task) {
    await task();
  }
  isRendering = false;
  // Process next in queue after a small delay -- gives the browser a
  // frame to actually paint/respond between renders instead of pegging
  // the main thread through the whole batch.
  if (renderQueue.length > 0) {
    setTimeout(processRenderQueue, 50);
  }
}

// Share a single WebGLRenderer across all thumbnails to prevent "Too many WebGL contexts" crash
let sharedRenderer: THREE.WebGLRenderer | null = null;
function getOrCreateRenderer(): THREE.WebGLRenderer {
  // The browser can take the context away (GPU memory pressure, e.g. several
  // half-million-triangle parts): a renderer that lost it draws nothing, and
  // every thumbnail after it stayed on the spinner (2026-10-26). Start over.
  if (sharedRenderer?.getContext().isContextLost()) {
    sharedRenderer.dispose();
    sharedRenderer = null;
  }
  if (!sharedRenderer) {
    const canvas = document.createElement('canvas');
    canvas.addEventListener('webglcontextlost', (event) => event.preventDefault());
    canvas.width = 256;
    canvas.height = 192;
    sharedRenderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true, // Enable for super smooth curves and edges
      alpha: true,
      preserveDrawingBuffer: true,
      powerPreference: 'low-power',
    });
    sharedRenderer.setSize(256, 192);
    sharedRenderer.setClearColor(0x000000, 0); // Transparent
  }
  return sharedRenderer;
}

export function ModelThumbnail({ modelUrl, className, rotationDeg, onClick }: ModelThumbnailProps) {
  const [thumbnailUrl, setThumbnailUrl] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [hasError, setHasError] = useState(false);
  // Why the file is gone (server detail, e.g. retention policy), shown once on the tile.
  const [missingReason, setMissingReason] = useState<string | null>(null);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  useEffect(() => {
    const cacheKey = modelUrl + (rotationDeg ? `_rot_${rotationDeg.join(',')}` : '');
    const cached = thumbnailCache.get(cacheKey);
    if (cached) {
      setThumbnailUrl(cached);
      // A prior load for a different modelUrl (e.g. before the blob:->
      // persistent URL swap) may have left hasError=true -- clear it so a
      // cache hit for this url always renders instead of silently staying
      // on the error/fallback icon.
      setHasError(false);
      setMissingReason(null);
      setIsLoading(false);
      return;
    }

    const cleanUrl = getCleanModelUrl(modelUrl);
    if (!cleanUrl) {
      setThumbnailUrl(null);
      setHasError(modelUrl ? true : false);
      setMissingReason(null);
      setIsLoading(false);
      return;
    }

    if (terminalFailedUrls.has(cleanUrl)) {
      setThumbnailUrl(null);
      setHasError(true);
      setMissingReason(terminalFailedUrls.get(cleanUrl) ?? null);
      setIsLoading(false);
      return;
    }

    // Load the model directly - STLLoader will handle errors. Deliberately
    // does NOT clear the previous thumbnailUrl here (stale-while-revalidate)
    // -- item.file.url swaps from a blob: URL to the real persistent backend
    // URL once a background upload finishes, which re-triggers this effect
    // for what's visually the same model. Clearing thumbnailUrl on every
    // such swap flashed the already-rendered thumbnail back to a loading
    // spinner for no reason; keeping the last good image visible until the
    // new one is ready removes that flicker. Found live 2026-08-28.
    const loadModel = async () => {
      setIsLoading(true);
      setHasError(false);
      setMissingReason(null);

      // Download now, in parallel with the other parts' downloads; only the
      // GPU render waits its turn. The queue used to hold the download too,
      // so one large file held up every thumbnail behind it.
      const download = fetchStlBuffer(cleanUrl);

      const renderTask = () => loadStlSafely(
        cleanUrl,
        (geometry) => {
          if (!mountedRef.current) {
            geometry.dispose();
            return;
          }

          try {
            // Setup scene
            const scene = new THREE.Scene();
            scene.background = null;
            const camera = new THREE.PerspectiveCamera(45, 256 / 192, 0.1, 1000);

            // Center and scale geometry
            geometry.center();
            geometry.computeVertexNormals();
            geometry.computeBoundingBox();

            // Frame by bounding sphere so chunky parts (cubes, blocks) fit the
            // frame too -- see thumbnailFraming.ts for why the old
            // longest-side scaling cropped them.
            const size = new THREE.Vector3();
            geometry.boundingBox?.getSize(size);
            const framing = frameThumbnail([size.x, size.y, size.z], camera.fov, camera.aspect);
            geometry.scale(framing.scale, framing.scale, framing.scale);

            // Create mesh with high-tech cyan material to match the theme
            const material = new THREE.MeshStandardMaterial({
              color: 0x14b8a6,
              metalness: 0.5,
              roughness: 0.3,
              flatShading: false,
            });
            const mesh = new THREE.Mesh(geometry, material);
            
            if (rotationDeg) {
              // 'ZYX' order matches apps/dfm/checks/orientation.py's own
              // rotation composition (Rz . Ry . Rx) -- Three.js's default
              // Euler order composes the opposite way (Rx . Ry . Rz) and
              // renders a genuinely different pose whenever more than one
              // axis is non-zero. Same fix as ModelViewer.tsx.
              mesh.rotation.set(
                THREE.MathUtils.degToRad(rotationDeg[0]),
                THREE.MathUtils.degToRad(rotationDeg[1]),
                THREE.MathUtils.degToRad(rotationDeg[2]),
                'ZYX'
              );
            }
            
            // Map STL's Z-up to ThreeJS's Y-up
            const group = new THREE.Group();
            group.rotation.x = -Math.PI / 2;
            group.add(mesh);
            scene.add(group);

            // Lighting
            const ambientLight = new THREE.AmbientLight(0xffffff, 0.4);
            scene.add(ambientLight);

            const directionalLight = new THREE.DirectionalLight(0xffffff, 0.8);
            directionalLight.position.set(5, 5, 5);
            scene.add(directionalLight);

            const fillLight = new THREE.DirectionalLight(0x60a5fa, 0.45);
            fillLight.position.set(-5, 3, -5);
            scene.add(fillLight);

            // Camera position (same 3/4 view direction, distance from framing)
            camera.position.set(...framing.cameraPosition);
            camera.lookAt(0, 0, 0);

            // Render using shared renderer
            const r = getOrCreateRenderer();
            r.render(scene, camera);
            if (r.getContext().isContextLost()) {
              // Lost mid-render: the image is blank. Not cached, so the part
              // gets a fresh try next time it is shown.
              throw new Error('WebGL context lost while rendering the thumbnail');
            }

            // Get image data
            const dataUrl = r.domElement.toDataURL('image/png');

            const cacheKey = modelUrl + (rotationDeg ? `_rot_${rotationDeg.join(',')}` : '');

            // Cache it
            thumbnailCache.set(cacheKey, dataUrl);

            if (mountedRef.current) {
              setThumbnailUrl(dataUrl);
              setIsLoading(false);
            }

            // Cleanup
            geometry.dispose();
            material.dispose();
          } catch (err) {
            console.error('Error rendering thumbnail:', err);
            if (mountedRef.current) {
              setHasError(true);
              setIsLoading(false);
            }
          }
        },
        (err) => {
          const isTerminal = isTerminalStlError(err);
          const reason = missingFileMessage(err);
          if (isTerminal) {
            rememberTerminalFailure(cleanUrl, reason);
          } else if (!(err instanceof StlLoadError && err.kind === 'forbidden')) {
            console.warn('Transient STL thumbnail load failure:', err);
          }
          if (mountedRef.current) {
            if (isTerminal) {
              setThumbnailUrl(null);
              setMissingReason(reason);
            }
            setHasError(true);
            setIsLoading(false);
          }
        },
        download,
      );

      // Into the render queue once the file is here (or failed): the queue
      // never waits on the network, so a stalled download holds up nothing.
      const enqueue = () => {
        renderQueue.push(renderTask);
        processRenderQueue();
      };
      download.then(enqueue, enqueue);
    };

    loadModel();
  }, [modelUrl, rotationDeg?.join(',')]);

  return (
    <button
      onClick={onClick}
      title={missingReason ?? undefined}
      className={cn(
        'w-32 h-24 rounded-lg bg-secondary flex items-center justify-center shrink-0 relative overflow-hidden group border border-border/50 hover:border-primary hover:-translate-y-1 transition-all duration-300 cursor-pointer shadow-sm hover:shadow-[0_8px_30px_rgb(242,94,80,0.2)]',
        className
      )}
    >
      {/* HUD viewfinder corner brackets */}
      <div className="hud-corner hud-corner-tl" />
      <div className="hud-corner hud-corner-tr" />
      <div className="hud-corner hud-corner-bl" />
      <div className="hud-corner hud-corner-br" />

      {/* thumbnailUrl takes priority over isLoading (stale-while-revalidate)
          -- item.file.url swaps blob:->persistent mid-lifecycle, which
          re-triggers a load for what's visually the same model; keeping the
          last rendered image up during that reload avoids flashing back to
          a spinner for a model that already rendered fine a moment ago. */}
      {thumbnailUrl ? (
        <img
          src={thumbnailUrl}
          alt="Model preview"
          className="absolute inset-0 w-full h-full object-contain group-hover:scale-110 group-hover:rotate-2 transition-transform duration-500"
        />
      ) : isLoading && !hasError ? (
        <div className="w-6 h-6 border-2 border-gray-500 border-t-transparent rounded-full animate-spin" />
      ) : missingReason ? (
        <span className="flex flex-col items-center gap-1 px-2 text-center">
          <Box className="h-8 w-8 text-muted-foreground" aria-hidden="true" />
          <span className="text-[11px] leading-tight text-muted-foreground">File deleted</span>
          <span className="sr-only">{missingReason}</span>
        </span>
      ) : (
        <Box className="h-12 w-12 text-purple-500 group-hover:text-primary/70 transition-colors" />
      )}
    </button>
  );
}
