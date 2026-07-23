import { Suspense, useRef, useState, useEffect, useMemo } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { OrbitControls, PerspectiveCamera, Environment, Grid, Center, GizmoHelper, GizmoViewcube, GizmoViewport, Html } from '@react-three/drei';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import * as THREE from 'three';
import { cn } from '@/lib/utils';
import { Maximize2, RotateCcw, ZoomIn, ZoomOut, Move3D, Box, Loader2 } from 'lucide-react';
import { getCleanModelUrl } from '@/lib/blobRegistry';

/** A marker to plot on the model, e.g. a DFM check's problem location. */
export interface ModelMarker {
  /** Raw mm coordinates — same frame as the original loaded STL geometry (pre-scale, pre-center). */
  position: [number, number, number];
  color?: string;
  kind?: 'thin-wall' | 'overhang' | 'cavity' | 'hole' | 'degenerate-face' | 'narrow-opening' | 'sharp-corner' | 'bridge' | 'trapped-overhang' | 'warping-risk';
  label?: string;
  radius?: number;
}

// Every kind gets its own color and plain-English name — 'hole' and
// 'degenerate-face' used to share a color with 'thin-wall' (all mapped to the
// same red), so a Mesh Integrity marker and a Wall Thickness marker were
// visually indistinguishable. Exported so callers can render a legend instead
// of expecting the color to be self-explanatory on its own.
export const MARKER_KIND_COLORS: Record<NonNullable<ModelMarker['kind']>, string> = {
  'thin-wall': '#ef4444',
  overhang: '#f59e0b',
  cavity: '#a855f7',
  hole: '#dc2626',
  'degenerate-face': '#ec4899',
  'narrow-opening': '#0ea5e9',
  'sharp-corner': '#84cc16',
  bridge: '#f472b6',
  'trapped-overhang': '#b91c1c',
  'warping-risk': '#fbbf24',
};
export const MARKER_KIND_LABELS: Record<NonNullable<ModelMarker['kind']>, string> = {
  'thin-wall': 'Thin wall',
  overhang: 'Overhang',
  cavity: 'Trapped cavity',
  hole: 'Hole',
  'degenerate-face': 'Degenerate face',
  'narrow-opening': 'Narrow opening',
  'sharp-corner': 'Sharp corner',
  bridge: 'Bridge span',
  'trapped-overhang': 'Trapped overhang',
  'warping-risk': 'Warping risk',
};
const DEFAULT_MARKER_COLOR = '#ef4444';

/** Scale + center-offset applied to the loaded geometry, captured once at
 * load time so a marker's raw mm location can be put through the exact same
 * transform as the mesh's own vertices (see ModelViewer's load callback). */
export interface ModelTransform {
  scale: number;
  /** Pre-scale bounding-box center, in the original raw mm frame. */
  preScaleCenter: THREE.Vector3;
}

function toLocalPosition(raw: [number, number, number], transform?: ModelTransform | null): [number, number, number] {
  if (!transform) return raw;
  const { scale, preScaleCenter } = transform;
  return [
    (raw[0] - preScaleCenter.x) * scale,
    (raw[1] - preScaleCenter.y) * scale,
    (raw[2] - preScaleCenter.z) * scale,
  ];
}

interface ModelProps {
  geometry: THREE.BufferGeometry | null;
  rotationDeg?: [number, number, number];
  markers?: ModelMarker[];
  transform?: ModelTransform | null;
}

function Model({ geometry, rotationDeg, markers, transform }: ModelProps) {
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

    // Order matters here, not just the angles: apps/dfm's auto_orient composes
    // its rotation matrix as Rz . Ry . Rx (checks/orientation.py's
    // _rotation_matrix -- rx applied to the mesh first, then ry, then rz) and
    // scores overhang/z-height against THAT composed pose. Three.js's default
    // Euler order 'XYZ' composes as Rx . Ry . Rz instead (z applied first) --
    // the OPPOSITE order. Whenever a candidate has more than one non-zero axis
    // (the common case: both the hull-face and the 45-degree-grid candidates
    // routinely combine rx and ry), 'XYZ' silently renders a genuinely
    // different 3D orientation than the one the backend actually verified as
    // low-overhang -- which is exactly the "sloppy"/tilted-looking mismatch.
    // 'ZYX' is the Three.js order whose decomposition formula matches Rz.Ry.Rx
    // exactly, so this reproduces the backend's pose bit-for-bit.
    const rotationEuler = new THREE.Euler(
      THREE.MathUtils.degToRad(rotationDeg?.[0] ?? 0),
      THREE.MathUtils.degToRad(rotationDeg?.[1] ?? 0),
      THREE.MathUtils.degToRad(rotationDeg?.[2] ?? 0),
      'ZYX'
    );

    return (
      // cacheKey forces drei's Center to recompute its centering offset.
      // Center's own useLayoutEffect only re-runs when its OWN props change
      // (top/left/.../cacheKey) — it has no idea the mesh's rotation changed,
      // since that lives on a child <group> several levels down. Without
      // this, auto-orient's rotation (which arrives asynchronously, after
      // the DFM report finishes — later than the model's first render)
      // visually rotates the mesh but Center keeps applying the offset it
      // computed for the PRE-rotation bounding box, so the model ends up
      // floating/dipping relative to the grid instead of resting on it.
      <Center top cacheKey={rotationDeg ? rotationDeg.join(',') : 'unrotated'}>
        <group ref={groupRef} rotation={[-Math.PI / 2, 0, 0]}>
          {/* rotationDeg lives on this inner group (not the mesh) so markers,
              rendered as siblings of the mesh here, inherit the exact same
              two-stage rotation (fixed Z-up→Y-up conversion on the outer
              group, then the auto-orient rotation here) without duplicating
              the rotation math per-marker. */}
          <group rotation={rotationEuler}>
            <mesh
              geometry={geometry}
              material={material}
              castShadow
              receiveShadow
            />
            {markers?.map((m, i) => {
              const pos = toLocalPosition(m.position, transform);
              // Default radius is derived from the model's own scale (mm -> local
              // units), not a fixed local-unit constant -- a fixed constant made
              // markers balloon into oversized blobs on large parts (e.g. a 170mm
              // model rendered a 0.035-local-unit sphere as a ~3mm real-world dot)
              // and vanish on tiny ones. 0.5mm real-world radius reads as a small,
              // precise point regardless of part size; clamped so it never becomes
              // imperceptible or comically large at the extremes.
              const scaleAwareRadius = transform ? THREE.MathUtils.clamp(0.5 * transform.scale, 0.006, 0.045) : 0.035;
              const radius = m.radius ?? scaleAwareRadius;
              const color = m.color ?? MARKER_KIND_COLORS[m.kind ?? 'thin-wall'] ?? DEFAULT_MARKER_COLOR;
              return (
                <group key={i} position={pos}>
                  {/* Slightly larger dark sphere behind the colored one so the
                      marker reads as a distinct "pinned point" against the
                      teal model regardless of viewing angle/lighting, instead
                      of a flat dot that can blend into the surface. */}
                  <mesh renderOrder={0}>
                    <sphereGeometry args={[radius * 1.4, 12, 12]} />
                    <meshBasicMaterial color="#0a0a0a" transparent opacity={0.85} depthTest={false} />
                  </mesh>
                  <mesh renderOrder={1}>
                    <sphereGeometry args={[radius, 12, 12]} />
                    <meshBasicMaterial color={color} depthTest={false} />
                  </mesh>
                  {m.label && (
                    <Html distanceFactor={8} zIndexRange={[10, 0]}>
                      <div className="px-1.5 py-0.5 rounded bg-background/90 border border-border text-[10px] font-mono text-foreground whitespace-nowrap">
                        {m.label}
                      </div>
                    </Html>
                  )}
                </group>
              );
            })}
          </group>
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
  markers?: ModelMarker[];
  transform?: ModelTransform | null;
}

function SceneContent({ geometry, resetTrigger, zoomInTrigger, zoomOutTrigger, rotationDeg, markers, transform }: SceneContentProps) {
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
      <Model geometry={geometry} rotationDeg={rotationDeg} markers={markers} transform={transform} />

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
  transform: ModelTransform;
}
const modelCache = new Map<string, CachedModelData>();

export interface ModelViewerProps {
  className?: string;
  fileUrl?: string;
  fileName?: string;
  materialDensity?: number; // g/cm³ — defaults to PLA (1.24)
  rotationDeg?: [number, number, number];
  markers?: ModelMarker[];
  onClose?: () => void;
}

export function ModelViewer({ className, fileUrl, fileName, materialDensity = 1.24, rotationDeg, markers, onClose }: ModelViewerProps) {
  const [geometry, setGeometry] = useState<THREE.BufferGeometry | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [modelStats, setModelStats] = useState<{
    volumeCm3: number;
  } | null>(null);
  const [transform, setTransform] = useState<ModelTransform | null>(null);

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
    const cleanUrl = getCleanModelUrl(fileUrl);
    if (!cleanUrl) {
      setGeometry(null);
      setModelStats(null);
      setTransform(null);
      return;
    }

    // Check global cache for instant, zero-delay loading
    if (modelCache.has(cleanUrl)) {
      const cached = modelCache.get(cleanUrl)!;
      // Evict stale cache entries from before the volumeCm3/transform fields existed
      if (cached.stats && 'volumeCm3' in cached.stats && cached.transform) {
        setGeometry(cached.geometry);
        setModelStats(cached.stats);
        setTransform(cached.transform);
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
        const size = new THREE.Vector3();
        box.getSize(size);
        const maxDim = Math.max(size.x, size.y, size.z);
        const targetSize = 2; // world units to fit in viewer
        const scale = maxDim > 0 ? targetSize / maxDim : 1;
        // Captured BEFORE .scale()/.center() mutate the geometry, so a
        // marker's raw mm location (same frame as this box) can be put
        // through the identical (L - preScaleCenter) * scale transform the
        // mesh's own vertices go through — see toLocalPosition() above.
        const preScaleCenter = box.getCenter(new THREE.Vector3());

        loadedGeometry.scale(scale, scale, scale);
        loadedGeometry.center();
        loadedGeometry.computeBoundingBox();
        loadedGeometry.computeVertexNormals();

        const stats = {
          volumeCm3: parseFloat(realVolumeCm3.toFixed(2)),
        };
        const loadedTransform: ModelTransform = { scale, preScaleCenter };

        // Save to global cache — keyed by cleanUrl, matching the has()/get() checks above.
        modelCache.set(cleanUrl, {
          geometry: loadedGeometry,
          stats: stats,
          transform: loadedTransform,
        });

        setModelStats(stats);
        setGeometry(loadedGeometry);
        setTransform(loadedTransform);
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
      <div className="card-industrial overflow-hidden h-full flex flex-col relative">
        {/* Header */}
        <div className="absolute top-6 left-4 right-16 z-10 flex items-center justify-between gap-4 flex-nowrap">
          <div className="flex items-center gap-2 shrink-0 min-w-0">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/20 backdrop-blur shrink-0">
              <Box className="h-4 w-4 text-primary" />
            </div>
            {fileName && (
              <span className="text-xs font-mono text-muted-foreground bg-background/60 backdrop-blur px-2 py-1 rounded truncate max-w-[80px] sm:max-w-[180px]">
                {fileName}
              </span>
            )}
          </div>
          
          {/* Controls */}
          <div className="flex items-center gap-1 bg-background/60 backdrop-blur rounded-lg p-1 shrink-0 flex-nowrap">
            <button 
              onClick={() => setResetTrigger(prev => prev + 1)}
              title="Reset View"
              className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors shrink-0"
            >
              <RotateCcw className="h-4 w-4" />
            </button>
            <button 
              onClick={() => setZoomInTrigger(prev => prev + 1)}
              title="Zoom In"
              className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors shrink-0"
            >
              <ZoomIn className="h-4 w-4" />
            </button>
            <button 
              onClick={() => setZoomOutTrigger(prev => prev + 1)}
              title="Zoom Out"
              className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors shrink-0"
            >
              <ZoomOut className="h-4 w-4" />
            </button>
            <button 
              onClick={handleFullscreen}
              title="Fullscreen"
              className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors shrink-0"
            >
              <Maximize2 className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* 3D Canvas */}
        <div className="flex-1 min-h-0 w-full relative">
          {isLoading && <LoadingSpinner />}
          <Canvas shadows style={{ width: '100%', height: '100%' }}>
            <Suspense fallback={null}>
              <SceneContent
                geometry={geometry}
                rotationDeg={rotationDeg}
                markers={markers}
                transform={transform}
                resetTrigger={resetTrigger}
                zoomInTrigger={zoomInTrigger}
                zoomOutTrigger={zoomOutTrigger}
              />
            </Suspense>
          </Canvas>
        </div>

        {/* Stats Block */}
        <div className="border-t border-border/40 bg-card px-4 pt-4 pb-5 flex flex-wrap justify-center gap-3 items-center shrink-0 z-10">
          
          {onClose && (
            <button
              onClick={onClose}
              className="flex items-center gap-2 rounded-lg bg-background/60 border border-border/50 px-3 py-2 text-muted-foreground shadow-sm hover:bg-muted/50 hover:text-foreground transition-colors"
              title="Flip back to details"
            >
              <RotateCcw className="h-4 w-4" />
              <span className="text-[10px] uppercase tracking-wider font-medium">Flip Card</span>
            </button>
          )}

          <div className="rounded-lg bg-background/60 border border-border/50 px-3 py-2 text-center shadow-sm">
            <div className="text-[10px] uppercase tracking-wider text-muted-foreground mb-0.5">Volume</div>
            <div className="text-sm font-mono text-foreground whitespace-nowrap">
              {modelStats ? modelStats.volumeCm3.toFixed(2) : '—'} cm³
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
