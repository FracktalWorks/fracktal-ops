import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

// #629: '1 items' on the dashboard, and icon-only buttons / inputs with no
// accessible name on Machines and Settings → Email Identities.

const orderWith = (id: string, n: number) => ({
  id, orderNumber: `FW-${id}`, status: 'confirmed', reviewStage: null, productionBlockedReason: null, totalAmount: 100,
  placedAt: new Date().toISOString(), customer: { name: `Customer ${id}` },
  items: Array.from({ length: n }, (_, i) => ({ id: `${id}-${i}`, quantity: 1, unitPrice: 100, totalPrice: 100 })),
});

vi.mock('@/hooks/useInternalData', () => ({
  useFollowUpsQuery: () => ({
    data: { items: [], thresholdBusinessDays: 3, needsFollowUp: 0, truncated: false }, isLoading: false, isError: false,
  }),
  useQuotesQuery: () => ({ isLoading: false, data: [] }),
  useNeedsQuoteOrdersQuery: () => ({ isLoading: false, data: [] }),
  useOrdersQuery: () => ({ isLoading: false, data: [orderWith('one', 1), orderWith('two', 2)] }),
  useWorkQueueOrdersQuery: () => ({ isLoading: false, data: { orders: [orderWith('one', 1), orderWith('two', 2)], total: 2 } }),
}));

vi.mock('@/hooks/useReferenceData', () => ({
  useMachinesQuery: () => ({
    data: [{
      id: 'm1', name: 'Julia 250', model: 'J250', buildVolume: [250, 250, 300], nozzleDiameter: 0.4,
      costPerHour: 120, family: 'fdm', processId: 'p1', isAvailable: true,
    }],
  }),
  useProcessesQuery: () => ({ data: [] }),
  useInvalidateReferenceData: () => ({ invalidateMachines: vi.fn() }),
}));

vi.mock('@/lib/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/api')>()),
  fetchAppSettingsApi: vi.fn(async () => ({
    settings: [{ key: 'email_support_address', value: 'support@fracktal.in', description: '' }],
  })),
  updateAppSettingApi: vi.fn(),
}));

import InternalDashboard from '../InternalDashboard';
import InternalMachines from '../InternalMachines';
import { EmailIdentitySettings } from '@/components/admin/EmailIdentitySettings';

describe('internal portal grammar and labels (#629)', () => {
  it('Today says "1 part" for one part and "2 parts" for two', () => {
    render(<MemoryRouter><InternalDashboard /></MemoryRouter>);
    expect(screen.getByText(/^1 part · /)).toBeInTheDocument();
    expect(screen.getByText(/^2 parts · /)).toBeInTheDocument();
    expect(screen.queryByText(/\b1 parts\b/)).not.toBeInTheDocument();
  });

  it('Machines row icon buttons are named after the machine', () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter><InternalMachines /></MemoryRouter>
      </QueryClientProvider>,
    );
    expect(screen.getByRole('button', { name: 'Edit Julia 250' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Delete Julia 250' })).toBeInTheDocument();
  });

  it('Machines add dialog: every field has a label', () => {
    render(
      <QueryClientProvider client={new QueryClient()}>
        <MemoryRouter><InternalMachines /></MemoryRouter>
      </QueryClientProvider>,
    );
    fireEvent.click(screen.getByRole('button', { name: /add machine/i }));
    for (const label of [
      'Machine Name', 'Printer model', 'Build volume X (mm)', 'Build volume Y (mm)', 'Build volume Z (mm)',
      'Process Family', 'Process', 'Slicer profile id', 'Heated chamber', 'Max Nozzle Temp (°C)',
      'Nozzle Diameter (mm)', 'Cost per Hour (₹)',
    ]) {
      expect(screen.getByLabelText(label)).toBeInTheDocument();
    }
  });

  it('Email Identities: each field has a label and each Save button says what it saves', async () => {
    render(<EmailIdentitySettings />);
    const input = await screen.findByLabelText('Support address (two-way)');
    expect(input).toHaveValue('support@fracktal.in');
    expect(screen.getByRole('button', { name: 'Save Support address (two-way)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save No-reply display name' })).toBeInTheDocument();
  });
});
