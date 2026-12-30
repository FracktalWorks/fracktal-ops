// Direct-to-bucket uploads up to 300 MB (Metorite 1569, phase 2a).
//
// Cloud Run refuses request bodies over 32 MiB, so a big model can't go
// through the backend. The backend opens a resumable upload session
// (POST /upload/direct/start), the browser PUTs the file to it in 8 MiB
// chunks, then the backend checks and stores it (POST /upload/direct/complete)
// and answers exactly like PUT /files/upload does.
//
// The chunk protocol is the GCS resumable one; the backend's local stand-in
// (STORAGE_BACKEND=local) speaks the same:
//   PUT  Content-Range: bytes a-b/total   -> 308 + Range: bytes=0-n, or 200/201 at the end
//   PUT  Content-Range: bytes */total     -> the same, without sending bytes (where are we?)
//
// Nothing here imports api.ts: the caller passes its axios client in, so
// this module has no import cycle and tests pass a fake.

export const CHUNK_BYTES = 8 * 1024 * 1024;
export const MAX_RETRIES_PER_CHUNK = 3;

export interface UploadProgress {
  loaded: number;
  total: number;
  percent: number;
}

export interface UploadOptions {
  signal?: AbortSignal;
  onProgress?: (progress: UploadProgress) => void;
}

/** The subset of axios this module uses. */
export interface HttpClient {
  post<T>(url: string, body?: unknown, config?: { signal?: AbortSignal; timeout?: number }): Promise<{ data: T }>;
}

export interface DirectUploadStart {
  uploadUrl: string;
  objectKey: string;
  expiresAt: string;
  sessionToken: string;
  chunkSizeBytes: number;
  provider: string;
}

export interface ResumableOptions extends UploadOptions {
  chunkSize?: number;
  maxRetries?: number;
  fetchImpl?: typeof fetch;
  /** Wait before a retry (ms -> promise). Tests pass one that resolves at once. */
  sleep?: (ms: number) => Promise<void>;
}

export class UploadCancelledError extends Error {
  constructor() {
    super('Upload cancelled');
    this.name = 'UploadCancelledError';
  }
}

export function isUploadCancelled(err: unknown): boolean {
  const e = err as { name?: string; code?: string } | null;
  return Boolean(e && (e.name === 'UploadCancelledError' || e.name === 'AbortError' || e.name === 'CanceledError' || e.code === 'ERR_CANCELED'));
}

class UploadHttpError extends Error {
  constructor(public status: number) {
    super(`Upload failed (HTTP ${status})`);
    this.name = 'UploadHttpError';
  }
}

const defaultSleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** Bytes the server holds, from a 308's "Range: bytes=0-n" (none = 0). */
export function offsetFromRange(range: string | null): number {
  const m = range?.match(/bytes=0-(\d+)/);
  return m ? Number(m[1]) + 1 : 0;
}

function throwIfAborted(signal?: AbortSignal) {
  if (signal?.aborted) throw new UploadCancelledError();
}

/** One PUT; resolves to the server's offset after it (total = complete). */
async function putRange(
  url: string,
  file: Blob,
  start: number,
  end: number | null,
  total: number,
  fetchImpl: typeof fetch,
  signal?: AbortSignal,
): Promise<number> {
  const contentRange = end === null ? `bytes */${total}` : `bytes ${start}-${end}/${total}`;
  let res: Response;
  try {
    res = await fetchImpl(url, {
      method: 'PUT',
      headers: { 'Content-Range': contentRange },
      body: end === null ? undefined : file.slice(start, end + 1),
      signal,
    });
  } catch (err) {
    if (signal?.aborted) throw new UploadCancelledError();
    throw err;
  }
  if (res.status === 200 || res.status === 201) return total;
  if (res.status === 308) return offsetFromRange(res.headers.get('Range'));
  throw new UploadHttpError(res.status);
}

/** A 404/410 means the session itself is gone; retrying can't help. */
function isFatal(err: unknown): boolean {
  return err instanceof UploadHttpError && (err.status === 404 || err.status === 410 || err.status === 400 || err.status === 403);
}

/**
 * PUT ``file`` to a resumable session in chunks, with Content-Range, resuming
 * from the server's own offset after a failure (up to ``maxRetries`` per chunk).
 */
export async function resumableUpload(file: Blob, uploadUrl: string, opts: ResumableOptions = {}): Promise<void> {
  const total = file.size;
  const chunkSize = opts.chunkSize ?? CHUNK_BYTES;
  const maxRetries = opts.maxRetries ?? MAX_RETRIES_PER_CHUNK;
  const fetchImpl = opts.fetchImpl ?? fetch.bind(globalThis);
  const sleep = opts.sleep ?? defaultSleep;
  const report = (loaded: number) =>
    opts.onProgress?.({ loaded, total, percent: total ? Math.floor((loaded / total) * 100) : 100 });

  let offset = 0;
  let failures = 0;
  report(0);
  while (offset < total) {
    throwIfAborted(opts.signal);
    const end = Math.min(offset + chunkSize, total) - 1;
    try {
      const next = await putRange(uploadUrl, file, offset, end, total, fetchImpl, opts.signal);
      // A 308 that reports no progress (e.g. the bucket's CORS rule doesn't
      // expose Range) is a failed chunk, not a reason to loop forever.
      if (next <= offset) throw new UploadHttpError(308);
      failures = 0;
      offset = next;
      report(offset);
    } catch (err) {
      if (isUploadCancelled(err)) throw err;
      failures += 1;
      if (isFatal(err) || failures > maxRetries) throw err;
      await sleep(500 * 2 ** (failures - 1));
      throwIfAborted(opts.signal);
      // Where did the server get to? Resend from there, not from our guess.
      try {
        offset = await putRange(uploadUrl, file, 0, null, total, fetchImpl, opts.signal);
        report(offset);
      } catch (queryErr) {
        if (isUploadCancelled(queryErr)) throw queryErr;
        // Keep the old offset; the next attempt counts as another failure.
      }
    }
  }
}

/**
 * start -> chunked PUT -> complete, for one file. Resolves to the same
 * response PUT /files/upload gives for one file.
 */
export async function directUploadFile<R>(http: HttpClient, file: File, opts: ResumableOptions = {}): Promise<R> {
  throwIfAborted(opts.signal);
  const { data: started } = await http.post<DirectUploadStart>(
    '/upload/direct/start',
    { fileName: file.name, sizeBytes: file.size, contentType: file.type || 'application/octet-stream' },
    { signal: opts.signal },
  );
  await resumableUpload(file, started.uploadUrl, { chunkSize: started.chunkSizeBytes || CHUNK_BYTES, ...opts });
  throwIfAborted(opts.signal);
  const { data } = await http.post<R>(
    '/upload/direct/complete',
    { objectKey: started.objectKey, sessionToken: started.sessionToken },
    // Complete reads the whole stored file once to check and hash it.
    { signal: opts.signal, timeout: 0 },
  );
  return data;
}
