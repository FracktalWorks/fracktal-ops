import { useEffect, useRef, useState, useMemo } from 'react';
import { Box, RotateCcw } from 'lucide-react';
import { cn } from '@/lib/utils';
import * as THREE from 'three';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import { getCleanModelUrl } from '@/lib/blobRegistry';

interface ModelThumbnailProps {
  modelUrl?: string;
  className?: string;
  rotationDeg?: [number, number, number];
  onClick?: (e: React.MouseEvent<HTMLButtonElement>) => void;
}

// Cache for rendered thumbnails to avoid re-rendering
const thumbnailCache = new Map<string, string>();

// Render queue to process one at a time and avoid WebGL context issues
let isRendering = false;
const renderQueue: Array<() => void> = [];

function processRenderQueue() {
  if (isRendering || renderQueue.length === 0) return;
  isRendering = true;
  const task = renderQueue.shift();
  if (task) {
    task();
  }
  isRendering = false;
  // Process next in queue after a small delay
  if (renderQueue.length > 0) {
    setTimeout(processRenderQueue, 50);
  }
}

// Share a single WebGLRenderer across all thumbnails to prevent "Too many WebGL contexts" crash
let sharedRenderer: THREE.WebGLRenderer | null = null;
function getOrCreateRenderer(): THREE.WebGLRenderer {
  if (!sharedRenderer) {
    const canvas = document.createElement('canvas');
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
      return;
    }

    const cleanUrl = getCleanModelUrl(modelUrl);
    if (!cleanUrl) {
      setThumbnailUrl(null);
      setHasError(modelUrl ? true : false);
      return;
    }

    // Load the model directly - STLLoader will handle errors
    const loadModel = async () => {
      setIsLoading(true);
      setHasError(false);

      const loader = new STLLoader();

      loader.load(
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

            const bbox = geometry.boundingBox;
            if (bbox) {
              const size = new THREE.Vector3();
              bbox.getSize(size);
              const maxDim = Math.max(size.x, size.y, size.z);
              if (maxDim > 0) {
                const scale = 1.85 / maxDim; // Scaled up from 1.5 to fill the preview square beautifully
                geometry.scale(scale, scale, scale);
              }
            }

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

            // Camera position
            camera.position.set(1.8, 1.2, 1.8);
            camera.lookAt(0, 0, 0);

            // Render using shared renderer
            const r = getOrCreateRenderer();
            r.render(scene, camera);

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
        undefined,
        (err) => {
          console.error('Error loading STL for thumbnail:', err);
          if (mountedRef.current) {
            setHasError(true);
            setIsLoading(false);
          }
        }
      );
    };

    loadModel();
  }, [modelUrl]);

  return (
    <button
      onClick={onClick}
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

      {isLoading ? (
        <div className="w-6 h-6 border-2 border-gray-500 border-t-transparent rounded-full animate-spin" />
      ) : (
        <>
          {thumbnailUrl && !hasError ? (
            <img
              src={thumbnailUrl}
              alt="Model preview"
              className="absolute inset-0 w-full h-full object-contain group-hover:scale-110 group-hover:rotate-2 transition-transform duration-500"
            />
          ) : (
            <Box className="h-12 w-12 text-purple-500 group-hover:text-primary/70 transition-colors" />
          )}

          {/* 3D View Mini Badge Overlay */}
          {modelUrl && (
            <div className="absolute bottom-1 right-1 rounded-full bg-[#0B342B]/90 backdrop-blur-xs px-2 py-0.5 flex items-center justify-center gap-1 border border-emerald-500/20 transition-all duration-300 group-hover:bg-[#0B342B] group-hover:border-emerald-500/40 shadow-sm">
              <RotateCcw className="h-2.5 w-2.5 text-emerald-400 group-hover:scale-110 transition-transform shadow-[0_0_8px_rgba(52,211,153,0.5)]" />
              <span className="text-[8px] font-mono font-bold tracking-[0.1em] text-emerald-400 uppercase drop-shadow-[0_0_8px_rgba(52,211,153,0.5)]">Flip Card</span>
            </div>
          )}
        </>
      )}
    </button>
  );
}
