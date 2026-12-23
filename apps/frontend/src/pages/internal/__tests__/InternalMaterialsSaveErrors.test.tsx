import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import InternalMaterials from '../InternalMaterials';

// #582: adminStore.addMaterial now rejects on a failed request. The page must
// keep the modal open and show a readable toast, including for a Pydantic 422
// whose `detail` is an array of objects (rendering that raw crashes the toast).

const { toastMock, addMaterialMock, invalidateMaterialsMock } = vi.hoisted(() => ({
  toastMock: vi.fn(),
  addMaterialMock: vi.fn(),
  invalidateMaterialsMock: vi.fn(),
}));

vi.mock('@/hooks/use-toast', () => ({ toast: toastMock }));

vi.mock('@/store/adminStore', () => ({
  useAdminStore: () => ({
    addMaterial: addMaterialMock,
    updateMaterial: vi.fn(),
    deleteMaterial: vi.fn(),
  }),
}));

vi.mock('@/hooks/useReferenceData', () => ({
  useMaterialsQuery: () => ({ data: [] }),
  useInvalidateReferenceData: () => ({ invalidateMaterials: invalidateMaterialsMock }),
}));

function openAndSubmit() {
  render(<InternalMaterials />);
  fireEvent.click(screen.getByRole('button', { name: /Add Material/ }));
  fireEvent.change(screen.getByPlaceholderText('e.g. PLA'), { target: { value: 'PETG' } });
  fireEvent.change(screen.getByPlaceholderText('e.g. 8'), { target: { value: '2.5' } });
  fireEvent.click(screen.getByRole('button', { name: 'Add' }));
}

describe('InternalMaterials save errors (#582)', () => {
  beforeEach(() => {
    toastMock.mockReset();
    addMaterialMock.mockReset();
    invalidateMaterialsMock.mockReset();
  });

  it('has no local-only Generic Materials tab (#602)', () => {
    render(<InternalMaterials />);
    expect(screen.queryByText(/generic materials/i)).toBeNull();
    expect(screen.queryByRole('button', { name: /fracktal materials/i })).toBeNull();
  });

  it('flattens a 422 array detail into text and keeps the modal open', async () => {
    addMaterialMock.mockRejectedValue({
      isAxiosError: true,
      response: {
        status: 422,
        data: {
          detail: [
            {
              type: 'int_from_float',
              loc: ['body', 'pricePerGram'],
              msg: 'Input should be a valid integer, got a number with a fractional part',
            },
          ],
        },
      },
    });

    openAndSubmit();

    await waitFor(() => expect(toastMock).toHaveBeenCalledTimes(1));
    expect(toastMock).toHaveBeenCalledWith(
      expect.objectContaining({
        title: 'Cannot add material',
        description: 'Input should be a valid integer, got a number with a fractional part',
        variant: 'destructive',
      }),
    );
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(invalidateMaterialsMock).not.toHaveBeenCalled();
  });

  it('closes the modal and shows no toast when the save succeeds', async () => {
    addMaterialMock.mockResolvedValue(undefined);

    openAndSubmit();

    await waitFor(() => expect(invalidateMaterialsMock).toHaveBeenCalledTimes(1));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(toastMock).not.toHaveBeenCalled();
  });
});
