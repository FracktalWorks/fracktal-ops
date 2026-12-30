// Automatic prices up to the backend's auto-price limit (Metorite 1588):
// the limit comes from GET /upload/config, the message from the backend.
import { describe, it, expect, afterEach, vi } from 'vitest';
import backendLimits from '../../../../backend/app/api/core/upload_limits.py?raw';
import {
  DFM_REPORT_TOO_LARGE_MESSAGE,
  DIRECT_UPLOAD_DISABLED,
  FORWARD_MAX_BYTES,
  LARGE_FILE_MESSAGE,
  SMALL_UPLOAD_MAX_BYTES,
  autoPriceNote,
  isTooLargeForEngines,
  isTooLargeForOneRequest,
  type UploadConfig,
} from '../uploadLimits';
import { apiClient, getUploadConfig, resetUploadConfigCache } from '../api';

const ON: UploadConfig = {
  directUploadEnabled: true,
  maxDirectUploadBytes: 300_000_000,
  forwardMaxBytes: FORWARD_MAX_BYTES,
  autoPriceMaxBytes: 50_000_000,
  chunkSizeBytes: 8 * 1024 * 1024,
};

afterEach(() => {
  vi.restoreAllMocks();
  resetUploadConfigCache();
});

describe('the large-file message', () => {
  it("is the backend's, word for word", () => {
    expect(LARGE_FILE_MESSAGE).toBe('This file is large, so our team will price it and get back to you shortly.');
    const m = backendLimits.match(/^LARGE_FILE_MESSAGE = "([^"]*)"\s*$/m);
    expect(m, 'LARGE_FILE_MESSAGE not found in upload_limits.py').not.toBeNull();
    expect(m![1]).toBe(LARGE_FILE_MESSAGE);
  });
});

describe("the card's note when its own DFM report can't run", () => {
  // The price call may skip DFM too (a mesh over the triangle cap goes to an
  // engineer), so the note must not promise a check.
  it('promises no printability check, only what Calculate will say', () => {
    expect(DFM_REPORT_TOO_LARGE_MESSAGE).toBe(
      "The detailed printability report isn't shown for files this large. Calculate the price to see whether this part needs an engineer's review.",
    );
    expect(DFM_REPORT_TOO_LARGE_MESSAGE).not.toMatch(/still check/i);
  });
});

describe('isTooLargeForEngines: the auto-price limit, from the backend', () => {
  it('49,999,999 bytes is priced automatically; 50,000,000 and 50,000,001 are not', () => {
    expect(isTooLargeForEngines(49_999_999, ON)).toBe(false);
    expect(isTooLargeForEngines(50_000_000, ON)).toBe(true);
    expect(isTooLargeForEngines(50_000_001, ON)).toBe(true);
  });

  it('follows whatever limit the backend reports', () => {
    const at40 = { ...ON, autoPriceMaxBytes: 40_000_000 };
    expect(isTooLargeForEngines(39_999_999, at40)).toBe(false);
    expect(isTooLargeForEngines(40_000_000, at40)).toBe(true);
  });

  it('while the engines only take bytes, stops one byte over 31 MiB, as on main', () => {
    const bytesOnly = { ...ON, autoPriceMaxBytes: FORWARD_MAX_BYTES + 1 };
    expect(isTooLargeForEngines(FORWARD_MAX_BYTES, bytesOnly)).toBe(false);
    expect(isTooLargeForEngines(FORWARD_MAX_BYTES + 1, bytesOnly)).toBe(true);
  });

  it('never with direct uploads off (nothing that large can be uploaded), or an unknown size', () => {
    expect(isTooLargeForEngines(60_000_000, { ...ON, directUploadEnabled: false })).toBe(false);
    expect(isTooLargeForEngines(undefined, ON)).toBe(false);
    expect(isTooLargeForEngines(0, ON)).toBe(false);
  });

  it('defaults to what one request carries until the backend answers (never a written-in 50 MB)', () => {
    expect(DIRECT_UPLOAD_DISABLED.autoPriceMaxBytes).toBe(FORWARD_MAX_BYTES + 1);
  });
});

describe('isTooLargeForOneRequest', () => {
  it('is the single-request upload cap', () => {
    expect(isTooLargeForOneRequest(SMALL_UPLOAD_MAX_BYTES)).toBe(false);
    expect(isTooLargeForOneRequest(SMALL_UPLOAD_MAX_BYTES + 1)).toBe(true);
    expect(isTooLargeForOneRequest(undefined)).toBe(false);
  });
});

describe('autoPriceNote', () => {
  it("names the backend's limit", () => {
    expect(autoPriceNote(ON)).toBe('Files over 50 MB are priced by our team.');
    expect(autoPriceNote({ ...ON, autoPriceMaxBytes: 60_000_000 })).toBe('Files over 60 MB are priced by our team.');
  });
});

describe('getUploadConfig', () => {
  it("reads autoPriceMaxBytes from the backend", async () => {
    vi.spyOn(apiClient, 'get').mockResolvedValue({ data: { ...ON, autoPriceMaxBytes: 45_000_000 } } as any);
    expect((await getUploadConfig()).autoPriceMaxBytes).toBe(45_000_000);
  });

  it('an older backend without the field keeps the safe default', async () => {
    const { autoPriceMaxBytes: _omit, ...older } = ON;
    vi.spyOn(apiClient, 'get').mockResolvedValue({ data: older } as any);
    expect((await getUploadConfig()).autoPriceMaxBytes).toBe(FORWARD_MAX_BYTES + 1);
  });
});
