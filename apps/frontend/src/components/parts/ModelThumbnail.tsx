import { useEffect, useRef, useState, useMemo } from 'react';
import { Box } from 'lucide-react';
import { cn } from '@/lib/utils';
import * as THREE from 'three';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';

interface ModelThumbnailProps {
  modelUrl?: string;
  className?: string;
  onClick?: () => void;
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

// Single shared renderer instance - created lazily and disposed when not needed
let sharedRenderer: THREE.WebGLRenderer | null = null;

function getOrCreateRenderer(): THREE.WebGLRenderer {
  if (!sharedRenderer) {
    const canvas = document.createElement('canvas');
    canvas.width = 128;
    canvas.height = 128;
    sharedRenderer = new THREE.WebGLRenderer({ 
      canvas,
      antialias: false, // Disable for performance
      alpha: false,
      preserveDrawingBuffer: true,
      powerPreference: 'low-power',
    });
    sharedRenderer.setSize(128, 128);
    sharedRenderer.setClearColor(0x2a2a2a, 1);
  }
  return sharedRenderer;
}

export function ModelThumbnail({ modelUrl, className, onClick }: ModelThumbnailProps) {
  const [thumbnailUrl, setThumbnailUrl] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [hasError, setHasError] = useState(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  useEffect(() => {
    if (!modelUrl) {
      setThumbnailUrl(null);
      setHasError(false);
      return;
    }

    // Check cache first
    if (thumbnailCache.has(modelUrl)) {
      setThumbnailUrl(thumbnailCache.get(modelUrl)!);
      return;
    }

    // Load the model directly - STLLoader will handle errors
    const loadModel = async () => {
      setIsLoading(true);
      setHasError(false);

      const loader = new STLLoader();
      
      loader.load(
        modelUrl,
        (geometry) => {
          if (!mountedRef.current) {
            geometry.dispose();
            return;
          }

          try {
            // Setup scene
            const scene = new THREE.Scene();
            scene.background = new THREE.Color(0x2a2a2a);
            const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 1000);
            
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
                const scale = 1.5 / maxDim;
                geometry.scale(scale, scale, scale);
              }
            }

            // Create mesh with basic material for better visibility
            const material = new THREE.MeshPhongMaterial({
              color: 0xcccccc,
              specular: 0x111111,
              shininess: 50,
            });
            const mesh = new THREE.Mesh(geometry, material);
            scene.add(mesh);

            // Lighting
            const ambientLight = new THREE.AmbientLight(0xffffff, 0.5);
            scene.add(ambientLight);
            const directionalLight = new THREE.DirectionalLight(0xffffff, 0.8);
            directionalLight.position.set(2, 3, 2);
            scene.add(directionalLight);
            const backLight = new THREE.DirectionalLight(0xffffff, 0.3);
            backLight.position.set(-2, -1, -2);
            scene.add(backLight);

            // Camera position
            camera.position.set(1.8, 1.2, 1.8);
            camera.lookAt(0, 0, 0);

            // Render using shared renderer
            const r = getOrCreateRenderer();
            r.render(scene, camera);

            // Get image data
            const dataUrl = r.domElement.toDataURL('image/png');
            
            // Cache it
            thumbnailCache.set(modelUrl, dataUrl);
            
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
        'w-16 h-16 rounded-lg bg-[#2a2a2a] flex items-center justify-center shrink-0',
        'hover:bg-[#333] transition-colors cursor-pointer overflow-hidden',
        className
      )}
    >
      {isLoading ? (
        <div className="w-6 h-6 border-2 border-gray-500 border-t-transparent rounded-full animate-spin" />
      ) : thumbnailUrl && !hasError ? (
        <img 
          src={thumbnailUrl} 
          alt="Model preview"
          className="w-full h-full object-contain"
        />
      ) : (
        <Box className="h-8 w-8 text-gray-500" />
      )}
    </button>
  );
}
