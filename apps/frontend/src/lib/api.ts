import axios from 'axios';

// Ensure the API URL has a fallback to the default localhost 8001 port just in case .env isn't loaded
const API_BASE_URL = import.meta.env.VITE_API_URL || 'http://localhost:8001/api';

const apiClient = axios.create({
  baseURL: API_BASE_URL,
});

export interface SlicerAnalysis {
  geometry: {
    volumeMm3: number;
    surfaceAreaMm2: number;
    boundingBox: number[];
    triangleCount: number;
    isManifold: boolean;
    geometryHash: string;
  };
  slicer: {
    printTimeSeconds: number;
    filamentGrams: number;
    filamentMeters: number;
    massGrams: number;
    layers: number;
    supportVolumeMm3: number;
    infillVolumeMm3: number;
    shellVolumeMm3: number;
  };
}

export interface UploadResponse {
  message: string;
  files: {
    original_name: string;
    stored_name: string;
    url: string;
    size: number;
    analysis: SlicerAnalysis | null;
  }[];
}

/**
 * Uploads an array of 3D model files to the backend endpoint.
 * Accepts: .stl, .step, .stp, .3mf, .obj, .iges, .igs
 * Max file size: 40MB
 * Max files: 50
 * 
 * @param files - Array of File objects to upload
 * @param onUploadProgress - Optional callback for tracking upload progress
 * @returns UploadResponse
 */
export const uploadFiles = async (
  files: File[],
  onUploadProgress?: (progressEvent: any) => void
): Promise<UploadResponse> => {
  if (files.length === 0) {
    throw new Error('No files provided for upload.');
  }

  const formData = new FormData();
  files.forEach((file) => {
    formData.append('files', file);
  });

  const response = await apiClient.post<UploadResponse>('/files/upload', formData, {
    onUploadProgress,
  });

  return response.data;
};
