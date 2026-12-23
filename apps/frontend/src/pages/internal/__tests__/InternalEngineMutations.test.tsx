import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import InternalEngine, { ValueCell } from '../InternalEngine';

const { toastMock, getMock, patchMock } = vi.hoisted(() => ({
  toastMock: vi.fn(),
  getMock: vi.fn(),
  patchMock: vi.fn(),
}));

vi.mock('axios', () => ({
  default: {
    create: () => ({
      interceptors: { request: { use: vi.fn() } },
      get: getMock,
      patch: patchMock,
      post: vi.fn(),
    }),
  },
  isAxiosError: (err: any) => Boolean(err?.isAxiosError),
}));

vi.mock('@/hooks/use-toast', () => ({
  toast: toastMock,
}));

vi.mock('@/store/authStore', () => ({
  useStaffAuthStore: { getState: () => ({ token: 'tok' }) },
}));

vi.mock('@/store/adminStore', () => ({
  useAdminStore: () => ({
    addProcess: vi.fn(),
    updateProcess: vi.fn(),
    deleteProcess: vi.fn(),
  }),
}));

vi.mock('@/hooks/useReferenceData', () => ({
  useMaterialsQuery: () => ({ data: [] }),
  useProcessesQuery: () => ({
    data: [{ id: 'proc-fdm', name: 'FDM', family: 'fdm', isActive: true }],
  }),
  useInvalidateReferenceData: () => ({ invalidateProcesses: vi.fn() }),
}));

describe('InternalEngine inline rule/charge error handling (#583)', () => {
  beforeEach(() => {
    toastMock.mockReset();
    patchMock.mockReset();
    getMock.mockImplementation(async (url: string) => {
      if (url === '/settings') return { data: { settings: [] } };
      if (url === '/process-parameters') return { data: { parameters: [] } };
      if (url === '/dfm-rules') {
        return {
          data: {
            rules: [
              {
                id: 'rule-1',
                processFamily: 'fdm',
                processId: 'proc-fdm',
                check: 'thin_wall',
                threshold: 0.8,
                severity: 'warning',
                action: 'warn',
                isActive: true,
                material: null,
              },
            ],
          },
        };
      }
      if (url === '/charges') {
        return {
          data: {
            charges: [
              {
                id: 'chg-1',
                name: 'Support removal',
                processFamily: 'fdm',
                processId: 'proc-fdm',
                trigger: 'manual',
                chargeType: 'flat',
                amount: 100,
                isActive: true,
              },
            ],
          },
        };
      }
      return { data: {} };
    });
  });

  it('shows destructive toast and preserves state when DFM rule action/active or charge active PATCH fails', async () => {
    patchMock.mockRejectedValue({
      isAxiosError: true,
      response: { data: { detail: 'Engine config locked' } },
    });

    render(<InternalEngine />);
    fireEvent.click(screen.getByRole('button', { name: 'FDM' }));

    const actionSelect = await screen.findByLabelText('Action for thin_wall') as HTMLSelectElement;
    fireEvent.change(actionSelect, { target: { value: 'block' } });
    await waitFor(() =>
      expect(toastMock).toHaveBeenCalledWith(
        expect.objectContaining({
          title: 'Failed to update DFM rule',
          description: 'Engine config locked',
          variant: 'destructive',
        }),
      ),
    );
    expect(actionSelect.value).toBe('warn');

    const ruleActive = screen.getByLabelText('Active for thin_wall') as HTMLInputElement;
    fireEvent.click(ruleActive);
    await waitFor(() => expect(toastMock).toHaveBeenCalledTimes(2));
    expect(ruleActive.checked).toBe(true);

    const chargeActive = screen.getByLabelText('Active for Support removal') as HTMLInputElement;
    fireEvent.click(chargeActive);
    await waitFor(() =>
      expect(toastMock).toHaveBeenCalledWith(
        expect.objectContaining({
          title: 'Failed to update charge',
          description: 'Engine config locked',
          variant: 'destructive',
        }),
      ),
    );
    expect(chargeActive.checked).toBe(true);
  });

  it('updates state cleanly when PATCH succeeds', async () => {
    patchMock.mockResolvedValue({ data: {} });

    render(<InternalEngine />);
    fireEvent.click(screen.getByRole('button', { name: 'FDM' }));

    const actionSelect = await screen.findByLabelText('Action for thin_wall') as HTMLSelectElement;
    fireEvent.change(actionSelect, { target: { value: 'block' } });
    await waitFor(() => expect(actionSelect.value).toBe('block'));
    expect(toastMock).not.toHaveBeenCalled();
  });
});

describe('InternalEngine ValueCell numeric normalization (#621)', () => {
  it('strips Float32 noise without truncating meaningful precision and avoids false dirty saves on blur/Enter', async () => {
    const onSaveA = vi.fn().mockResolvedValue(undefined);
    const onSaveB = vi.fn().mockResolvedValue(undefined);
    const onSaveC = vi.fn().mockResolvedValue(undefined);
    const onSaveD = vi.fn().mockResolvedValue(undefined);

    const { rerender } = render(
      <div>
        <ValueCell value={1.2400000095367432} onSave={onSaveA} />
        <ValueCell value={0.6000000238418579} onSave={onSaveB} />
        <ValueCell value={0.4000000059604645} onSave={onSaveC} />
        <ValueCell value={1.23456789} onSave={onSaveD} />
      </div>
    );

    const inputs = screen.getAllByRole('spinbutton') as HTMLInputElement[];
    expect(inputs.map((el) => el.value)).toEqual(['1.24', '0.6', '0.4', '1.23456789']);

    // Blur and Enter on unchanged normalized value must not trigger onSave
    fireEvent.focus(inputs[0]);
    fireEvent.keyDown(inputs[0], { key: 'Enter' });
    fireEvent.blur(inputs[0]);
    expect(onSaveA).not.toHaveBeenCalled();

    // Editing a normalized value commits the new number
    fireEvent.change(inputs[0], { target: { value: '1.35' } });
    fireEvent.blur(inputs[0]);
    await waitFor(() => expect(onSaveA).toHaveBeenCalledWith(1.35));

    // Backend value change updates the draft using the normalized display value
    rerender(
      <div>
        <ValueCell value={0.6000000238418579} onSave={onSaveA} />
        <ValueCell value={0.6000000238418579} onSave={onSaveB} />
        <ValueCell value={0.4000000059604645} onSave={onSaveC} />
        <ValueCell value={1.23456789} onSave={onSaveD} />
      </div>
    );
    expect((screen.getAllByRole('spinbutton')[0] as HTMLInputElement).value).toBe('0.6');
  });
});
