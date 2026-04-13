import { useRef, useEffect, useMemo, useState } from 'react';
import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import * as THREE from 'three';

interface STLModelProps {
  url: string;
  wireframe?: boolean;
  color?: string;
}

export function STLModel({ url, wireframe = false, color = '#e0e0e0' }: STLModelProps) {
  const meshRef = useRef<THREE.Mesh>(null);
  const [geometry, setGeometry] = useState<THREE.BufferGeometry | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => { mountedRef.current = false; };
  }, []);

  useEffect(() => {
    if (!url) {
      setError('No URL provided');
      setIsLoading(false);
      return;
    }

    let currentGeometry: THREE.BufferGeometry | null = null;

    const loadModel = () => {
      setIsLoading(true);
      setError(null);

      const loader = new STLLoader();
      
      loader.load(
        url,
        (loadedGeometry) => {
          if (!mountedRef.current) {
            loadedGeometry.dispose();
            return;
          }

          // Center the geometry
          loadedGeometry.center();
          loadedGeometry.computeVertexNormals();
          
          // Compute bounding box for scaling
          loadedGeometry.computeBoundingBox();
          const bbox = loadedGeometry.boundingBox;
          
          if (bbox) {
            const size = new THREE.Vector3();
            bbox.getSize(size);
            const maxDim = Math.max(size.x, size.y, size.z);
            
            if (maxDim > 0) {
              // Scale to fit in a 2-unit box
              const scale = 2 / maxDim;
              loadedGeometry.scale(scale, scale, scale);
            }
          }
          
          currentGeometry = loadedGeometry;
          setGeometry(loadedGeometry);
          setError(null);
          setIsLoading(false);
        },
        (progress) => {
          // Progress callback - could add loading percentage here
        },
        (err) => {
          console.error('Error loading STL:', err);
          if (mountedRef.current) {
            setError('Failed to load model');
            setIsLoading(false);
          }
        }
      );
    };

    loadModel();

    return () => {
      if (currentGeometry) {
        currentGeometry.dispose();
      }
    };
  }, [url]);

  const material = useMemo(() => {
    return new THREE.MeshStandardMaterial({
      color: color,
      wireframe: wireframe,
      flatShading: false,
      metalness: 0.1,
      roughness: 0.6,
      side: THREE.DoubleSide,
    });
  }, [wireframe, color]);

  if (error || !geometry) {
    return null;
  }

  return (
    <mesh ref={meshRef} geometry={geometry} material={material} castShadow receiveShadow />
  );
}

// Fallback placeholder model when no STL is available
export function PlaceholderModel({ wireframe = false }: { wireframe?: boolean }) {
  return (
    <mesh castShadow receiveShadow>
      <boxGeometry args={[1.5, 1.5, 1.5]} />
      <meshStandardMaterial
        color="#e0e0e0"
        wireframe={wireframe}
        metalness={0.1}
        roughness={0.6}
      />
    </mesh>
  );
}
