import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import InternalEngine from '../InternalEngine';

// Process family/active/delete go through the admin store, which rejects on a
// failed request (#583). The page must catch that and tell staff, not leave an
// unhandled rejection behind a control that silently snaps back.

const { toastMock, addProcessMock, updateProcessMock, deleteProcessMock, invalidateProcessesMock } = vi.hoisted(() => ({
  toastMock: vi.fn(),
  addProcessMock: vi.fn(),
  updateProcessMock: vi.fn(),
  deleteProcessMock: vi.fn(),
  invalidateProcessesMock: vi.fn(),
}));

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

vi.mock('@/hooks/use-toast', () => ({ toast: toastMock }));

vi.mock('@/store/authStore', () => ({
  useStaffAuthStore: { getState: () => ({ token: 'tok' }) },
}));

// The page reads the store through selectors: apply them.
vi.mock('@/store/adminStore', () => ({
  useAdminStore: (sel: (s: any) => unknown) =>
    sel({ addProcess: addProcessMock, updateProcess: updateProcessMock, deleteProcess: deleteProcessMock }),
}));

vi.mock('@/hooks/useReferenceData', () => ({
  useMaterialsQuery: () => ({ data: [] }),
  useProcessesQuery: () => ({
    data: [{ id: 'proc-fdm', name: 'FDM', family: 'fdm', baseMultiplier: 1, isActive: true }],
  }),
  useInvalidateReferenceData: () => ({ invalidateProcesses: invalidateProcessesMock }),
}));

const apiError = { isAxiosError: true, response: { status: 409, data: { detail: 'Process is in use' } } };

describe('InternalEngine process controls error handling (#583)', () => {
  beforeEach(() => {
    toastMock.mockReset();
    addProcessMock.mockReset();
    updateProcessMock.mockReset();
    deleteProcessMock.mockReset();
    invalidateProcessesMock.mockReset();
    vi.spyOn(window, 'confirm').mockReturnValue(true);
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('toasts and keeps the saved family/active value when updateProcess rejects', async () => {
    updateProcessMock.mockRejectedValue(apiError);
    render(<InternalEngine />);

    const family = (await screen.findByLabelText('Process family')) as HTMLSelectElement;
    fireEvent.change(family, { target: { value: 'sla' } });
    await waitFor(() =>
      expect(toastMock).toHaveBeenCalledWith(
        expect.objectContaining({ title: 'Failed to update process', description: 'Process is in use', variant: 'destructive' }),
      ),
    );
    expect(updateProcessMock).toHaveBeenCalledWith('proc-fdm', { family: 'sla' });
    expect(family.value).toBe('fdm');

    const active = screen.getByLabelText('Process active') as HTMLInputElement;
    fireEvent.click(active);
    await waitFor(() => expect(toastMock).toHaveBeenCalledTimes(2));
    expect(updateProcessMock).toHaveBeenLastCalledWith('proc-fdm', { isActive: false });
    expect(active.checked).toBe(true);
    expect(invalidateProcessesMock).not.toHaveBeenCalled();
  });

  it('toasts and stays on the process tab when deleteProcess rejects', async () => {
    deleteProcessMock.mockRejectedValue(apiError);
    render(<InternalEngine />);

    await screen.findByLabelText('Process family');
    fireEvent.click(screen.getByRole('button', { name: /Delete process/ }));
    await waitFor(() =>
      expect(toastMock).toHaveBeenCalledWith(
        expect.objectContaining({ title: 'Failed to delete process', description: 'Process is in use', variant: 'destructive' }),
      ),
    );
    expect(screen.getByLabelText('Process family')).toBeInTheDocument();
    expect(invalidateProcessesMock).not.toHaveBeenCalled();
  });

  it('refreshes processes and shows no toast when the update succeeds', async () => {
    updateProcessMock.mockResolvedValue(undefined);
    render(<InternalEngine />);

    const active = (await screen.findByLabelText('Process active')) as HTMLInputElement;
    fireEvent.click(active);
    await waitFor(() => expect(invalidateProcessesMock).toHaveBeenCalledTimes(1));
    expect(toastMock).not.toHaveBeenCalled();
  });

  it('surfaces the server error message when addProcess rejects (#596)', async () => {
    addProcessMock.mockRejectedValue({
      isAxiosError: true,
      response: { status: 409, data: { detail: 'Process name already exists' } },
    });
    render(<InternalEngine />);

    fireEvent.click(await screen.findByRole('button', { name: 'Add Process' }));
    fireEvent.change(screen.getByPlaceholderText('Process name (e.g. SLA Standard)'), { target: { value: 'FDM' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create process' }));

    await waitFor(() => expect(screen.getByText('Process name already exists')).toBeInTheDocument());
    expect(invalidateProcessesMock).not.toHaveBeenCalled();
    expect(screen.getByPlaceholderText('Process name (e.g. SLA Standard)')).toBeInTheDocument();
  });
});
