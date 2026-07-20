import { Suspense, useRef, useState, useEffect } from 'react';
import { Canvas, useThree, useFrame } from '@react-three/fiber';
import { OrbitControls, GizmoHelper, GizmoViewcube, GizmoViewport, Center, Environment } from '@react-three/drei';
import { Box, Circle, Info } from 'lucide-react';
import { cn } from '@/lib/utils';
import { STLModel, PlaceholderModel } from './STLModel';
import * as THREE from 'three';

interface ThreeModelViewerProps {
  modelUrl?: string;
  className?: string;
  onOrientationChange?: (orientation: string) => void;
}

// Grid floor component
function GridFloor() {
  return (
    <gridHelper
      args={[10, 20, '#333333', '#222222']}
      position={[0, -1.5, 0]}
      rotation={[0, 0, 0]}
    />
  );
}

// Lighting setup
function Lighting() {
  return (
    <>
      <ambientLight intensity={0.4} />
      <directionalLight
        position={[5, 10, 5]}
        intensity={0.8}
        castShadow
        shadow-mapSize={[1024, 1024]}
      />
      <directionalLight position={[-5, 5, -5]} intensity={0.3} />
      <pointLight position={[0, 5, 0]} intensity={0.2} />
    </>
  );
}

// Model with fallback - tries to load STL, falls back to placeholder
function ModelWithFallback({ url, wireframe }: { url?: string; wireframe: boolean }) {
  if (!url) {
    return <PlaceholderModel wireframe={wireframe} />;
  }

  return <STLModel url={url} wireframe={wireframe} />;
}

// Camera controller for orientation changes
function CameraController({ orientation }: { orientation: string }) {
  const { camera } = useThree();
  const targetPosition = useRef(new THREE.Vector3(3, 2, 3));

  useEffect(() => {
    const positions: Record<string, [number, number, number]> = {
      FRONT: [0, 0, 4],
      BACK: [0, 0, -4],
      LEFT: [-4, 0, 0],
      RIGHT: [4, 0, 0],
      TOP: [0, 4, 0.01],
      BOTTOM: [0, -4, 0.01],
    };

    if (positions[orientation]) {
      targetPosition.current.set(...positions[orientation]);
    }
  }, [orientation]);

  useFrame(() => {
    camera.position.lerp(targetPosition.current, 0.05);
    camera.lookAt(0, 0, 0);
  });

  return null;
}

export function ThreeModelViewer({
  modelUrl,
  className,
  onOrientationChange,
}: ThreeModelViewerProps) {
  const [isWireframe, setIsWireframe] = useState(false);
  const [currentOrientation, setCurrentOrientation] = useState('FRONT');

  const handleOrientationClick = (face: string) => {
    setCurrentOrientation(face);
    onOrientationChange?.(face);
  };

  return (
    <div className={cn('relative rounded-lg overflow-hidden', className)}>
      {/* 3D Canvas */}
      <div className="w-full aspect-[4/3] bg-secondary/60">
        <Canvas
          shadows
          camera={{ position: [3, 2, 3], fov: 45 }}
          gl={{ antialias: true, alpha: true }}
          style={{ background: 'transparent' }}
        >
          <Suspense fallback={null}>
            {/* Lighting */}
            <Lighting />

            {/* Grid */}
            <GridFloor />

            {/* Model - Always show placeholder as fallback */}
            <Center>
              <ModelWithFallback url={modelUrl} wireframe={isWireframe} />
            </Center>

            {/* Orbit Controls */}
            <OrbitControls
              enablePan={true}
              enableZoom={true}
              enableRotate={true}
              minDistance={2}
              maxDistance={10}
            />

            {/* Orientation Gizmo */}
            <GizmoHelper alignment="top-right" margin={[80, 80]}>
              <GizmoViewcube
                color="#3a3a3a"
                textColor="#888"
                strokeColor="#555"
                hoverColor="#10b981"
              />
              <group position={[-1.5, -1.5, 0]} scale={0.6}>
                <GizmoViewport axisColors={['#ff3366', '#33ff66', '#3366ff']} labelColor="white" />
              </group>
            </GizmoHelper>

            {/* Camera controller for orientation */}
            <CameraController orientation={currentOrientation} />
          </Suspense>
        </Canvas>
      </div>

      {/* View Mode Controls - Right Side */}
      <div className="absolute right-4 top-1/2 -translate-y-1/2 flex flex-col gap-2 z-10">
        <button
          onClick={() => setIsWireframe(false)}
          className={cn(
            'w-10 h-10 rounded-xl flex items-center justify-center transition-all shadow-sm',
            !isWireframe
              ? 'bg-primary text-primary-foreground shadow-glow scale-105'
              : 'bg-secondary/90 text-muted-foreground hover:bg-secondary hover:text-foreground'
          )}
          title="Solid View"
        >
          <Box className="h-5 w-5" />
        </button>
        <button
          onClick={() => setIsWireframe(true)}
          className={cn(
            'w-10 h-10 rounded-xl flex items-center justify-center transition-all shadow-sm',
            isWireframe
              ? 'bg-primary text-primary-foreground shadow-glow scale-105'
              : 'bg-secondary/90 text-muted-foreground hover:bg-secondary hover:text-foreground'
          )}
          title="Wireframe View"
        >
          <Circle className="h-5 w-5" />
        </button>
      </div>

      {/* Info Button - Bottom Right */}
      <button
        className="absolute bottom-4 right-4 w-10 h-10 rounded-full border border-red-500/50 flex items-center justify-center text-red-500 hover:bg-red-500/10 transition-colors z-10"
        title="Model Info"
      >
        <Info className="h-5 w-5" />
      </button>
    </div>
  );
}
