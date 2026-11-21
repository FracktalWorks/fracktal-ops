import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, waitFor, cleanup } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import OrderPage from '../OrderPage';
import axios from 'axios';

vi.mock('axios');
vi.mock('@/lib/api', () => ({
  getAuthHeaders: vi.fn(() => ({ Authorization: 'Bearer mock-token' })),
  extractErrorMessage: (err: any) => err?.message || 'Error loading order',
  requestGuestOrderVerification: vi.fn(),
  confirmGuestOrderVerification: vi.fn(),
}));
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

const maskedGuestOrder = {
  id: 'order-guest-uuid-1',
  orderNumber: 'FW-GUEST-01',
  status: 'placed',
  deliveryMethod: 'standard',
  subtotal: 2000,
  deliveryCost: 200,
  taxAmount: 300,
  totalAmount: 2500,
  placedAt: new Date().toISOString(),
  guestVerificationRequired: true,
  guestVerificationMaskedTarget: 's***@e***.com',
  billingName: 'G*** S***',
  contactEmail: 's***@e***.com',
  contactPhone: '******3210',
  deliveryLine1: '[Verified address on file]',
  deliveryCity: 'Bengaluru',
  deliveryPincode: '560001',
  customer: {
    name: 'G*** S***',
    email: 's***@e***.com',
    phone: '******3210',
    address: '[Verified address on file]',
  },
  items: [
    {
      id: 'item-1',
      fileName: 'secret_cad_part.stl',
      folderPath: null, // stripped for unverified guest
      quantity: 1,
      unitPrice: 2000,
      totalPrice: 2000,
    },
  ],
};

const verifiedGuestOrder = {
  ...maskedGuestOrder,
  guestVerificationRequired: false,
  guestVerificationMaskedTarget: undefined,
  billingName: 'Guest Shopper',
  contactEmail: 'shopper@example.com',
  contactPhone: '9876543210',
  deliveryLine1: '123 Guest Rd',
  customer: {
    name: 'Guest Shopper',
    email: 'shopper@example.com',
    phone: '9876543210',
    address: '123 Guest Rd',
  },
  items: [
    {
      id: 'item-1',
      fileName: 'secret_cad_part.stl',
      folderPath: '/api/files/models/secret_cad_part.stl?order_id=order-guest-uuid-1',
      quantity: 1,
      unitPrice: 2000,
      totalPrice: 2000,
    },
  ],
};

function renderPage(orderId = 'order-guest-uuid-1') {
  return render(
    <MemoryRouter initialEntries={[`/order/${orderId}`]}>
      <Routes>
        <Route path="/order/:id" element={<OrderPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe('OrderPage guest order security (Issue #478)', () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    sessionStorage.clear();
  });

  it('renders masked PII, guest verification card, and locked CAD badge for unverified guest orders', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: maskedGuestOrder });
    renderPage();

    await waitFor(() => expect(screen.getByText('FW-GUEST-01')).toBeInTheDocument());

    // PII should be masked
    expect(screen.getByText(/G\*\*\* S\*\*\*/)).toBeInTheDocument();
    expect(screen.getAllByText(/s\*\*\*@e\*\*\*\.com/).length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText(/\[Verified address on file\]/)).toBeInTheDocument();
    expect(screen.queryByText('shopper@example.com')).not.toBeInTheDocument();
    expect(screen.queryByText('123 Guest Rd')).not.toBeInTheDocument();

    // Guest verification card must be visible
    expect(screen.getByTestId('guest-verification-card')).toBeInTheDocument();
    expect(screen.getByTestId('guest-verify-email-input')).toBeInTheDocument();
    expect(screen.getByTestId('guest-verify-submit-btn')).toBeInTheDocument();

    // CAD download link must NOT be visible; CAD locked badge must be rendered
    expect(screen.queryByTestId('download-cad-item-1')).not.toBeInTheDocument();
    expect(screen.getByTestId('cad-locked-item-1')).toBeInTheDocument();
    expect(screen.getByText(/CAD Locked/i)).toBeInTheDocument();
  });

  it('renders unmasked PII and allows CAD download when guest order is verified', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({ data: verifiedGuestOrder });
    renderPage();

    await waitFor(() => expect(screen.getByText('FW-GUEST-01')).toBeInTheDocument());

    // PII should be unmasked
    expect(screen.getByText(/Guest Shopper/)).toBeInTheDocument();
    expect(screen.getByText(/shopper@example\.com/)).toBeInTheDocument();
    expect(screen.getByText(/123 Guest Rd/)).toBeInTheDocument();

    // Guest verification card should NOT be rendered
    expect(screen.queryByTestId('guest-verification-card')).not.toBeInTheDocument();

    // CAD download button should be rendered and CAD locked badge should NOT be rendered
    expect(screen.getByTestId('download-cad-item-1')).toBeInTheDocument();
    expect(screen.queryByTestId('cad-locked-item-1')).not.toBeInTheDocument();
  });
});
