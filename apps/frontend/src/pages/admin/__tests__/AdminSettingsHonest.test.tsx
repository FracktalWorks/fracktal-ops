import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('@/components/admin/EmailIdentitySettings', () => ({
  EmailIdentitySettings: () => <div data-testid="email-identity">Email identity</div>,
}));

// The upload limits row reads the backend's GET /upload/config.
const { uploadConfig } = vi.hoisted(() => ({
  uploadConfig: {
    current: {
      directUploadEnabled: false, maxDirectUploadBytes: 300_000_000, forwardMaxBytes: 32_505_856,
      autoPriceMaxBytes: 32_505_857, chunkSizeBytes: 8 * 1024 * 1024,
    },
  },
}));
vi.mock('@/hooks/useUploadConfig', () => ({ useUploadConfig: () => uploadConfig.current }));

import AdminSettings from '../AdminSettings';

describe('Settings page shows where settings live, edits nothing fake (#585)', () => {
  it('has no editable fields, no Save and no dead Reset/Clear buttons', () => {
    render(<MemoryRouter><AdminSettings /></MemoryRouter>);
    expect(screen.queryAllByRole('textbox')).toHaveLength(0);
    expect(screen.queryAllByRole('spinbutton')).toHaveLength(0);
    expect(screen.queryByRole('button', { name: /save changes|reset|clear data/i })).toBeNull();
  });

  it('says where each value is set, with the real GST rate and a link for margin', () => {
    render(<MemoryRouter><AdminSettings /></MemoryRouter>);
    const where = screen.getByTestId('settings-where');
    expect(where).toHaveTextContent('Default margin');
    expect(where).toHaveTextContent('18% on every quote and order');
    expect(screen.getByRole('link', { name: /open pricing engine/i })).toHaveAttribute('href', '/dashboard/engine');
  });

  it("states the upload and automatic-pricing limits the backend reports", () => {
    const off = uploadConfig.current;
    try {
      const { unmount } = render(<MemoryRouter><AdminSettings /></MemoryRouter>);
      expect(screen.getByTestId('settings-where')).toHaveTextContent('Maximum file size 30 MB');
      unmount();
      uploadConfig.current = { ...off, directUploadEnabled: true, autoPriceMaxBytes: 50_000_000 };
      render(<MemoryRouter><AdminSettings /></MemoryRouter>);
      const where = screen.getByTestId('settings-where');
      expect(where).toHaveTextContent('Maximum file size 300 MB');
      expect(where).toHaveTextContent('Files of 50 MB and over are not sliced or checked automatically: our team prices them by hand.');
    } finally {
      uploadConfig.current = off;
    }
  });

  it('keeps the real, server-backed email identity section', () => {
    render(<MemoryRouter><AdminSettings /></MemoryRouter>);
    expect(screen.getByTestId('email-identity')).toBeInTheDocument();
  });
});
