import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import OrderPage from '../OrderPage';
import axios from 'axios';
import * as api from '@/lib/api';
import { toast } from '@/hooks/use-toast';

vi.mock('axios', () => {
  const client = {
    get: vi.fn(),
    post: vi.fn(),
    interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    defaults: { timeout: 200000 },
  };
  return {
    default: {
      ...client,
      create: vi.fn(() => client),
    },
  };
});

vi.mock('@/hooks/use-toast', () => ({
  toast: vi.fn(),
}));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

const makeOrder = (status: string) => ({
  id: 'order-123',
  orderNumber: 'FW-1001',
  status,
  deliveryMethod: 'standard',
  subtotal: 1000,
  deliveryCost: 50,
  taxAmount: 180,
  totalAmount: 1230,
  placedAt: new Date().toISOString(),
  billingName: 'Customer Name',
  contactEmail: 'customer@example.com',
  deliveryLine1: '123 Test St',
  deliveryCity: 'City',
  deliveryPincode: '123456',
  customer: { name: 'Customer Name', email: 'customer@example.com' },
  items: [{ id: 'item-1', fileName: 'part.stl', quantity: 1, unitPrice: 1000, totalPrice: 1000 }],
});

function renderPage(orderId = 'order-123') {
  return render(
    <MemoryRouter initialEntries={[`/order/${orderId}`]}>
      <Routes>
        <Route path="/order/:id" element={<OrderPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('OrderPage Invoice Download', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it.each(['placed', 'confirmed', 'paid', 'in_production', 'ready', 'delivered', 'quote_approved'])(
    'displays the Download Order Summary button for eligible order status: %s',
    async (status) => {
      vi.mocked(axios.get).mockResolvedValueOnce({ data: makeOrder(status) });
      renderPage();

      await waitFor(() => expect(screen.getByText('FW-1001')).toBeInTheDocument());
      const btn = screen.getByTestId('download-invoice-btn');
      expect(btn).toBeInTheDocument();
      expect(btn).toHaveTextContent('Download Order Summary');
    },
  );

  it.each(['pending_payment', 'cancelled', 'refunded', 'model_confirmed'])(
    'does NOT display the Download Order Summary button for ineligible order status: %s',
    async (status) => {
      vi.mocked(axios.get).mockResolvedValueOnce({ data: makeOrder(status) });
      renderPage();

      if (status === 'model_confirmed') {
        await waitFor(() => expect(screen.getByText('Awaiting checkout')).toBeInTheDocument());
      } else {
        await waitFor(() => expect(screen.getByText('FW-1001')).toBeInTheDocument());
      }
      expect(screen.queryByTestId('download-invoice-btn')).not.toBeInTheDocument();
    },
  );

  it('triggers downloadOrderInvoice when clicked', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: makeOrder('paid') });
    const downloadSpy = vi.spyOn(api, 'downloadOrderInvoice').mockResolvedValueOnce();

    renderPage();
    await waitFor(() => expect(screen.getByTestId('download-invoice-btn')).toBeInTheDocument());

    const btn = screen.getByTestId('download-invoice-btn');
    fireEvent.click(btn);

    expect(downloadSpy).toHaveBeenCalledWith(
      'order-123',
      'FW-1001',
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
  });

  it('shows loading state during download and prevents duplicate clicks', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: makeOrder('confirmed') });
    let resolveDownload: () => void = () => {};
    const downloadPromise = new Promise<void>((resolve) => {
      resolveDownload = resolve;
    });
    const downloadSpy = vi.spyOn(api, 'downloadOrderInvoice').mockReturnValueOnce(downloadPromise);

    renderPage();
    await waitFor(() => expect(screen.getByTestId('download-invoice-btn')).toBeInTheDocument());

    const btn = screen.getByTestId('download-invoice-btn');
    fireEvent.click(btn);

    // Button should show loading state and be disabled
    expect(btn).toBeDisabled();
    expect(btn).toHaveTextContent('Downloading...');

    // Second click while loading should be ignored
    fireEvent.click(btn);
    expect(downloadSpy).toHaveBeenCalledTimes(1);

    // Resolve download
    resolveDownload();
    await waitFor(() => expect(btn).not.toBeDisabled());
    expect(btn).toHaveTextContent('Download Order Summary');
  });

  it('displays error toast when download fails', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: makeOrder('placed') });
    vi.spyOn(api, 'downloadOrderInvoice').mockRejectedValueOnce(new Error('Network error downloading PDF'));

    renderPage();
    await waitFor(() => expect(screen.getByTestId('download-invoice-btn')).toBeInTheDocument());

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
