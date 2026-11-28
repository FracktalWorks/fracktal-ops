import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import OrderPage from '../OrderPage';
import axios from 'axios';

vi.mock('axios');
vi.mock('@/lib/api', () => ({
  getAuthHeaders: () => ({ Authorization: 'Bearer mock-token' }),
  extractErrorMessage: (err: any) => err?.message || 'Error loading order',
}));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

const mockOrder = {
  id: 'o-download',
  orderNumber: 'FW-DL-1',
  status: 'placed',
  deliveryMethod: 'standard',
  subtotal: 100,
  deliveryCost: 40,
  taxAmount: 18,
  totalAmount: 158,
  placedAt: new Date().toISOString(),
  billingName: 'Test User',
  contactEmail: 'test@example.com',
  deliveryLine1: '123 Main St',
  deliveryCity: 'Bengaluru',
  deliveryPincode: '560001',
  customer: { name: 'Test User', email: 'test@example.com' },
  items: [
    {
      id: 'i1',
      fileName: 'bracket.stl',
      quantity: 1,
      unitPrice: 100,
      totalPrice: 100,
      folderPath: '/api/files/quote/bracket-hash.stl',
    },
    {
      id: 'i2',
      fileName: 'custom-part.stl',
      quantity: 2,
      unitPrice: 50,
      totalPrice: 100,
      folderPath: null,
    },
  ],
};

function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/order/o-download']}>
      <Routes>
        <Route path="/order/:id" element={<OrderPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('OrderPage CAD model download link (#492)', () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('renders "Download Model" link for items with folderPath and does not say "Project Folder"', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: mockOrder });
    renderPage();

    await waitFor(() => expect(screen.getByText('FW-DL-1')).toBeInTheDocument());

    // The misleading "Project Folder" label must not appear anywhere
    expect(screen.queryByText(/Project Folder/i)).not.toBeInTheDocument();

    // The download link should be rendered with "Download Model"
    const downloadLink = screen.getByRole('link', { name: /Download Model/i });
    expect(downloadLink).toBeInTheDocument();
    expect(downloadLink).toHaveAttribute('target', '_blank');
    expect(downloadLink).toHaveAttribute('rel', 'noopener noreferrer');
    expect(downloadLink).toHaveAttribute('download', 'bracket.stl');
    expect(downloadLink.getAttribute('href')).toContain('/api/files/quote/bracket-hash.stl');

    // Only 1 download link rendered since item 2 has no folderPath
    const allDownloadLinks = screen.getAllByRole('link', { name: /Download Model/i });
    expect(allDownloadLinks).toHaveLength(1);
  });
});
