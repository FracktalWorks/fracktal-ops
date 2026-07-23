import { Suspense, useRef, useState, useEffect, useMemo } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { OrbitControls, PerspectiveCamera, Environment, Grid, Center, GizmoHelper, GizmoViewcube, GizmoViewport } from '@react-three/drei';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import * as THREE from 'three';
import { cn } from '@/lib/utils';
import { Maximize2, RotateCcw, ZoomIn, ZoomOut, Move3D, Box, Loader2, X } from 'lucide-react';
import { getCleanModelUrl } from '@/lib/blobRegistry';

interface ModelProps {
  geometry: THREE.BufferGeometry | null;
  rotationDeg?: [number, number, number];
}

function Model({ geometry, rotationDeg }: ModelProps) {
  const groupRef = useRef<THREE.Group>(null);

  useFrame(() => {
    // Removed auto-rotation so user can inspect the static real angle
  });

  const material = useMemo(() => new THREE.MeshStandardMaterial({
    color: '#14b8a6',
    metalness: 0.3,
    roughness: 0.4,
    emissive: '#14b8a6',
    emissiveIntensity: 0.05,
    flatShading: false,
  }), []);

  if (geometry) {
    // Show the loaded geometry at its real physical size
    geometry.computeBoundingBox();
    geometry.computeVertexNormals();

    const rotationRad: [number, number, number] = rotationDeg 
      ? [
          THREE.MathUtils.degToRad(rotationDeg[0]),
          THREE.MathUtils.degToRad(rotationDeg[1]),
          THREE.MathUtils.degToRad(rotationDeg[2])
        ]
      : [0, 0, 0];

    return (
      <Center top>
        <group ref={groupRef} rotation={[-Math.PI / 2, 0, 0]}>
          <mesh
            geometry={geometry}
            material={material}
            rotation={rotationRad}
            castShadow
            receiveShadow
          />
        </group>
      </Center>
    );
  }

  // Placeholder model when no file is loaded
  return (
    <Center>
      <mesh position={[0, 0, 0]} castShadow>
        <torusKnotGeometry args={[0.8, 0.3, 128, 32]} />
        <primitive object={material} />
      </mesh>
    </Center>
  );
}


interface SceneContentProps {
  geometry: THREE.BufferGeometry | null;
  resetTrigger: number;
  zoomInTrigger: number;
  zoomOutTrigger: number;
  rotationDeg?: [number, number, number];
  minimal?: boolean;
}

function SceneContent({ geometry, resetTrigger, zoomInTrigger, zoomOutTrigger, rotationDeg, minimal = false }: SceneContentProps) {
  const controlsRef = useRef<any>(null);
  const { camera, size: canvasSize } = useThree();

  useEffect(() => {
    let tempGeometry = geometry;
    let isTemp = false;

    if (!tempGeometry) {
      tempGeometry = new THREE.TorusKnotGeometry(0.8, 0.3, 128, 32);
      isTemp = true;
    }

    tempGeometry.computeBoundingBox();
    const box = tempGeometry.boundingBox!.clone();
    const center = new THREE.Vector3(0, 0, 0); // Always target [0, 0, 0] since <Center> centers both models visually at origin
    const size = box.getSize(new THREE.Vector3());
    const maxDim = Math.max(size.x, size.y, size.z);

    // The Model component scales the mesh so its maximum dimension is always 2.
    // So we calculate framing for a maxDim of 2.
    const scaledMaxDim = 2;
    const aspect = canvasSize.width / canvasSize.height;
    const fitDimension = scaledMaxDim / Math.min(1, aspect);
    const distance = Math.max(1.5, fitDimension * 1.8);

    // Keep the camera at a natural angle to keep the model centered and visible
    const camPos = new THREE.Vector3(center.x + distance * 0.6, center.y + distance * 0.5, center.z + distance * 0.6);

    camera.position.copy(camPos);
    camera.near = Math.max(0.01, distance / 100);
    camera.far = Math.max(1000, distance * 10);
    camera.updateProjectionMatrix();

    if (controlsRef.current) {
      controlsRef.current.target.set(center.x, center.y, center.z);
      controlsRef.current.update();
    }

    if (isTemp) {
      tempGeometry.dispose();
    }
  }, [geometry, camera, canvasSize.width, canvasSize.height, resetTrigger]);

  // Zoom In Effect
  useEffect(() => {
    if (zoomInTrigger === 0) return;
    if (controlsRef.current) {
      const target = controlsRef.current.target;
      const dir = camera.position.clone().sub(target);
      // Move camera 20% closer to target (1.25x zoom)
      camera.position.copy(target).addScaledVector(dir, 0.8);
      controlsRef.current.update();
    }
  }, [zoomInTrigger]);

  // Zoom Out Effect
  useEffect(() => {
    if (zoomOutTrigger === 0) return;
    if (controlsRef.current) {
      const target = controlsRef.current.target;
      const dir = camera.position.clone().sub(target);
      // Move camera 25% further from target (0.8x zoom)
      camera.position.copy(target).addScaledVector(dir, 1.25);
      controlsRef.current.update();
    }
  }, [zoomOutTrigger]);

  return (
    <>
      <PerspectiveCamera makeDefault position={[3, 2, 3]} fov={50} />
      <OrbitControls
        makeDefault
        ref={controlsRef}
        enableDamping
        dampingFactor={0.05}
        minDistance={0.5}
        maxDistance={50}
      />

      {/* Lighting */}
      <ambientLight intensity={0.5} />
      <directionalLight 
        position={[5, 5, 5]} 
        intensity={1.2} 
        castShadow
        shadow-mapSize={[2048, 2048]}
      />
      <directionalLight position={[-5, 3, -5]} intensity={0.4} color="#60a5fa" />
      <pointLight position={[0, 5, 0]} intensity={0.3} color="#14b8a6" />

      {/* Model */}
      <Model geometry={geometry} rotationDeg={rotationDeg} />

      {/* Ground */}
      <Grid
        position={[0, 0, 0]}
        args={[500, 500]}
        cellSize={10}
        cellThickness={1}
        cellColor="#1e293b"
        sectionSize={50}
        sectionThickness={1.5}
        sectionColor="#334155"
        fadeDistance={400}
        fadeStrength={1}
        followCamera={false}
      />

      <Environment preset="city" />

      {/* 3D View Cube / Gizmo */}
      {!minimal && (
        <GizmoHelper
          alignment="bottom-right"
          margin={[60, 60]}
        >
          <GizmoViewcube
            color="rgba(168, 85, 247, 0.2)"
            strokeColor="#ff007f"
            textColor="#ff007f"
            hoverColor="rgba(34, 211, 238, 0.4)"
            opacity={0.8}
            font="900 24px sans-serif"
          />
          {/* Offset the viewport so it doesn't overlap the cube's text */}
          <group position={[-1.5, -1.5, 0]} scale={0.6}>
            <GizmoViewport axisColors={['#ff3366', '#33ff66', '#3366ff']} labelColor="white" />
          </group>
        </GizmoHelper>
      )}
    </>
  );
}

function LoadingSpinner() {
  return (
    <div className="absolute inset-0 flex items-center justify-center bg-card/80 backdrop-blur-sm z-10">
      <div className="flex flex-col items-center gap-3">
        <Loader2 className="h-8 w-8 text-primary animate-spin" />
        <span className="text-sm text-muted-foreground">Loading model...</span>
      </div>
    </div>
  );
}

// Global cache for loaded model geometries and stats to enable instant viewing
interface CachedModelData {
  geometry: THREE.BufferGeometry;
  stats: {
    volumeCm3: number;
  };
}
const modelCache = new Map<string, CachedModelData>();

export interface ModelViewerProps {
  className?: string;
  fileUrl: string;
  fileName?: string;
  materialDensity?: number; // g/cm³ — defaults to PLA (1.24)
  rotationDeg?: [number, number, number];
  onClose?: () => void;
  minimal?: boolean;
  size?: 'small' | 'large';
}

export function ModelViewer({ className, fileUrl, fileName, materialDensity = 1.24, rotationDeg, onClose, minimal = false, size = 'large' }: ModelViewerProps) {
  const [geometry, setGeometry] = useState<THREE.BufferGeometry | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [modelStats, setModelStats] = useState<{
    volumeCm3: number;
  } | null>(null);

  // Triggers to communicate user control clicks to the Canvas Scene
  const [resetTrigger, setResetTrigger] = useState(0);
  const [zoomInTrigger, setZoomInTrigger] = useState(0);
  const [zoomOutTrigger, setZoomOutTrigger] = useState(0);

  const containerRef = useRef<HTMLDivElement>(null);

  const handleFullscreen = () => {
    if (!containerRef.current) return;
    if (!document.fullscreenElement) {
      containerRef.current.requestFullscreen().catch((err) => {
        console.error('Error entering fullscreen:', err);
      });
    } else {
      document.exitFullscreen();
    }
  };

  const handleDoubleClick = (e: React.MouseEvent) => {
    if (document.fullscreenElement) {
      const target = e.target as HTMLElement;
      if (target.closest('button') || target.closest('a') || target.closest('input')) {
        return;
      }
      document.exitFullscreen().catch((err) => {
        console.error('Error exiting fullscreen:', err);
      });
    }
  };

  useEffect(() => {
    // Force a resize event after the CSS flip animation (500ms) completes.
    // This fixes a bug where React Three Fiber's ResizeObserver measures a near-zero width 
    // when mounting during a 3D rotateY transform, causing the model to stay tiny and off-center.
    const t = setTimeout(() => {
      window.dispatchEvent(new Event('resize'));
    }, 550);
    return () => clearTimeout(t);
  }, []);

  useEffect(() => {
    const cleanUrl = getCleanModelUrl(fileUrl);
    if (!cleanUrl) {
      setGeometry(null);
      setModelStats(null);
      return;
    }

    // Check global cache for instant, zero-delay loading
    if (modelCache.has(cleanUrl)) {
      const cached = modelCache.get(cleanUrl)!;
      // Evict stale cache entries from before the volumeCm3 change
      if (cached.stats && 'volumeCm3' in cached.stats) {
        setGeometry(cached.geometry);
        setModelStats(cached.stats);
        setIsLoading(false);
        return;
      } else {
        modelCache.delete(cleanUrl);
      }
    }

    setIsLoading(true);
    const loader = new STLLoader();
    
    loader.load(
      cleanUrl,
      (loadedGeometry) => {
        // Initial compute
        loadedGeometry.computeBoundingBox();
        loadedGeometry.computeVertexNormals();

        // --- Compute REAL volume from original geometry (before scaling) ---
        // Uses signed-volume / divergence-theorem method (same as stlAnalyzer)
        const positions = loadedGeometry.getAttribute('position');
        let realVolumeMm3 = 0;
        for (let i = 0; i < positions.count; i += 3) {
          const p1 = new THREE.Vector3(positions.getX(i), positions.getY(i), positions.getZ(i));
          const p2 = new THREE.Vector3(positions.getX(i + 1), positions.getY(i + 1), positions.getZ(i + 1));
          const p3 = new THREE.Vector3(positions.getX(i + 2), positions.getY(i + 2), positions.getZ(i + 2));
          realVolumeMm3 += p1.dot(p2.clone().cross(p3)) / 6.0;
        }
        realVolumeMm3 = Math.abs(realVolumeMm3);
        const realVolumeCm3 = realVolumeMm3 / 1000; // mm³ → cm³

        // --- Now scale geometry for 3D viewer display ---
        const box = loadedGeometry.boundingBox!;
        const sizeDim = new THREE.Vector3();
        box.getSize(sizeDim);
        const maxDim = Math.max(sizeDim.x, sizeDim.y, sizeDim.z);
        const targetSize = 2; // world units to fit in viewer
        const scale = maxDim > 0 ? targetSize / maxDim : 1;

        loadedGeometry.scale(scale, scale, scale);
        loadedGeometry.center();
        loadedGeometry.computeBoundingBox();
        loadedGeometry.computeVertexNormals();

        const stats = {
          volumeCm3: parseFloat(realVolumeCm3.toFixed(2)),
        };

        // Save to global cache — keyed by cleanUrl, matching the has()/get() checks above.
        modelCache.set(cleanUrl, {
          geometry: loadedGeometry,
          stats: stats,
        });

        setModelStats(stats);
        setGeometry(loadedGeometry);
        setIsLoading(false);
      },
      undefined,
      (error) => {
        console.error('Error loading STL:', error);
        setIsLoading(false);
      }
    );
  }, [fileUrl]);

  return (
    <div 
      ref={containerRef} 
      className={cn('relative w-full h-[400px]', className)}
      onDoubleClick={handleDoubleClick}
    >
      <div className="card-industrial overflow-hidden h-full flex flex-col bg-[#0a0a0a] relative">
        {/* Header (Floating over canvas) */}
        {!minimal && (
          <div className="absolute top-4 left-4 right-14 z-10 flex items-start justify-between gap-2 pointer-events-none flex-wrap sm:flex-nowrap">
            <div className="flex items-center gap-2 pointer-events-auto">
              <div className="flex items-center rounded-lg bg-background/80 backdrop-blur-md border border-border/50 shadow-lg overflow-hidden">
                {onClose && (
                  <button 
                    onClick={onClose}
                    className="p-2 hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors border-r border-border/50"
                    title="Close 3D View"
                  >
                    <X className="h-4 w-4" />
                  </button>
                )}
                <div className="p-2 bg-primary/20 flex items-center justify-center">
                  <Box className="h-4 w-4 text-primary" />
                </div>
              </div>
              {fileName && (
                <span className="text-xs font-mono text-muted-foreground bg-background/80 backdrop-blur-md px-3 py-2 rounded-lg border border-border/50 shadow-lg truncate max-w-[100px] sm:max-w-[200px]">
                  {fileName}
                </span>
              )}
            </div>
            
            {/* Controls */}
            <div className="flex items-center gap-1 bg-background/80 backdrop-blur-md border border-border/50 rounded-lg p-1 pointer-events-auto shadow-lg">
              <button 
                onClick={() => setResetTrigger(prev => prev + 1)}
                title="Reset View"
                className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors"
              >
                <RotateCcw className="h-4 w-4" />
              </button>
              <button 
                onClick={() => setZoomInTrigger(prev => prev + 1)}
                title="Zoom In"
                className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors"
              >
                <ZoomIn className="h-4 w-4" />
              </button>
              <button 
                onClick={() => setZoomOutTrigger(prev => prev + 1)}
                title="Zoom Out"
                className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors"
              >
                <ZoomOut className="h-4 w-4" />
              </button>
              <button 
                onClick={handleFullscreen}
                title="Fullscreen"
                className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors"
              >
                <Maximize2 className="h-4 w-4" />
              </button>
            </div>
          </div>
        )}

        {/* 3D Canvas Area */}
        <div className="relative flex-1 w-full min-h-[300px]">
          {isLoading && <LoadingSpinner />}
          <Canvas shadows style={{ width: '100%', height: '100%' }}>
            <Suspense fallback={null}>
              <SceneContent 
                geometry={geometry} 
                rotationDeg={rotationDeg}
                resetTrigger={resetTrigger}
                zoomInTrigger={zoomInTrigger}
                zoomOutTrigger={zoomOutTrigger}
                minimal={minimal}
              />
            </Suspense>
          </Canvas>
        </div>

        {/* Stats Block (Footer) */}
        {!minimal && (
          <div className="border-t border-border/10 bg-background/20 p-4 flex justify-center items-center gap-3">
            {onClose && (
              <button
                onClick={onClose}
                className="flex items-center gap-2 rounded-lg bg-background/80 backdrop-blur-md border border-border/50 px-4 py-2.5 text-muted-foreground shadow-sm hover:bg-muted/50 hover:text-foreground transition-colors"
                title="Flip back to details"
              >
                <RotateCcw className="h-4 w-4" />
                <span className="text-[10px] uppercase tracking-wider font-medium">Flip Card</span>
              </button>
            )}

            <div className="rounded-lg bg-background/80 backdrop-blur-md border border-border/50 px-4 py-2 text-center shadow-sm">
              <div className="text-[10px] uppercase tracking-wider text-muted-foreground mb-0.5">Volume</div>
              <div className="text-sm font-mono text-foreground whitespace-nowrap">
                {modelStats ? modelStats.volumeCm3.toFixed(2) : '—'} cm³
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
