import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import InternalOrderDetail from '../InternalOrderDetail';
import * as useInternalDataModule from '@/hooks/useInternalData';
import * as api from '@/lib/api';
import { toast } from '@/hooks/use-toast';

vi.mock('@/hooks/use-toast', () => ({
  toast: vi.fn(),
}));

const mockOrder = {
  id: 'ord_123',
  orderNumber: 'ORD-2026-001',
  status: 'placed',
  deliveryMethod: 'standard',
  deliveryCost: 50,
  estimatedDays: 3,
  paymentMethod: 'card',
  subtotal: 1000,
  taxAmount: 180,
  totalAmount: 1230,
  placedAt: new Date().toISOString(),
  updatedAt: new Date().toISOString(),
  sentToProductionAt: null,
  reviewedByStaff: false,
  customer: {
    id: 'cust_1',
    name: 'Jane Doe',
    email: 'jane@example.com',
  },
  items: [
    {
      id: 'item_1',
      jobItemId: 'job_1',
      quantity: 1,
      unitPrice: 1000,
      totalPrice: 1000,
      jobItem: {
        file: { name: 'bracket.stl', url: 'https://example.com/bracket.stl' },
        material: { name: 'PLA' },
        color: 'Black',
      },
    },
  ],
  quoteLineItems: [],
};

const mockInvalidateOrder = vi.fn();
const mockInvalidateOrders = vi.fn();

vi.mock('@/hooks/useInternalData', () => ({
  useOrderDetailQuery: vi.fn(),
  useInvalidateInternalData: () => ({
    invalidateOrder: mockInvalidateOrder,
    invalidateOrders: mockInvalidateOrders,
    invalidateQuotes: vi.fn(),
  }),
}));

vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

function renderPage(orderData: any = mockOrder) {
  vi.mocked(useInternalDataModule.useOrderDetailQuery).mockReturnValue({
    data: orderData,
    isLoading: false,
    error: null,
  } as any);

  return render(
    <MemoryRouter initialEntries={['/internal/orders/ord_123']}>
      <Routes>
        <Route path="/internal/orders/:id" element={<InternalOrderDetail />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('InternalOrderDetail Invoice Download', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('renders Download Order Summary button in the actions header for active orders', () => {
    renderPage();
    const btn = screen.getByTestId('download-invoice-btn');
    expect(btn).toBeInTheDocument();
    expect(btn).toHaveTextContent('Download Order Summary');
  });

  it.each(['model_confirmed', 'pending_payment', 'cancelled', 'refunded'])(
    'does NOT render Download Order Summary button for ineligible status: %s',
    (status) => {
      renderPage({ ...mockOrder, status });
      expect(screen.queryByTestId('download-invoice-btn')).not.toBeInTheDocument();
    },
  );

  it('calls downloadOrderInvoice with order id and orderNumber when clicked', async () => {
    const downloadSpy = vi.spyOn(api, 'downloadOrderInvoice').mockResolvedValueOnce();
    renderPage();

    const btn = screen.getByTestId('download-invoice-btn');
    fireEvent.click(btn);

    expect(downloadSpy).toHaveBeenCalledWith(
      'ord_123',
      'ORD-2026-001',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });

  it('shows loading state and prevents duplicate clicks', async () => {
    let resolveDownload: () => void = () => {};
    const downloadPromise = new Promise<void>((resolve) => {
      resolveDownload = resolve;
    });
    const downloadSpy = vi.spyOn(api, 'downloadOrderInvoice').mockReturnValueOnce(downloadPromise);

    renderPage();
    const btn = screen.getByTestId('download-invoice-btn');
    fireEvent.click(btn);

    expect(btn).toBeDisabled();
    expect(btn).toHaveTextContent('Downloading...');

    fireEvent.click(btn);
    expect(downloadSpy).toHaveBeenCalledTimes(1);

    resolveDownload();
    await waitFor(() => expect(btn).not.toBeDisabled());
    expect(btn).toHaveTextContent('Download Order Summary');
  });

  it('shows error toast when download fails', async () => {
    vi.spyOn(api, 'downloadOrderInvoice').mockRejectedValueOnce(new Error('Network error'));
    renderPage();

    const btn = screen.getByTestId('download-invoice-btn');
    fireEvent.click(btn);

    await waitFor(() => {
      expect(toast).toHaveBeenCalledWith(
        expect.objectContaining({
          title: 'Download failed',
          variant: 'destructive',
        }),
      );
    });
    expect(btn).not.toBeDisabled();
  });
});
