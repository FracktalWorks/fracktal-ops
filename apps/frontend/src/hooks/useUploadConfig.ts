import { useEffect, useState } from 'react';
import { getUploadConfig } from '@/lib/api';
import { DIRECT_UPLOAD_DISABLED, type UploadConfig } from '@/lib/uploadLimits';

/** The backend's upload flag and limits; "off" until known and on any error. */
export function useUploadConfig(): UploadConfig {
  const [config, setConfig] = useState<UploadConfig>(DIRECT_UPLOAD_DISABLED);
  useEffect(() => {
    let alive = true;
    try {
      Promise.resolve(getUploadConfig())
        .then((c) => { if (alive && c) setConfig(c); })
        .catch(() => {});
    } catch {
      // A test that mocks '@/lib/api' without getUploadConfig: stay off.
    }
    return () => { alive = false; };
  }, []);
  return config;
}
