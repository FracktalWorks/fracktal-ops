import { Suspense, useRef, useState, useEffect, useMemo } from 'react';
import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { OrbitControls, PerspectiveCamera, Environment, Grid, Center } from '@react-three/drei';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import * as THREE from 'three';
import { cn } from '@/lib/utils';
import { Maximize2, RotateCcw, ZoomIn, ZoomOut, Move3D, Box, Loader2 } from 'lucide-react';

interface ModelProps {
  geometry: THREE.BufferGeometry | null;
}

function Model({ geometry }: ModelProps) {
  const meshRef = useRef<THREE.Mesh>(null);

  useFrame((state) => {
    if (meshRef.current && !geometry) {
      meshRef.current.rotation.y = state.clock.elapsedTime * 0.2;
    }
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
    // Center and scale the loaded geometry
    geometry.computeBoundingBox();
    geometry.computeVertexNormals();
    const box = geometry.boundingBox!;
    const size = new THREE.Vector3();
    box.getSize(size);
    const maxDim = Math.max(size.x, size.y, size.z);
    const scale = 2 / maxDim;

    return (
      <Center>
        <mesh 
          ref={meshRef} 
          geometry={geometry} 
          material={material}
          scale={[scale, scale, scale]}
          castShadow
          receiveShadow
        />
      </Center>
    );
  }

  // Placeholder model when no file is loaded
  return (
    <mesh ref={meshRef} position={[0, 0.5, 0]} castShadow>
      <torusKnotGeometry args={[0.8, 0.3, 128, 32]} />
      <primitive object={material} />
    </mesh>
  );
}

function SceneContent({ geometry }: ModelProps) {
  return (
    <>
      <PerspectiveCamera makeDefault position={[3, 2, 3]} fov={50} />
      <OrbitControls
        enableDamping
        dampingFactor={0.05}
        minDistance={1}
        maxDistance={15}
        maxPolarAngle={Math.PI / 1.5}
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
      <Model geometry={geometry} />
      
      {/* Ground */}
      <Grid
        position={[0, -0.5, 0]}
        args={[10, 10]}
        cellSize={0.5}
        cellThickness={0.5}
        cellColor="#1e293b"
        sectionSize={2}
        sectionThickness={1}
        sectionColor="#334155"
        fadeDistance={12}
        fadeStrength={1}
        followCamera={false}
      />
      
      <Environment preset="city" />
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

interface ModelViewerProps {
  className?: string;
  fileUrl?: string;
  fileName?: string;
}

export function ModelViewer({ className, fileUrl, fileName }: ModelViewerProps) {
  const [geometry, setGeometry] = useState<THREE.BufferGeometry | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [modelStats, setModelStats] = useState<{
    volume: number;
    surface: number;
    boundingBox: [number, number, number];
  } | null>(null);

  useEffect(() => {
    if (fileUrl) {
      setIsLoading(true);
      const loader = new STLLoader();
      
      loader.load(
        fileUrl,
        (loadedGeometry) => {
          loadedGeometry.computeBoundingBox();
          loadedGeometry.computeVertexNormals();
          
          // Calculate stats
          const box = loadedGeometry.boundingBox!;
          const size = new THREE.Vector3();
          box.getSize(size);
          
          // Estimate volume (rough calculation)
          const volume = (size.x * size.y * size.z) / 1000; // cm³
          
          // Estimate surface area from geometry
          const positions = loadedGeometry.getAttribute('position');
          let surfaceArea = 0;
          for (let i = 0; i < positions.count; i += 3) {
            const v0 = new THREE.Vector3(positions.getX(i), positions.getY(i), positions.getZ(i));
            const v1 = new THREE.Vector3(positions.getX(i + 1), positions.getY(i + 1), positions.getZ(i + 1));
            const v2 = new THREE.Vector3(positions.getX(i + 2), positions.getY(i + 2), positions.getZ(i + 2));
            const edge1 = v1.sub(v0);
            const edge2 = v2.sub(v0);
            surfaceArea += edge1.cross(edge2).length() / 2;
          }
          
          setModelStats({
            volume: volume,
            surface: surfaceArea / 100, // cm²
            boundingBox: [size.x, size.y, size.z],
          });
          
          setGeometry(loadedGeometry);
          setIsLoading(false);
        },
        undefined,
        (error) => {
          console.error('Error loading STL:', error);
          setIsLoading(false);
        }
      );
    } else {
      setGeometry(null);
      setModelStats(null);
    }
  }, [fileUrl]);

  return (
    <div className={cn('relative', className)}>
      <div className="card-industrial overflow-hidden h-full">
        {/* Header */}
        <div className="absolute top-4 left-4 right-4 z-10 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-primary/20 backdrop-blur">
              <Box className="h-4 w-4 text-primary" />
            </div>
            {fileName && (
              <span className="text-xs font-mono text-muted-foreground bg-background/60 backdrop-blur px-2 py-1 rounded">
                {fileName}
              </span>
            )}
          </div>
          
          {/* Controls */}
          <div className="flex items-center gap-1 bg-background/60 backdrop-blur rounded-lg p-1">
            <button className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors">
              <RotateCcw className="h-4 w-4" />
            </button>
            <button className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors">
              <ZoomIn className="h-4 w-4" />
            </button>
            <button className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors">
              <ZoomOut className="h-4 w-4" />
            </button>
            <button className="p-1.5 rounded hover:bg-muted/50 text-muted-foreground hover:text-foreground transition-colors">
              <Maximize2 className="h-4 w-4" />
            </button>
          </div>
        </div>

        {/* 3D Canvas */}
        <div className="h-full min-h-[400px]">
          {isLoading && <LoadingSpinner />}
          <Canvas shadows>
            <Suspense fallback={null}>
              <SceneContent geometry={geometry} />
            </Suspense>
          </Canvas>
        </div>

        {/* Stats Overlay */}
        <div className="absolute bottom-4 left-4 right-4 flex items-center justify-between">
          <div className="flex gap-2">
            <div className="rounded-lg bg-background/80 backdrop-blur px-3 py-2 border border-border/50">
              <div className="text-[10px] uppercase tracking-wider text-muted-foreground mb-0.5">Volume</div>
              <div className="text-sm font-mono text-foreground">
                {modelStats ? modelStats.volume.toFixed(1) : '12.4'} cm³
              </div>
            </div>
            <div className="rounded-lg bg-background/80 backdrop-blur px-3 py-2 border border-border/50">
              <div className="text-[10px] uppercase tracking-wider text-muted-foreground mb-0.5">Surface</div>
              <div className="text-sm font-mono text-foreground">
                {modelStats ? modelStats.surface.toFixed(0) : '86'} cm²
              </div>
            </div>
            {modelStats && (
              <div className="rounded-lg bg-background/80 backdrop-blur px-3 py-2 border border-border/50">
                <div className="text-[10px] uppercase tracking-wider text-muted-foreground mb-0.5">Bounding Box</div>
                <div className="text-sm font-mono text-foreground">
                  {modelStats.boundingBox.map(v => v.toFixed(0)).join(' × ')} mm
                </div>
              </div>
            )}
          </div>
          
          <div className="flex items-center gap-2 text-xs text-muted-foreground bg-background/60 backdrop-blur px-2 py-1 rounded">
            <Move3D className="h-3 w-3" />
            <span>Drag to rotate</span>
          </div>
        </div>
      </div>
    </div>
  );
}
