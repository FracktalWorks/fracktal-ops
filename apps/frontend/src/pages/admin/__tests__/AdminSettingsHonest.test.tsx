import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

vi.mock('@/components/admin/EmailIdentitySettings', () => ({
  EmailIdentitySettings: () => <div data-testid="email-identity">Email identity</div>,
}));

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

  it('keeps the real, server-backed email identity section', () => {
    render(<MemoryRouter><AdminSettings /></MemoryRouter>);
    expect(screen.getByTestId('email-identity')).toBeInTheDocument();
  });
});
