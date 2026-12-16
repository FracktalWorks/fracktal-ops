import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';

const { addMachineMaterial, updateMachineMaterial, toast } = vi.hoisted(() => ({
  addMachineMaterial: vi.fn(), updateMachineMaterial: vi.fn(), toast: vi.fn(),
}));
vi.mock('@/store/adminStore', () => ({
  useAdminStore: () => ({ addMachineMaterial, updateMachineMaterial, deleteMachineMaterial: vi.fn() }),
}));
vi.mock('@/hooks/useReferenceData', () => ({
  useMachinesQuery: () => ({ data: [{ id: 'm1', name: 'Julia' }] }),
  useMaterialsQuery: () => ({ data: [{ id: 'mat1', name: 'PLA' }] }),
  useMachineMaterialsQuery: () => ({ data: [] }),
  useInvalidateReferenceData: () => ({ invalidateMachineMaterials: vi.fn() }),
}));
vi.mock('@/hooks/use-toast', () => ({ toast: (...a: unknown[]) => toast(...a) }));

import InternalMachineMaterials from '../InternalMachineMaterials';

async function openAndSave(value: string) {
  render(<InternalMachineMaterials />);
  fireEvent.click(screen.getByRole('button', { name: /add override/i }));
  fireEvent.change(await screen.findByPlaceholderText(/leave blank for none/i), { target: { value } });
  fireEvent.click(screen.getByRole('button', { name: /save override/i }));
}

describe('machine-material override save (#606)', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.alert = vi.fn();
  });

  it('a negative cost per hour is refused before anything is sent', async () => {
    await openAndSave('-5');
    expect(addMachineMaterial).not.toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith(expect.objectContaining({ variant: 'destructive' }));
  });

  it('the cost input does not go below zero', async () => {
    render(<InternalMachineMaterials />);
    fireEvent.click(screen.getByRole('button', { name: /add override/i }));
    expect(await screen.findByPlaceholderText(/leave blank for none/i)).toHaveAttribute('min', '0');
  });

  it('a valid cost (or none) is saved', async () => {
    addMachineMaterial.mockResolvedValue(undefined);
    await openAndSave('12.5');
    await waitFor(() => expect(addMachineMaterial).toHaveBeenCalledWith(expect.objectContaining({ costPerHourOverride: 12.5 })));
    expect(toast).not.toHaveBeenCalled();
  });

  it('a failed save shows a toast, not a blocking alert', async () => {
    addMachineMaterial.mockRejectedValue(new Error('409 Conflict'));
    await openAndSave('');
    await waitFor(() => expect(toast).toHaveBeenCalledWith(expect.objectContaining({ variant: 'destructive' })));
    expect(window.alert).not.toHaveBeenCalled();
  });
});
