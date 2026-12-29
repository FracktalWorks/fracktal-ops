import { Suspense, useRef, useState, useEffect, useMemo } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { OrbitControls, PerspectiveCamera, Environment, Grid, Center, GizmoHelper, GizmoViewcube, GizmoViewport, Html } from '@react-three/drei';
import * as THREE from 'three';
import { cn } from '@/lib/utils';
import { Maximize2, Minimize2, RotateCcw, ZoomIn, ZoomOut, Move3D, Box, Loader2, X } from 'lucide-react';
import { getCleanModelUrl, fileCacheKey } from '@/lib/blobRegistry';
import { loadStlSafely, missingFileMessage } from '@/lib/safeStlLoad';
import { ErrorBoundary } from '@/components/shared/ErrorBoundary';
// ModelMarker/FaceHighlight/MARKER_KIND_COLORS/MARKER_KIND_LABELS moved to
// modelViewerTypes.ts (2026-08-24, code-splitting pass) so callers that only
// need the plain-value/type side don't drag this module's three.js imports
// into their bundle. Re-exported here so anything still importing them from
// ModelViewer.tsx directly keeps working — real callers (DfmCheckPage.tsx)
// were switched to importing from modelViewerTypes.ts directly, since a
// static import of a re-export from *this* module would still force
// bundlers to resolve this whole file.
import type { ModelMarker, FaceHighlight } from './modelViewerTypes';
import { MARKER_KIND_COLORS, MARKER_KIND_LABELS } from './modelViewerTypes';
export type { ModelMarker, FaceHighlight } from './modelViewerTypes';
export { MARKER_KIND_COLORS, MARKER_KIND_LABELS } from './modelViewerTypes';

const DEFAULT_MARKER_COLOR = '#ef4444';
const BASE_MESH_COLOR = '#14b8a6';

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
  highlights?: FaceHighlight[] | null;
}

function Model({ geometry, rotationDeg, markers, transform, highlights }: ModelProps) {
  const groupRef = useRef<THREE.Group>(null);

  useFrame(() => {
    // Removed auto-rotation so user can inspect the static real angle
  });

  // vertexColors drives the per-face solid highlight below -- base color is
  // white so the baked-in vertex colors (teal by default, the highlight
  // color for affected faces) show through unmultiplied.
  const material = useMemo(() => new THREE.MeshStandardMaterial({
    color: '#ffffff',
    vertexColors: true,
    metalness: 0.3,
    roughness: 0.4,
    flatShading: false,
  }), []);

  // Paint the REAL affected triangles directly onto the model surface, not
  // just a nearby point marker -- a per-vertex color attribute on the
  // (non-indexed, STLLoader-produced) geometry, so every face's 3 vertices
  // are exclusively its own and coloring one face can't bleed into a
  // neighbor that happens to share a position. Defaults every vertex to the
  // base teal, then overwrites each highlight group's faces with its own
  // color (more than one group at once, e.g. Mesh Integrity's degenerate
  // faces and non-manifold faces are two distinct defect types that both
  // want their own color simultaneously) -- recomputed whenever the geometry
  // loads or the selected check changes.
  useEffect(() => {
    if (!geometry) return;
    const positionAttr = geometry.getAttribute('position');
    if (!positionAttr) return;
    const vertexCount = positionAttr.count;

    const base = new THREE.Color(BASE_MESH_COLOR);
    const colors = new Float32Array(vertexCount * 3);
    for (let i = 0; i < vertexCount; i++) {
      colors[i * 3] = base.r;
      colors[i * 3 + 1] = base.g;
      colors[i * 3 + 2] = base.b;
    }

    if (highlights && highlights.length > 0) {
      const faceCount = vertexCount / 3;
      for (const group of highlights) {
        // Defensive: a server running older code (schema drift between an
        // in-progress backend deploy and this frontend) can omit the new
        // face-index fields entirely, arriving as undefined/null rather than
        // an empty array -- degrade to "skip this group's highlight"
        // instead of crashing the whole viewer over one missing field.
        if (!Array.isArray(group.faceIndices)) continue;
        const hColor = new THREE.Color(group.color);
        for (const faceIdx of group.faceIndices) {
          if (faceIdx < 0 || faceIdx >= faceCount) continue; // defensive: ignore stale/out-of-range indices
          const base3 = faceIdx * 3;
          for (let v = 0; v < 3; v++) {
            const vi = (base3 + v) * 3;
            colors[vi] = hColor.r;
            colors[vi + 1] = hColor.g;
            colors[vi + 2] = hColor.b;
          }
        }
      }
    }

    geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));
    geometry.attributes.color.needsUpdate = true;
  }, [geometry, highlights]);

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
      //
      // `top` (not `bottom` — drei's naming is inverted from what it sounds
      // like; verified against Center's own source: vAlign = top ? +height/2
      // : bottom ? -height/2 : 0, which pins the box's BOTTOM to y=0 when
      // `top` is set) replaces the previous no-alignment default, which only
      // centered the bounding box vertically. That looked fine for a part
      // whose height happened to be close to the viewer's fixed max-dimension
      // scale, and floated with an obvious gap for anything flatter/wider —
      // the gap size depended on each part's own proportions and, after
      // auto-orient, on which axis became "up", instead of the part actually
      // resting on the grid the way a real build plate would show it.
      <Center cacheKey={rotationDeg ? rotationDeg.join(',') : 'unrotated'} top>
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

  // Placeholder model when no file is loaded -- its own plain material, not
  // the shared vertex-color-driven one above: this geometry has no `color`
  // attribute, and the loaded-file material's base is white specifically to
  // let vertex colors show through, which would just render this flat white.
  return (
    <Center>
      <mesh position={[0, 0, 0]} castShadow>
        <torusKnotGeometry args={[0.8, 0.3, 128, 32]} />
        <meshStandardMaterial color={BASE_MESH_COLOR} metalness={0.3} roughness={0.4} emissive={BASE_MESH_COLOR} emissiveIntensity={0.05} />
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
  highlights?: FaceHighlight[] | null;
}

function SceneContent({ geometry, resetTrigger, zoomInTrigger, zoomOutTrigger, rotationDeg, markers, transform, highlights }: SceneContentProps) {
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
    const size = box.getSize(new THREE.Vector3());
    const maxDim = Math.max(size.x, size.y, size.z);

    // The Model component scales the mesh so its maximum dimension is always 2.
    // So we calculate framing for a maxDim of 2.
    const scaledMaxDim = 2;
    const aspect = canvasSize.width / canvasSize.height;
    const fitDimension = scaledMaxDim / Math.min(1, aspect);
    const distance = Math.max(2.2, fitDimension * 1.7);

    // Keep the camera at a natural angle to keep the model dead-centered and visible
    const camPos = new THREE.Vector3(distance * 0.7, distance * 0.5, distance * 1.1);

    camera.position.copy(camPos);
    camera.near = Math.max(0.01, distance / 100);
    camera.far = Math.max(1000, distance * 10);
    camera.updateProjectionMatrix();

    if (controlsRef.current) {
      controlsRef.current.target.set(0, 0, 0);
      controlsRef.current.update();
    }

    if (isTemp) {
      tempGeometry.dispose();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [geometry, resetTrigger]); // Deliberately omit canvasSize so we don't snap camera on fullscreen resize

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
      <Model geometry={geometry} rotationDeg={rotationDeg} markers={markers} transform={transform} highlights={highlights} />

      {/* Ground — sits a hair below y=0, matching Center's `top` alignment
          above (the model's bottom face lands exactly at y=0 regardless of
          the part's shape or rotation). A tiny epsilon rather than exactly 0
          avoids z-fighting flicker between the grid plane and the model's
          own flat bottom face when they'd otherwise coincide exactly. */}
      <Grid
        position={[0, -0.01, 0]}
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
// Bounded LRU (2026-08-17): this cache had no size cap and no disposal —
// every STL a session ever viewed stayed resident (as a real THREE.
// BufferGeometry, often millions of triangles for real customer files)
// for the lifetime of the tab. A long internal-portal session paging
// through many quotes, or a customer toggling between several uploaded
// parts, grew browser memory without bound. Map preserves insertion
// order, so re-inserting an entry on cache hit (delete + set) doubles as
// "mark most-recently-used" — the oldest entry is always the first key.
const MODEL_CACHE_MAX_ENTRIES = 8;
const modelCache = new Map<string, CachedModelData>();

function cacheModel(key: string, data: CachedModelData) {
  if (modelCache.size >= MODEL_CACHE_MAX_ENTRIES) {
    const oldestKey = modelCache.keys().next().value;
    if (oldestKey !== undefined) {
      modelCache.get(oldestKey)?.geometry.dispose();
      modelCache.delete(oldestKey);
    }
  }
  modelCache.set(key, data);
}

function touchModelCache(key: string): CachedModelData | undefined {
  const cached = modelCache.get(key);
  if (cached) {
    modelCache.delete(key);
    modelCache.set(key, cached);
  }
  return cached;
}

export interface ModelViewerProps {
  className?: string;
  fileUrl?: string;
  fileName?: string;
  materialDensity?: number; // g/cm³ — defaults to PLA (1.24)
  rotationDeg?: [number, number, number];
  markers?: ModelMarker[];
  /** The real affected triangles for the currently-selected check, painted
   * solid onto the model surface alongside the point markers above. */
  highlights?: FaceHighlight[] | null;
  onClose?: () => void;
}

export function ModelViewer({ className, fileUrl, fileName, materialDensity = 1.24, rotationDeg, markers, highlights, onClose }: ModelViewerProps) {
  const [geometry, setGeometry] = useState<THREE.BufferGeometry | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  // The server's reason a file no longer downloads (e.g. deleted under the
  // retention policy), shown in place of the model.
  const [missingReason, setMissingReason] = useState<string | null>(null);
  const [modelStats, setModelStats] = useState<{
    volumeCm3: number;
  } | null>(null);
  const [transform, setTransform] = useState<ModelTransform | null>(null);

  // Triggers to communicate user control clicks to the Canvas Scene
  const [resetTrigger, setResetTrigger] = useState(0);
  const [zoomInTrigger, setZoomInTrigger] = useState(0);
  const [zoomOutTrigger, setZoomOutTrigger] = useState(0);

  const [isFullscreen, setIsFullscreen] = useState(false);
  const [remountKey, setRemountKey] = useState(0);
  const containerRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleFullscreenChange = () => {
      const isFs = !!document.fullscreenElement;
      setIsFullscreen(isFs);
      
      // The browser layout transition out of fullscreen often trips up R3F's ResizeObserver.
      // We force a complete remount of the Canvas wrapper when returning to the normal view
      // to guarantee the WebGL renderer initializes with the exact, final dimensions.
      if (!isFs) {
        setRemountKey(prev => prev + 1);
      }
    };

    document.addEventListener('fullscreenchange', handleFullscreenChange);
    return () => {
      document.removeEventListener('fullscreenchange', handleFullscreenChange);
    };
  }, []);

  // Prevent Dialog/Modal from closing when pressing Esc to exit fullscreen
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      // If we are currently in fullscreen (or just exiting), stop Escape from bubbling up
      // to parent modals (like Radix Dialog) so they don't close simultaneously.
      if (e.key === 'Escape' && document.fullscreenElement) {
        e.stopPropagation();
      }
    };
    document.addEventListener('keydown', handleKeyDown, { capture: true });
    return () => document.removeEventListener('keydown', handleKeyDown, { capture: true });
  }, []);

  const handleFullscreen = () => {
    if (!containerRef.current) return;
    if (!document.fullscreenElement) {
      containerRef.current.requestFullscreen().catch((err) => {
        console.error('Error entering fullscreen:', err);
      });
    } else {
      document.exitFullscreen().catch((err) => {
        console.error('Error exiting fullscreen:', err);
      });
    }
  };

  const handleDoubleClick = (e: React.MouseEvent) => {
    const target = e.target as HTMLElement;
    if (target.closest('button') || target.closest('a') || target.closest('input')) {
      return;
    }
    if (document.fullscreenElement) {
      document.exitFullscreen().catch((err) => {
        console.error('Error exiting fullscreen:', err);
      });
    } else {
      if (containerRef.current) {
        containerRef.current.requestFullscreen().catch((err) => {
          console.error('Error entering fullscreen:', err);
        });
      }
    }
  };

  useEffect(() => {
    // Stale-request guard: if fileUrl changes again before this load's
    // callback fires (e.g. a customer swaps to a different upload before
    // the first one finishes), the cleanup below flips this to false and
    // both the success and error callbacks bail out instead of applying a
    // slower, now-stale load's result on top of the newer file's state.
    let isCurrent = true;
    setMissingReason(null);

    const cleanUrl = getCleanModelUrl(fileUrl);
    if (!cleanUrl) {
      setGeometry(null);
      setModelStats(null);
      setTransform(null);
      return;
    }

    // Keyed without the link's signature: a fresh signature is the same file.
    const cacheKey = fileCacheKey(cleanUrl);

    // Check global cache for instant, zero-delay loading
    if (modelCache.has(cacheKey)) {
      const cached = touchModelCache(cacheKey)!;
      // Evict stale cache entries from before the volumeCm3/transform fields existed
      if (cached.stats && 'volumeCm3' in cached.stats && cached.transform) {
        setGeometry(cached.geometry);
        setModelStats(cached.stats);
        setTransform(cached.transform);
        setIsLoading(false);
        return;
      } else {
        cached.geometry.dispose();
        modelCache.delete(cacheKey);
      }
    }

    setIsLoading(true);

    loadStlSafely(
      cleanUrl,
      (loadedGeometry) => {
        if (!isCurrent) {
          // A newer load has already started (or the component unmounted) —
          // dispose this now-unneeded geometry instead of leaking it, and
          // don't touch state that a fresher load may have already set.
          loadedGeometry.dispose();
          return;
        }
        // Initial compute
        loadedGeometry.computeBoundingBox();
        loadedGeometry.computeVertexNormals();

        // --- Compute REAL volume from original geometry (before scaling) ---
        // Uses signed-volume / divergence-theorem method (same as stlAnalyzer)
        const positions = loadedGeometry.getAttribute('position');
        let realVolumeMm3 = 0;
        for (let i = 0; i < positions.count; i += 3) {
          const x1 = positions.getX(i);
          const y1 = positions.getY(i);
          const z1 = positions.getZ(i);
          const x2 = positions.getX(i + 1);
          const y2 = positions.getY(i + 1);
          const z2 = positions.getZ(i + 1);
          const x3 = positions.getX(i + 2);
          const y3 = positions.getY(i + 2);
          const z3 = positions.getZ(i + 2);

          realVolumeMm3 += (x1 * (y2 * z3 - z2 * y3) + y1 * (z2 * x3 - x2 * z3) + z1 * (x2 * y3 - y2 * x3)) / 6.0;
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

        // Save to global cache — keyed by cacheKey, matching the has()/get() checks above.
        cacheModel(cacheKey, {
          geometry: loadedGeometry,
          stats: stats,
          transform: loadedTransform,
        });

        setModelStats(stats);
        setGeometry(loadedGeometry);
        setTransform(loadedTransform);
        setIsLoading(false);
      },
      (error) => {
        if (!isCurrent) return; // stale load's failure — a newer load is already in flight
        console.error('Error loading STL:', error);
        setMissingReason(missingFileMessage(error));
        setIsLoading(false);
      }
    );

    // Cleanup: mark this effect run's load as no-longer-current the instant
    // fileUrl changes (or the component unmounts) — runs BEFORE the next
    // effect's body, so isCurrent is guaranteed false by the time this
    // load's async callback could still fire late.
    return () => {
      isCurrent = false;
    };
  }, [fileUrl]);

  return (
    <div 
      ref={containerRef} 
      className={cn('relative w-full h-[400px]', className)}
      onDoubleClick={handleDoubleClick}
      onContextMenu={(e) => {
        e.preventDefault();
      }}
    >
      <div className="card-industrial overflow-hidden h-full flex flex-col relative">
        {/* Header */}
        <div className="absolute top-4 left-4 right-4 z-10 flex items-center justify-between gap-4 flex-nowrap pointer-events-auto">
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
              title={isFullscreen ? "Exit Fullscreen" : "Fullscreen"}
              className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors shrink-0"
            >
              {isFullscreen ? <Minimize2 className="h-4 w-4" /> : <Maximize2 className="h-4 w-4" />}
            </button>
            {onClose && (
              <button 
                onClick={() => {
                  if (document.fullscreenElement) {
                    document.exitFullscreen().catch(() => {}).finally(() => {
                      setTimeout(onClose, 50);
                    });
                  } else {
                    onClose();
                  }
                }}
                title="Close Viewer"
                className="p-1.5 rounded hover:bg-destructive/20 text-muted-foreground hover:text-destructive transition-colors shrink-0 border border-border/40 ml-1"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>

        {/* 3D Canvas */}
        <div 
          key={`canvas-wrap-${remountKey}`}
          className="flex-1 min-h-0 w-full relative"
        >
          {isLoading && <LoadingSpinner />}
          {missingReason && !isLoading && (
            <div
              role="status"
              className="absolute inset-0 z-10 flex items-center justify-center p-6 text-center text-sm text-muted-foreground"
            >
              {missingReason}
            </div>
          )}
          {/* Narrow boundary around the 3D content specifically: this renders
              arbitrary user-uploaded geometry, a realistic crash site (a
              malformed/adversarial STL producing NaN vertices, degenerate
              bounding boxes, etc). Keyed on fileUrl so switching to a
              different file remounts the boundary and gives it a fresh
              chance instead of staying tripped forever from a previous
              file's crash. A viewer-only fallback keeps the rest of the page
              (header, controls, stats block) intact instead of losing the
              whole ModelViewer to the app-wide boundary in App.tsx. */}
          <ErrorBoundary
            key={fileUrl ?? 'none'}
            fallback={
              <div className="absolute inset-0 flex items-center justify-center bg-card/80 backdrop-blur-sm">
                <div className="flex flex-col items-center gap-2 text-center px-4">
                  <Box className="h-8 w-8 text-muted-foreground" />
                  <p className="text-sm text-muted-foreground">
                    Couldn't render the 3D preview for this file.
                  </p>
                </div>
              </div>
            }
          >
            {/* touchAction none: on phones a drag rotates the model instead of scrolling the page. */}
            <Canvas shadows style={{ width: '100%', height: '100%', touchAction: 'none' }}>
              <Suspense fallback={null}>
                <SceneContent
                  geometry={geometry}
                  rotationDeg={rotationDeg}
                  markers={markers}
                  transform={transform}
                  highlights={highlights}
                  resetTrigger={resetTrigger}
                  zoomInTrigger={zoomInTrigger}
                  zoomOutTrigger={zoomOutTrigger}
                />
              </Suspense>
            </Canvas>
          </ErrorBoundary>
        </div>

        {/* Stats Block */}
        <div className="border-t border-border/40 bg-card px-4 pt-4 pb-5 flex flex-wrap justify-center gap-3 items-center shrink-0 z-10">
          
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
