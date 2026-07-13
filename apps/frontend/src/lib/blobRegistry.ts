const activeBlobUrls = new Set<string>();

if (typeof window !== 'undefined') {
  const originalCreateObjectURL = URL.createObjectURL;
  URL.createObjectURL = function (obj: any) {
    const url = originalCreateObjectURL.call(URL, obj);
    activeBlobUrls.add(url);
    return url;
  };

  const originalRevokeObjectURL = URL.revokeObjectURL;
  URL.revokeObjectURL = function (url: string) {
    originalRevokeObjectURL.call(URL, url);
    activeBlobUrls.delete(url);
  };
}

/**
 * Check if a blob: URL was created in the current page session and has not been revoked.
 */
export function isBlobUrlAlive(url: string | null | undefined): boolean {
  if (!url || !url.startsWith('blob:')) return false;
  return activeBlobUrls.has(url);
}

/**
 * Resolve any model URL to a safe loading source.
 * - Live blob URLs are returned as-is.
 * - Stale blob URLs fall back to the provided fallbackUrl.
 * - Direct Supabase URLs (which fail with 400 Bad Request on private buckets) are rewritten to use the backend file proxy.
 */
export function getCleanModelUrl(
  url: string | null | undefined,
  fallbackUrl?: string | null | undefined
): string | null {
  if (!url) return fallbackUrl || null;

  if (url.startsWith('blob:')) {
    if (isBlobUrlAlive(url)) {
      return url;
    }
    // If it's a stale blob, try the fallbackUrl
    return getCleanModelUrl(fallbackUrl, null);
  }

  if (url.includes('supabase.co')) {
    const filename = url.split('/').pop();
    if (filename) {
      const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';
      return `${BACKEND}/api/files/${filename}`;
    }
  }

  return url;
}

/**
 * A lightweight IndexedDB cache to save raw File objects locally.
 * This allows large 3D models to survive page refreshes even if the backend is down
 * or the upload hasn't finished yet.
 */
export const LocalFileCache = {
  dbName: 'fracktal_file_cache',
  storeName: 'files',
  
  async init(): Promise<IDBDatabase> {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open(this.dbName, 1);
      request.onupgradeneeded = () => {
        if (!request.result.objectStoreNames.contains(this.storeName)) {
          request.result.createObjectStore(this.storeName);
        }
      };
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
  },

  async saveFile(id: string, file: File): Promise<void> {
    try {
      const db = await this.init();
      return new Promise((resolve, reject) => {
        const tx = db.transaction(this.storeName, 'readwrite');
        const store = tx.objectStore(this.storeName);
        store.put(file, id);
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
      });
    } catch (e) {
      console.warn('Failed to save file to IndexedDB', e);
    }
  },

  async getFile(id: string): Promise<File | undefined> {
    try {
      const db = await this.init();
      return new Promise((resolve, reject) => {
        const tx = db.transaction(this.storeName, 'readonly');
        const store = tx.objectStore(this.storeName);
        const request = store.get(id);
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => reject(request.error);
      });
    } catch (e) {
      console.warn('Failed to get file from IndexedDB', e);
      return undefined;
    }
  }
};
