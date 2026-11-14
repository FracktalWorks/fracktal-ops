import { describe, it, expect } from 'vitest';
import { apiClient, DEFAULT_API_TIMEOUT_MS, extractErrorMessage } from '../api';

describe('API Client Configuration (#195)', () => {
  it('configures a client-side timeout of 200s (200000ms)', () => {
    expect(DEFAULT_API_TIMEOUT_MS).toBe(200000);
    expect(apiClient.defaults.timeout).toBe(200000);
  });

  it('client-side timeout clears the slicer-service support-slice ceiling with margin, and stays under the backend 300s ceiling', () => {
    // apps/slicer-service allows up to 180s for a support-heavy slice
    // (DEFAULT_SLICE_TIMEOUT_WITH_SUPPORT_S) -- the client timeout must be
    // strictly greater than that or a legitimate long slice gets cut off
    // here first, with a generic client-side error instead of the
    // backend's own informative timeout response.
    const slicerSupportTimeoutMs = 180_000;
    const backendTimeoutMs = 300_000;
    expect(DEFAULT_API_TIMEOUT_MS).toBeGreaterThan(slicerSupportTimeoutMs);
    expect(DEFAULT_API_TIMEOUT_MS).toBeLessThan(backendTimeoutMs);
  });
});

describe('extractErrorMessage', () => {
  it('extracts backend 413 message when detail string is provided', () => {
    const err = {
      response: {
        status: 413,
        data: { detail: 'File is larger than 50MB. Please upload a smaller file.' },
      },
    };
    expect(extractErrorMessage(err)).toBe('File is larger than 50MB. Please upload a smaller file.');
  });

  it('provides friendly 50MB message on 413 even if detail is missing', () => {
    const err = {
      response: {
        status: 413,
        data: {},
      },
    };
    expect(extractErrorMessage(err)).toBe('File is larger than 50MB. Please upload a smaller file.');
  });
});
