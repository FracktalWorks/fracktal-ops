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
