import { describe, it, expect, vi, beforeEach } from 'vitest';

const { postMock, patchMock, deleteMock, invalidateMock } = vi.hoisted(() => ({
  postMock: vi.fn(),
  patchMock: vi.fn(),
  deleteMock: vi.fn(),
  invalidateMock: vi.fn(),
}));

vi.mock('axios', () => ({
  default: {
    create: () => ({
      interceptors: { request: { use: vi.fn() } },
      post: postMock,
      patch: patchMock,
      delete: deleteMock,
      get: vi.fn(),
    }),
  },
}));

vi.mock('@/lib/queryClient', () => ({
  queryClient: { invalidateQueries: invalidateMock },
  QUERY_KEYS: {
    materials: ['materials'],
    infillOptions: ['infill'],
    precisionOptions: ['precision'],
    machines: ['machines'],
    processes: ['processes'],
    machineMaterials: ['machineMaterials'],
  },
}));

import { useAdminStore } from '../adminStore';

const FDM = { id: 'proc-fdm', name: 'FDM', family: 'fdm', baseMultiplier: 1, isActive: true };

describe('adminStore process mutations (#583)', () => {
  beforeEach(() => {
    postMock.mockReset();
    patchMock.mockReset();
    deleteMock.mockReset();
    invalidateMock.mockReset();
    useAdminStore.setState({ processes: [{ ...FDM }] });
  });

  it('addProcess rejects and leaves local state alone when the POST fails (#596)', async () => {
    postMock.mockRejectedValue(new Error('409 Conflict'));

    await expect(
      useAdminStore.getState().addProcess({ name: 'SLA', family: 'sla', baseMultiplier: 1.2, isActive: true }),
    ).rejects.toThrow('409 Conflict');

    expect(useAdminStore.getState().processes).toEqual([FDM]);
    expect(invalidateMock).not.toHaveBeenCalled();
  });

  it('addProcess appends the created process and invalidates on success (#596)', async () => {
    postMock.mockResolvedValue({
      data: {
        process: { id: 'proc-sla', name: 'SLA', description: null, family: 'sla', multiplier: 1.2, isActive: true },
      },
    });

    const created = await useAdminStore.getState().addProcess({
      name: 'SLA',
      family: 'sla',
      baseMultiplier: 1.2,
      isActive: true,
    });

    expect(created).toEqual({
      id: 'proc-sla',
      name: 'SLA',
      description: undefined,
      family: 'sla',
      baseMultiplier: 1.2,
      isActive: true,
    });
    expect(useAdminStore.getState().processes).toHaveLength(2);
    expect(invalidateMock).toHaveBeenCalledWith({ queryKey: ['referenceData', 'processes'] });
  });

  it('updateProcess rejects and leaves local state alone when the PATCH fails', async () => {
    patchMock.mockRejectedValue(new Error('409 Conflict'));

    await expect(
      useAdminStore.getState().updateProcess('proc-fdm', { isActive: false, family: 'sla' }),
    ).rejects.toThrow('409 Conflict');

    expect(useAdminStore.getState().processes).toEqual([FDM]);
    expect(invalidateMock).not.toHaveBeenCalled();
  });

  it('deleteProcess rejects and keeps the process when the DELETE fails', async () => {
    deleteMock.mockRejectedValue(new Error('409 Conflict'));

    await expect(useAdminStore.getState().deleteProcess('proc-fdm')).rejects.toThrow('409 Conflict');

    expect(useAdminStore.getState().processes).toEqual([FDM]);
    expect(invalidateMock).not.toHaveBeenCalled();
  });

  it('applies the change and invalidates once the request succeeds', async () => {
    patchMock.mockResolvedValue({ data: {} });
    deleteMock.mockResolvedValue({ data: {} });

    await useAdminStore.getState().updateProcess('proc-fdm', { isActive: false });
    expect(useAdminStore.getState().processes[0].isActive).toBe(false);

    await useAdminStore.getState().deleteProcess('proc-fdm');
    expect(useAdminStore.getState().processes).toEqual([]);
    expect(invalidateMock).toHaveBeenCalledTimes(2);
  });
});
