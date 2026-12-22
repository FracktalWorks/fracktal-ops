import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import InternalMaterials from '../InternalMaterials';

// Clearing a material's own machine cost while editing must clear it. The
// page sent `undefined`, which drops out of the PATCH body, so the old rate
// stayed and kept hiding each machine's rate.

const { updateMaterialMock } = vi.hoisted(() => ({ updateMaterialMock: vi.fn() }));

vi.mock('@/hooks/use-toast', () => ({ toast: vi.fn() }));
vi.mock('@/store/adminStore', () => ({
  useAdminStore: () => ({ addMaterial: vi.fn(), updateMaterial: updateMaterialMock, deleteMaterial: vi.fn() }),
}));
vi.mock('@/hooks/useReferenceData', () => ({
  useMaterialsQuery: () => ({
    data: [{ id: 'nylon', name: 'Nylon', colors: [], pricePerGram: 25, family: 'fdm', machineCostPerHour: 200 }],
  }),
  useInvalidateReferenceData: () => ({ invalidateMaterials: vi.fn() }),
}));

describe('InternalMaterials machine cost', () => {
  it('clearing the machine cost while editing sends null so the save clears it', async () => {
    updateMaterialMock.mockResolvedValue(undefined);
    render(<InternalMaterials />);
    fireEvent.click(screen.getByTitle('Edit'));
    const rate = screen.getByPlaceholderText("Machine's own rate");
    expect(rate).toHaveValue(200);
    fireEvent.change(rate, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(updateMaterialMock).toHaveBeenCalledTimes(1));
    expect(updateMaterialMock.mock.calls[0][0]).toBe('nylon');
    expect(updateMaterialMock.mock.calls[0][1].machineCostPerHour).toBeNull();
  });
});
