import { useEffect, useState } from 'react';
import { getUploadConfig } from '@/lib/api';
import { DIRECT_UPLOAD_DISABLED, type UploadConfig } from '@/lib/uploadLimits';

/** The backend's upload flag and limits, and whether they are known yet.
 *  "Off" until known and on any error. */
export function useUploadConfigState(): { config: UploadConfig; loaded: boolean } {
  const [state, setState] = useState<{ config: UploadConfig; loaded: boolean }>({
    config: DIRECT_UPLOAD_DISABLED,
    loaded: false,
  });
  useEffect(() => {
    let alive = true;
    const done = (config: UploadConfig) => { if (alive) setState({ config, loaded: true }); };
    try {
      Promise.resolve(getUploadConfig())
        .then((c) => done(c || DIRECT_UPLOAD_DISABLED))
        .catch(() => done(DIRECT_UPLOAD_DISABLED));
    } catch {
      // A test that mocks '@/lib/api' without getUploadConfig: stay off.
      done(DIRECT_UPLOAD_DISABLED);
    }
    return () => { alive = false; };
  }, []);
  return state;
}

/** The backend's upload flag and limits; "off" until known and on any error. */
export function useUploadConfig(): UploadConfig {
  return useUploadConfigState().config;
}

/**
 * True when a part's 3D preview must not be loaded: a file over the preview
 * limit, or -- with direct uploads on -- a stored file whose size is unknown
 * (it could be a 300 MB upload). While the config is still loading, an
 * unknown-size stored file is held back too, so no download starts and then
 * gets abandoned. With direct uploads off nothing over today's limit exists,
 * so an unknown size previews as it always did.
 */
export function previewBlocked(opts: {
  sizeBytes: number;
  storedUrl: boolean;
  config: UploadConfig;
  configLoaded: boolean;
  previewLimitBytes: number;
}): boolean {
  if (opts.sizeBytes > opts.previewLimitBytes) return true;
  if (opts.sizeBytes > 0 || !opts.storedUrl) return false;
  return !opts.configLoaded || opts.config.directUploadEnabled;
}
