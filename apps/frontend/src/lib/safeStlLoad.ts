import { STLLoader } from 'three/examples/jsm/loaders/STLLoader.js';
import type { BufferGeometry } from 'three';
import { preflightStlBuffer } from './stlPreflight';

/**
 * Fetches and parses an STL file with real validation, instead of relying
 * on STLLoader.load()'s built-in error routing.
 */
export const MAX_MODEL_TRIANGLES = 3_000_000;

// Global cache for STL ArrayBuffers to prevent duplicate fetches when 
// ModelThumbnail and ModelViewer both request the same file simultaneously.
const bufferPromiseCache = new Map<string, Promise<ArrayBuffer>>();

export type StlLoadErrorKind =
  | 'not_found'
  | 'forbidden'
  | 'network'
  | 'invalid_stl'
  | 'render'
  | 'unknown';

export class StlLoadError extends Error {
  readonly kind: StlLoadErrorKind;
  readonly status?: number;
  readonly isTerminal: boolean;
  /** The server's own explanation (FastAPI `detail` text or `detail.message`). */
  readonly detail?: string;
  /** Machine-readable reason (`detail.code`), e.g. `deleted_by_retention`. */
  readonly code?: string;

  constructor(
    message: string,
    kind: StlLoadErrorKind,
    options?: { status?: number; isTerminal?: boolean; cause?: unknown; detail?: string; code?: string }
  ) {
    super(message);
    this.name = 'StlLoadError';
    this.kind = kind;
    this.status = options?.status;
    this.isTerminal = Boolean(options?.isTerminal);
    this.detail = options?.detail;
    this.code = options?.code;
    if (options?.cause !== undefined) {
      (this as Error & { cause?: unknown }).cause = options.cause;
    }
  }
}

export function isTerminalStlError(err: unknown): boolean {
  return err instanceof StlLoadError && err.isTerminal;
}

/** The backend marks a 404 for a file its retention job deleted (and
 *  recorded) with this code. Any other 404 is not a policy deletion. */
export const DELETED_BY_RETENTION = 'deleted_by_retention';

/** What to tell the user about a file deleted under the retention policy,
 *  or null for any other error -- including a 404 without the marker. */
export function missingFileMessage(err: unknown): string | null {
  return err instanceof StlLoadError && err.kind === 'not_found' && err.code === DELETED_BY_RETENTION && err.detail
    ? err.detail
    : null;
}

async function errorDetail(res: Response): Promise<{ detail?: string; code?: string }> {
  try {
    const body = await res.json();
    const d = body?.detail;
    if (typeof d === 'string') return { detail: d };
    if (d && typeof d === 'object') {
      return {
        detail: typeof d.message === 'string' ? d.message : undefined,
        code: typeof d.code === 'string' ? d.code : undefined,
      };
    }
  } catch {
    // Not JSON: no detail.
  }
  return {};
}

/** Starts (or joins) the download of an STL; the bytes aren't kept after. */
export function fetchStlBuffer(url: string): Promise<ArrayBuffer> {
  let bufferPromise = bufferPromiseCache.get(url);
  if (!bufferPromise) {
    bufferPromise = fetch(url).then(async (res) => {
      if (!res.ok) {
        if (res.status === 404) {
          throw new StlLoadError('Failed to fetch model (HTTP 404)', 'not_found', {
            status: 404,
            isTerminal: true,
            ...(await errorDetail(res)),
          });
        }
        if (res.status === 403) {
          throw new StlLoadError('Failed to fetch model (HTTP 403)', 'forbidden', {
            status: 403,
            isTerminal: false,
          });
        }
        throw new StlLoadError(`Failed to fetch model (HTTP ${res.status})`, 'network', {
          status: res.status,
          isTerminal: false,
        });
      }
      return res.arrayBuffer();
    }, (networkErr) => {
      if (networkErr instanceof StlLoadError) throw networkErr;
      throw new StlLoadError(
        networkErr instanceof Error ? networkErr.message : 'Network error fetching model',
        'network',
        { isTerminal: false, cause: networkErr }
      );
    }).finally(() => {
      if (bufferPromiseCache.get(url) === bufferPromise) {
        bufferPromiseCache.delete(url); // Don't retain the buffer in memory
      }
    });
    bufferPromiseCache.set(url, bufferPromise);
  }
  return bufferPromise;
}

export async function loadStlSafely(
  url: string,
  onLoad: (geometry: BufferGeometry) => void,
  onError: (error: unknown) => void,
  // A download the caller already started (fetchStlBuffer).
  download?: Promise<ArrayBuffer>,
): Promise<void> {
  try {
    const buffer = await (download ?? fetchStlBuffer(url));

    const preflight = preflightStlBuffer(buffer, MAX_MODEL_TRIANGLES);
    if (!preflight.ok) {
      throw new StlLoadError(preflight.errorMessage || 'Invalid STL file.', 'invalid_stl', {
        isTerminal: true,
      });
    }

    const loader = new STLLoader();
    let geometry: BufferGeometry;
    try {
      geometry = loader.parse(buffer);
    } catch (parseErr) {
      throw new StlLoadError(
        parseErr instanceof Error ? parseErr.message : 'Invalid STL geometry.',
        'invalid_stl',
        { isTerminal: true, cause: parseErr }
      );
    }
    onLoad(geometry);
  } catch (err) {
    onError(err);
  }
}
