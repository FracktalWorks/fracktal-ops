import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import InternalEngine from '../InternalEngine';

// An Add form belongs to the process it was opened on. Switching to another
// process's tab must not carry the half-typed draft over, where Save would
// create it for the wrong process (#652 review).

vi.mock('axios', () => ({
  default: {
    create: () => ({
      interceptors: { request: { use: vi.fn() } },
      get: async (url: string) => {
        if (url === '/settings') return { data: { settings: [] } };
        if (url === '/process-parameters') return { data: { parameters: [] } };
        if (url === '/dfm-rules') return { data: { rules: [] } };
        if (url === '/charges') return { data: { charges: [] } };
        return { data: {} };
      },
      patch: vi.fn(),
      post: vi.fn(),
    }),
  },
  isAxiosError: (err: any) => Boolean(err?.isAxiosError),
}));
vi.mock('@/hooks/use-toast', () => ({ toast: vi.fn() }));
vi.mock('@/store/authStore', () => ({ useStaffAuthStore: { getState: () => ({ token: 'tok' }) } }));
vi.mock('@/store/adminStore', () => ({
  useAdminStore: (sel: (s: any) => unknown) => sel({ addProcess: vi.fn(), updateProcess: vi.fn(), deleteProcess: vi.fn() }),
}));
vi.mock('@/hooks/useReferenceData', () => ({
  useMaterialsQuery: () => ({ data: [] }),
  useProcessesQuery: () => ({
    data: [
      { id: 'proc-fdm', name: 'FDM', family: 'fdm', baseMultiplier: 1, isActive: true },
      { id: 'proc-sla', name: 'SLA', family: 'sla', baseMultiplier: 1.2, isActive: true },
    ],
  }),
  useInvalidateReferenceData: () => ({ invalidateProcesses: vi.fn() }),
}));

describe('InternalEngine: an open Add form stays with its process', () => {
  it('switching process tabs closes the Add rule form instead of moving the draft', async () => {
    render(<InternalEngine />);
    fireEvent.click(await screen.findByRole('button', { name: /^FDM$/ }));
    fireEvent.click(await screen.findByRole('button', { name: /add rule for this process/i }));
    fireEvent.change(screen.getByPlaceholderText('check (e.g. thin_wall)'), { target: { value: 'overhang' } });

    fireEvent.click(screen.getByRole('button', { name: /^SLA$/ }));
    expect(screen.queryByPlaceholderText('check (e.g. thin_wall)')).not.toBeInTheDocument();
    expect(screen.queryByDisplayValue('overhang')).not.toBeInTheDocument();
  });
});
