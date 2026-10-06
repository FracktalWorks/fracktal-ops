// One rule for "has this part's file already been uploaded?" (#317).
//
// A part starts with a local blob: URL. The first Calculate uploads the file
// and records the stored URL on the part's config (config.fileUrl). Before
// #317 the part's own file.url stayed on the blob, so every later Calculate,
// the project's "Get quote" and "Get help" each uploaded the same file again,
// writing a duplicate UploadedFile row (and storage write) every time.

const isStored = (url?: string | null): url is string => Boolean(url) && !url!.startsWith('blob:');

/** The first already-stored URL among the candidates, or undefined. */
export function storedUrlOf(...candidates: Array<string | null | undefined>): string | undefined {
  return candidates.find(isStored) ?? undefined;
}

interface PartLike {
  file: { id: string; url?: string };
  config: { fileUrl?: string };
}

/**
 * If the part still points at its blob: but its config already holds the
 * stored URL, switch the part to the stored URL (via `updateFile`) and return
 * true: the caller must NOT upload again. Returns false when there is nothing
 * stored yet (upload needed) or the part already uses a stored URL.
 */
export function adoptStoredUrl(
  part: PartLike,
  updateFile: (fileId: string, update: { url: string }) => void,
): boolean {
  const stored = part.config.fileUrl;
  if (!part.file.url?.startsWith('blob:') || !isStored(stored)) return false;
  updateFile(part.file.id, { url: stored });
  part.file.url = stored;
  return true;
}
