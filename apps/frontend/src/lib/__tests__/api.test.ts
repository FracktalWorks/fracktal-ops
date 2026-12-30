import { describe, it, expect, afterEach } from 'vitest';
import { apiClient, DEFAULT_API_TIMEOUT_MS, getAuthHeaders, extractErrorMessage } from '../api';
import { useCustomerAuthStore, useStaffAuthStore } from '@/store/authStore';
import { FILE_TOO_LARGE_MESSAGE, FileTooLargeError } from '../uploadLimits';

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

// A JWT that expires far in the future, so expireStaleSessions() keeps it.
const tokenFor = (sub: string) => `x.${btoa(JSON.stringify({ sub, exp: 9_999_999_999 }))}.x`;
const staffUser = { id: 'staff-1', name: 'Admin', email: 'a@example.com', role: 'admin' };

describe('which session a request carries', () => {
  afterEach(() => {
    useStaffAuthStore.getState().logout();
    useCustomerAuthStore.getState().logout();
    window.history.pushState({}, '', '/');
  });

  it('sends the staff token from Add staff (an admin creating a teammate)', () => {
    useStaffAuthStore.getState().setCredentials(tokenFor('staff-1'), staffUser);
    window.history.pushState({}, '', '/dashboard/staff/new');

    expect(getAuthHeaders().Authorization).toBe(`Bearer ${tokenFor('staff-1')}`);
  });

  it('sends the staff token from the dashboard', () => {
    useStaffAuthStore.getState().setCredentials(tokenFor('staff-1'), staffUser);
    window.history.pushState({}, '', '/dashboard/orders');

    expect(getAuthHeaders().Authorization).toBe(`Bearer ${tokenFor('staff-1')}`);
  });

  it('never sends the staff token from customer pages', () => {
    useStaffAuthStore.getState().setCredentials(tokenFor('staff-1'), staffUser);
    for (const path of ['/', '/orders', '/staffing']) {
      window.history.pushState({}, '', path);
      expect(getAuthHeaders().Authorization).toBeUndefined();
    }
  });
});

describe('extractErrorMessage', () => {
  // Every 413 is the upload limit; the message is ours, whatever the body.
  it('shows the 30 MB message for a backend 413, even one still saying 50 MB', () => {
    const err = {
      response: {
        status: 413,
        data: { detail: 'File is larger than 50MB. Please upload a smaller file.' },
      },
    };
    expect(extractErrorMessage(err)).toBe(FILE_TOO_LARGE_MESSAGE);
  });

  it("shows the 30 MB message for Cloud Run's own 413, which has no JSON body", () => {
    for (const data of [undefined, '', '<html><title>413 Request Entity Too Large</title></html>']) {
      const err = { message: 'Request failed with status code 413', response: { status: 413, data } };
      expect(extractErrorMessage(err, 'Upload failed.')).toBe(FILE_TOO_LARGE_MESSAGE);
    }
  });

  it('shows the 30 MB message for a file refused before it was sent', () => {
    expect(extractErrorMessage(new FileTooLargeError('big.stl'))).toBe(FILE_TOO_LARGE_MESSAGE);
  });

  it('the message names 30 MB and what to do', () => {
    expect(FILE_TOO_LARGE_MESSAGE).toBe(
      'This file is larger than 30 MB, the current limit. Larger uploads are coming soon. For now, reduce the file size or email us at 3dprint@fracktal.in.',
    );
  });
});
