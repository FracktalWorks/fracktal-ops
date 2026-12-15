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

describe('adminStore mutation error propagation (#582)', () => {
  beforeEach(() => {
    postMock.mockReset();
    patchMock.mockReset();
    deleteMock.mockReset();
    invalidateMock.mockReset();
    useAdminStore.setState({
      materials: [{ id: 'mat-1', name: 'PLA', colors: ['Black'], density: 1.24, pricePerGram: 5, family: 'fdm' }],
      infillOptions: [{ id: 'inf-1', name: '20%', percent: 20 }],
      precisionOptions: [{ id: 'pre-1', name: 'Standard', layerHeight: 0.2 }],
      machines: [{ id: 'mac-1', name: 'Julia', model: 'J250', buildVolume: [250, 250, 250], nozzleDiameter: 0.4, costPerHour: 100, family: 'fdm', processId: 'p1', isAvailable: true }],
    });
  });

  it('rethrows and preserves local state when material, infill, precision, or machine requests fail', async () => {
    const apiErr = new Error('409 Conflict');
    postMock.mockRejectedValue(apiErr);
    patchMock.mockRejectedValue(apiErr);
    deleteMock.mockRejectedValue(apiErr);

    const s = useAdminStore.getState();

    await expect(s.addMaterial({ id: 'mat-2', name: 'ABS', colors: ['White'], density: 1.04, pricePerGram: 6, family: 'fdm' })).rejects.toThrow('409 Conflict');
    await expect(s.updateMaterial('mat-1', { name: 'PLA+' })).rejects.toThrow('409 Conflict');
    await expect(s.deleteMaterial('mat-1')).rejects.toThrow('409 Conflict');

    await expect(s.addInfillOption({ id: 'inf-2', name: '50%', percent: 50 })).rejects.toThrow('409 Conflict');
    await expect(s.updateInfillOption('inf-1', { name: '30%' })).rejects.toThrow('409 Conflict');
    await expect(s.deleteInfillOption('inf-1')).rejects.toThrow('409 Conflict');

    await expect(s.addPrecisionOption({ id: 'pre-2', name: 'Fine', layerHeight: 0.1 })).rejects.toThrow('409 Conflict');
    await expect(s.updatePrecisionOption('pre-1', { name: 'Draft' })).rejects.toThrow('409 Conflict');
    await expect(s.deletePrecisionOption('pre-1')).rejects.toThrow('409 Conflict');

    await expect(s.addMachine({ id: 'mac-2', name: 'Dragon', model: 'D400', buildVolume: [400, 400, 400], nozzleDiameter: 0.4, costPerHour: 200, family: 'fdm', processId: 'p1', isAvailable: true })).rejects.toThrow('409 Conflict');
    await expect(s.updateMachine('mac-1', { name: 'Julia Pro' })).rejects.toThrow('409 Conflict');
    await expect(s.deleteMachine('mac-1')).rejects.toThrow('409 Conflict');

    const after = useAdminStore.getState();
    expect(after.materials).toHaveLength(1);
    expect(after.materials[0].name).toBe('PLA');
    expect(after.infillOptions).toHaveLength(1);
    expect(after.infillOptions[0].name).toBe('20%');
    expect(after.precisionOptions).toHaveLength(1);
    expect(after.precisionOptions[0].name).toBe('Standard');
    expect(after.machines).toHaveLength(1);
    expect(after.machines[0].name).toBe('Julia');
    expect(invalidateMock).not.toHaveBeenCalled();
  });
});
