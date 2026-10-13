const activeBlobUrls = new Set<string>();

if (typeof window !== 'undefined') {
  try {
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
  } catch (err) {
    // URL.createObjectURL is read-only in JSDOM/Vitest environments, ignore.
  }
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
 * - Backend file-proxy URLs (`.../api/files/<name>`) are rewritten onto the CURRENT VITE_BACKEND_URL host,
 *   regardless of which host they were originally stored against. upload.py bakes an absolute URL into
 *   UploadedFile.fileUrl (and from there into QuoteLineItem/OrderItem.folderPath) at upload time using
 *   whatever host served that request -- a record uploaded before a backend migration (e.g. Render -> Cloud
 *   Run) has the OLD host baked in forever otherwise, and would 404/503 rather than resolve to wherever the
 *   file actually lives today. Keying off the `/api/files/` path shape (not the host) makes this self-healing
 *   across any future backend migration too.
 * - The path after `/api/files/` (e.g. `quote/<sha>.stl`) and its query are kept whole: the query is the
 *   backend's signature (`?exp=&sig=`, over the full key), and a file link without it is refused.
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

  const BACKEND = import.meta.env.VITE_BACKEND_URL || 'http://localhost:8001';
  const marker = url.indexOf('/api/files/');
  if (marker !== -1) {
    return `${BACKEND}${url.slice(marker)}`;
  }

  if (
    url.startsWith('uploads/') ||
    (!url.startsWith('http') && url.toLowerCase().endsWith('.stl'))
  ) {
    const filename = url.split('/').pop();
    if (filename) {
      return `${BACKEND}/api/files/${filename}`;
    }
  }

  return url;
}

/**
 * Cache key for a model link: the link without its signature, so the same file
 * fetched again under a fresh signature is still a cache hit.
 */
export function fileCacheKey(url: string): string {
  return url.startsWith('blob:') ? url : url.split('#')[0].split('?')[0];
}

/**
 * A signed file link that downloads under the customer's own file name
 * (the backend's `name` parameter) instead of the storage hash.
 */
export function withDownloadName(url: string, name: string | null | undefined): string {
  if (!name || !url.includes('/api/files/')) return url;
  return `${url}${url.includes('?') ? '&' : '?'}name=${encodeURIComponent(name)}`;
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
    if (typeof window === 'undefined' || typeof indexedDB === 'undefined') {
      throw new Error('IndexedDB is not supported or defined in this environment');
    }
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
      // Proactively evict stale or excess files before saving a new one
      await this.evictOldFiles(db);

      return new Promise((resolve, reject) => {
        const tx = db.transaction(this.storeName, 'readwrite');
        const store = tx.objectStore(this.storeName);
        store.put({ file, timestamp: Date.now() }, id);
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
        request.onsuccess = () => {
          const res = request.result;
          if (!res) {
            resolve(undefined);
          } else if (res instanceof File) {
            // Backward compatibility with raw File objects
            resolve(res);
          } else if (res && res.file instanceof File) {
            resolve(res.file);
          } else {
            resolve(undefined);
          }
        };
        request.onerror = () => reject(request.error);
      });
    } catch (e) {
      console.warn('Failed to get file from IndexedDB', e);
      return undefined;
    }
  },

  async deleteFile(id: string): Promise<void> {
    try {
      const db = await this.init();
      return new Promise((resolve, reject) => {
        const tx = db.transaction(this.storeName, 'readwrite');
        const store = tx.objectStore(this.storeName);
        store.delete(id);
        tx.oncomplete = () => resolve();
        tx.onerror = () => reject(tx.error);
      });
    } catch (e) {
      console.warn('Failed to delete file from IndexedDB', e);
    }
  },

  async evictOldFiles(db: IDBDatabase): Promise<void> {
    return new Promise((resolve) => {
      const tx = db.transaction(this.storeName, 'readwrite');
      const store = tx.objectStore(this.storeName);
      const request = store.openCursor();
      const entries: Array<{ id: IDBValidKey; timestamp: number; size: number }> = [];

      request.onsuccess = (event) => {
        const cursor = (event.target as IDBRequest<IDBCursorWithValue | null>).result;
        if (cursor) {
          const val = cursor.value;
          let timestamp = 0;
          let size = 0;
          if (val instanceof File) {
            // Legacy format: assign 1 day old timestamp so it is kept but evaluated
            timestamp = Date.now() - 24 * 60 * 60 * 1000;
            size = val.size;
          } else if (val && val.file instanceof File) {
            timestamp = val.timestamp || Date.now();
            size = val.file.size;
          }
          entries.push({ id: cursor.primaryKey, timestamp, size });
          cursor.continue();
        } else {
          const ONE_WEEK = 7 * 24 * 60 * 60 * 1000;
          const now = Date.now();
          const toDelete: IDBValidKey[] = [];

          // 1. Evict anything older than 7 days
          entries.forEach((entry) => {
            if (now - entry.timestamp > ONE_WEEK) {
              toDelete.push(entry.id);
            }
          });

          // 2. Evict oldest if count > 20 or total size > 200MB
          const remaining = entries.filter((e) => !toDelete.includes(e.id));
          remaining.sort((a, b) => a.timestamp - b.timestamp); // oldest first

          const MAX_ENTRIES = 20;
          const MAX_TOTAL_SIZE = 200 * 1024 * 1024; // 200MB
          let currentSize = remaining.reduce((sum, e) => sum + e.size, 0);

          let i = 0;
          while (
            (remaining.length - toDelete.length > MAX_ENTRIES || currentSize > MAX_TOTAL_SIZE) &&
            i < remaining.length
          ) {
            const entry = remaining[i];
            if (!toDelete.includes(entry.id)) {
              toDelete.push(entry.id);
              currentSize -= entry.size;
            }
            i++;
          }

          // Run deletes
          if (toDelete.length > 0) {
            console.log(`Evicting ${toDelete.length} stale/excess files from IndexedDB cache`);
            toDelete.forEach((id) => {
              store.delete(id);
            });
          }
          resolve();
        }
      };
      request.onerror = () => {
        console.warn('Error scanning IndexedDB for eviction');
        resolve();
      };
    });
  }
};
