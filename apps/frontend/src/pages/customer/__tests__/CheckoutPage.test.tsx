import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import CheckoutPage from '../CheckoutPage';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useCheckoutFormStore } from '@/store/checkoutFormStore';

// Regression coverage for issue #158 ("checkout page does not indicate
// which required field is missing"). validateForm() always computed
// per-field messages into `errors` state -- they just weren't rendered
// anywhere except the password field, and the submit-time toast only ever
// said "Please fill in all required fields". This exercises the real
// component: submit with required fields empty, confirm the specific
// per-field messages actually render, and confirm no network call is made
// (validation must block submission, not just warn after the fact).

vi.mock('@/hooks/useReferenceData', () => ({
  useAllReferenceData: () => ({ infillOptions: [], precisionOptions: [] }),
}));

const { mockPost, mockGet } = vi.hoisted(() => ({
  mockPost: vi.fn(),
  mockGet: vi.fn().mockResolvedValue({ data: {} }),
}));
vi.mock('axios', () => {
  const stub = {
    post: (...args: any[]) => mockPost(...args),
    get: (...args: any[]) => mockGet(...args),
    create: () => ({
      get: (...args: any[]) => mockGet(...args),
      post: (...args: any[]) => mockPost(...args),
      interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } },
    }),
  };
  return { default: stub, ...stub };
});

vi.mock('@/lib/razorpay', () => ({
  openRazorpayCheckout: vi.fn(),
  pollForOrderPaid: vi.fn(),
}));

// Real WebGL/three.js doesn't run under jsdom -- not under test here.
vi.mock('@/components/quote/ModelViewer', () => ({ ModelViewer: () => null }));
vi.mock('@/components/parts/ModelThumbnail', () => ({ ModelThumbnail: () => null }));

function seedCartWithOnePricedItem() {
  useCustomerJobStore.setState({
    cart: [
      {
        jobItemId: 'item-1',
        quantity: 1,
        unitPrice: 100,
        totalPrice: 100,
        addedToCartAt: new Date(),
        jobItem: {
          id: 'item-1',
          file: { id: 'file-1', name: 'bracket.stl', size: 0, type: '.stl', url: 'https://files.example.com/bracket.stl', uploadedAt: new Date() },
          config: { materialId: 'mat-1', color: 'White', quantity: 1, infillPercent: 20 },
          pricing: { unitPrice: 100, totalPrice: 100, quoteLineId: 'quote-1', breakdown: { materialCost: 50, printingCost: 40, finishingCost: 10 }, estimatedDays: 3 },
          viewer: { rotation: [0, 0, 0], zoom: 1 },
          revision: 1,
          existsInLibrary: false,
          addedAt: new Date(),
        },
      } as any,
    ],
  });
}

describe('CheckoutPage — field-level validation errors & disabled submit gate', () => {
  beforeEach(() => {
    seedCartWithOnePricedItem();
    useCheckoutFormStore.getState().reset();
    mockPost.mockClear();
  });

  afterEach(() => {
    cleanup();
    useCustomerJobStore.setState({ cart: [] });
  });

  it('keeps Place Order button disabled when required fields are empty, and shows advisory text', () => {
    render(
      <MemoryRouter>
        <CheckoutPage />
      </MemoryRouter>
    );

    const placeOrderBtn = screen.getByRole('button', { name: /place order/i });
    expect(placeOrderBtn).toBeDisabled();
    expect(
      screen.getByText('Please complete all required customer & delivery fields to continue.')
    ).toBeInTheDocument();
    const checkoutCalls = mockPost.mock.calls.filter(
      ([url]) => String(url).includes('/customers/checkout') && !String(url).includes('shipping-estimate'),
    );
    expect(checkoutCalls).toHaveLength(0);
  });

  it('enables Place Order button once all required details are valid and permits order submission', async () => {
    render(
      <MemoryRouter>
        <CheckoutPage />
      </MemoryRouter>
    );

    const placeOrderBtn = screen.getByRole('button', { name: /place order/i });
    expect(placeOrderBtn).toBeDisabled();

    // Fill in required fields
    fireEvent.change(screen.getByPlaceholderText('Enter full name'), { target: { value: 'Jane Doe' } });
    fireEvent.change(screen.getByPlaceholderText('name@company.com'), { target: { value: 'jane@example.com' } });
    fireEvent.change(screen.getByPlaceholderText('Phone number'), { target: { value: '9876543210' } });

    // Now button should be enabled
    expect(placeOrderBtn).not.toBeDisabled();

    mockPost.mockResolvedValueOnce({ data: { orderId: 'ord-123', orderNumber: 'FW-1001' } });
    fireEvent.click(placeOrderBtn);

    expect(mockPost).toHaveBeenCalled();
  });

  it('review mode: parts in manual review show no price, and the total is an estimate for ready parts', async () => {
    (globalThis as any).__reviewBeforePayment = true;
    mockGet.mockResolvedValueOnce({ data: {
      id: 'o1', orderNumber: 'FW-1', status: 'model_confirmed', subtotal: 5732.98, reviewBeforePayment: true,
      items: [
        { id: 'a', fileName: 'laptop-stand.stl', quantity: 1, totalPrice: 1478.35, reviewReason: null },
        { id: 'b', fileName: 'cassetto.stl', quantity: 1, totalPrice: 1913.53, reviewReason: null },
        { id: 'c', fileName: 'Stanford_Bunny.stl', quantity: 1, totalPrice: 0, reviewReason: 'DFM consult (score 67)' },
        { id: 'd', fileName: 'ratata.stl', quantity: 1, totalPrice: 0, reviewReason: "Couldn't be priced automatically" },
      ],
    } });
    try {
      render(
        <MemoryRouter initialEntries={['/checkout?orderId=o1']}>
          <CheckoutPage />
        </MemoryRouter>
      );
      expect(await screen.findByTestId('review-parts-row')).toHaveTextContent('2 parts in manual review');
      expect(screen.queryByText(/2,341\.10/)).not.toBeInTheDocument();
      expect(screen.getAllByText('Priced in our quote')).toHaveLength(2);
      // Ready parts only: 1,478.35 + 1,913.53, two decimals everywhere.
      expect(screen.getByText('₹3,391.88')).toBeInTheDocument();
      expect(screen.getByText('Estimated total')).toBeInTheDocument();
      expect(screen.getByTestId('review-estimate-note')).toHaveTextContent(/Nothing is charged now/);
    } finally {
      (globalThis as any).__reviewBeforePayment = false;
    }
  });

  it('review mode: a passing part with only a customer question stays priced in the estimate (#645)', async () => {
    (globalThis as any).__reviewBeforePayment = true;
    mockGet.mockResolvedValueOnce({ data: {
      id: 'o-q', orderNumber: 'FW-Q', status: 'model_confirmed', subtotal: 500, reviewBeforePayment: true,
      items: [
        { id: 'p1', fileName: 'bracket.stl', quantity: 1, totalPrice: 500, reviewReason: 'Customer asked: Matte finish?' },
        { id: 'p2', fileName: 'bad-mesh.stl', quantity: 1, totalPrice: 0, reviewReason: 'DFM block (score 12)' },
      ],
    } });
    try {
      render(
        <MemoryRouter initialEntries={['/checkout?orderId=o-q']}>
          <CheckoutPage />
        </MemoryRouter>
      );
      expect(await screen.findByTestId('review-parts-row')).toHaveTextContent('1 part in manual review');
      expect(screen.getAllByText('Priced in our quote')).toHaveLength(1);
      expect(screen.getAllByText('₹500.00').length).toBeGreaterThanOrEqual(1);
    } finally {
      (globalThis as any).__reviewBeforePayment = false;
    }
  });

  it('offers Remove only on a checkout draft with more than one part (#402)', async () => {
    const order = (status: string, ids: string[]) => ({ data: {
      id: 'o2', orderNumber: 'FW-2', status, subtotal: 200, reviewBeforePayment: false,
      items: ids.map((id) => ({ id, fileName: `${id}.stl`, quantity: 1, totalPrice: 100, reviewReason: null })),
    } });
    const cases: [string, string[], number][] = [
      ['model_confirmed', ['a', 'b'], 2],  // a draft with two parts: each can go
      ['model_confirmed', ['a'], 0],       // the only part: removing it would leave an empty order
      ['placed', ['a', 'b'], 0],           // placed: the server refuses any removal
    ];
    for (const [status, ids, expected] of cases) {
      mockGet.mockResolvedValue(order(status, ids));
      render(
        <MemoryRouter initialEntries={['/checkout?orderId=o2']}>
          <CheckoutPage />
        </MemoryRouter>
      );
      await screen.findByText(`${ids[0]}.stl`);
      expect(screen.queryAllByTitle('Remove item')).toHaveLength(expected);
      cleanup();
    }
    mockGet.mockResolvedValue({ data: {} });
  });

  it('disables Place Order button if an invalid email format is entered', () => {
    render(
      <MemoryRouter>
        <CheckoutPage />
      </MemoryRouter>
    );

    const placeOrderBtn = screen.getByRole('button', { name: /place order/i });

    fireEvent.change(screen.getByPlaceholderText('Enter full name'), { target: { value: 'Jane Doe' } });
    fireEvent.change(screen.getByPlaceholderText('name@company.com'), { target: { value: 'invalid-email' } });
    fireEvent.change(screen.getByPlaceholderText('Phone number'), { target: { value: '9876543210' } });

    expect(placeOrderBtn).toBeDisabled();
  });

  it('does not prefill customer or delivery fields when fetched order is masked', async () => {
    mockGet.mockResolvedValueOnce({
      data: {
        id: 'guest-ord-1',
        orderNumber: 'FW-GUEST-1',
        status: 'model_confirmed',
        subtotal: 500,
        deliveryCost: 0,
        taxAmount: 90,
        totalAmount: 590,
        masked: true,
        customer: {
          name: 'A*** W***',
          company: 'C***',
          email: 'a***@e***.com',
          phone: '******3210',
          address: 'Hidden: log in to see',
          city: 'Hidden',
          state: 'Hidden',
          pincode: '000000',
        },
        items: [
          { id: 'item-1', quantity: 1, material: 'PLA', unitPrice: 500, totalPrice: 500 },
        ],
      },
    });

    render(
      <MemoryRouter initialEntries={['/checkout?orderId=guest-ord-1']}>
        <CheckoutPage />
      </MemoryRouter>
    );

    await screen.findByText('3D model file');
    expect((screen.getByPlaceholderText('Enter full name') as HTMLInputElement).value).toBe('');
    expect((screen.getByPlaceholderText('name@company.com') as HTMLInputElement).value).toBe('');
    expect((screen.getByPlaceholderText('Phone number') as HTMLInputElement).value).toBe('');
    expect(useCheckoutFormStore.getState().customer.fullName).toBe('');
    expect(useCheckoutFormStore.getState().delivery.address.line1).toBe('');
  });

  it('prefills customer and delivery fields normally when fetched order is unmasked', async () => {
    mockGet.mockResolvedValueOnce({
      data: {
        id: 'owner-ord-1',
        orderNumber: 'FW-OWNER-1',
        status: 'model_confirmed',
        subtotal: 500,
        deliveryCost: 0,
        taxAmount: 90,
        totalAmount: 590,
        customer: {
          name: 'Alice Walker',
          company: 'Walker Labs',
          email: 'alice@example.com',
          phone: '9876543210',
          address: '42 Tech Park',
          city: 'Bengaluru',
          state: 'Karnataka',
          pincode: '560001',
        },
        items: [
          { id: 'item-1', fileName: 'bracket.stl', quantity: 1, materialName: 'PLA', unitPrice: 500, totalPrice: 500 },
        ],
      },
    });

    render(
      <MemoryRouter initialEntries={['/checkout?orderId=owner-ord-1']}>
        <CheckoutPage />
      </MemoryRouter>
    );

    expect(await screen.findByDisplayValue('Alice Walker')).toBeInTheDocument();
    expect(screen.getByDisplayValue('alice@example.com')).toBeInTheDocument();
    expect(screen.getByDisplayValue('9876543210')).toBeInTheDocument();
    expect(useCheckoutFormStore.getState().delivery.address.line1).toBe('42 Tech Park');
    expect(useCheckoutFormStore.getState().delivery.address.postalCode).toBe('560001');
  });
});

describe('CheckoutPage — server-calculated shipping estimate (#558)', () => {
  beforeEach(() => {
    seedCartWithOnePricedItem();
    useCheckoutFormStore.getState().reset();
    mockPost.mockReset();
    mockGet.mockReset().mockResolvedValue({ data: {} });
  });

  afterEach(() => {
    cleanup();
    useCustomerJobStore.setState({ cart: [] });
  });

  it('displays server-calculated ₹40 courier estimate (not hardcoded ₹150) and updates total when courier is selected', async () => {
    mockPost.mockImplementation(async (url: string) => {
      if (url.includes('/checkout/shipping-estimate')) {
        return { data: { deliveryMethod: 'courier', deliveryCost: 40, deliveryCostPaise: 4000, estimatedDays: 7 } };
      }
      return { data: { orderId: 'ord-123', orderNumber: 'FW-1001' } };
    });

    render(
      <MemoryRouter>
        <CheckoutPage />
      </MemoryRouter>
    );

    expect(await screen.findByTestId('delivery-option-cost-courier')).toHaveTextContent('₹40.00');
    expect(screen.queryByText('₹150')).not.toBeInTheDocument();
    expect(screen.getByTestId('checkout-shipping-cost')).toHaveTextContent('Free');
    expect(screen.getByTestId('checkout-total')).toHaveTextContent('₹118.00');

    // Switch to Standard Courier -> shipping row and total update to server estimate
    fireEvent.click(screen.getByText('Standard Courier'));
    expect(screen.getByTestId('checkout-shipping-cost')).toHaveTextContent('₹40.00');
    // Subtotal 100 + Tax 18 + Shipping 40 = 158.00
    expect(screen.getByTestId('checkout-total')).toHaveTextContent('₹158.00');
  });

  it('blocks courier submission when shipping estimate fails and never silently falls back to ₹0 or ₹150', async () => {
    mockPost.mockImplementation(async (url: string) => {
      if (url.includes('/checkout/shipping-estimate')) {
        throw new Error('Network error');
      }
      return { data: {} };
    });

    useCheckoutFormStore.getState().setCustomer({
      fullName: 'Asha',
      company: '',
      email: 'asha@example.com',
      phone: '9876543210',
    });
    useCheckoutFormStore.getState().setDelivery({
      method: 'courier',
      address: { line1: '12 MG Rd', line2: '', city: 'Bengaluru', state: 'Karnataka', postalCode: '560001', country: 'India' },
    });

    render(
      <MemoryRouter>
        <CheckoutPage />
      </MemoryRouter>
    );

    expect(await screen.findByTestId('shipping-estimate-error')).toBeInTheDocument();
    expect(screen.getByTestId('checkout-shipping-cost')).toHaveTextContent('Unavailable');
    expect(screen.getByTestId('checkout-total')).toHaveTextContent('—');
    expect(screen.getByRole('button', { name: /place order/i })).toBeDisabled();
  });

  it('sends expectedDeliveryCostPaise on courier checkout and refreshes estimate on 409 stale-shipping conflict', async () => {
    let estimateCalls = 0;
    mockPost.mockImplementation(async (url: string, body: any) => {
      if (url.includes('/checkout/shipping-estimate')) {
        estimateCalls += 1;
        return estimateCalls === 1
          ? { data: { deliveryMethod: 'courier', deliveryCost: 40, deliveryCostPaise: 4000, estimatedDays: 7 } }
          : { data: { deliveryMethod: 'courier', deliveryCost: 184, deliveryCostPaise: 18400, estimatedDays: 7 } };
      }
      if (url.includes('/customers/checkout')) {
        if (body.expectedDeliveryCostPaise === 4000) {
          throw { response: { status: 409, data: { detail: 'Shipping charge changed to ₹184.00.' } } };
        }
        return { data: { orderId: 'ord-ok', orderNumber: 'FW-OK' } };
      }
      return { data: {} };
    });

    useCheckoutFormStore.getState().setCustomer({
      fullName: 'Asha',
      company: '',
      email: 'asha@example.com',
      phone: '9876543210',
    });
    useCheckoutFormStore.getState().setDelivery({
      method: 'courier',
      address: { line1: '12 MG Rd', line2: '', city: 'Bengaluru', state: 'Karnataka', postalCode: '560001', country: 'India' },
    });

    render(
      <MemoryRouter>
        <CheckoutPage />
      </MemoryRouter>
    );

    expect(await screen.findByTestId('checkout-shipping-cost')).toHaveTextContent('₹40.00');
    fireEvent.click(screen.getByRole('button', { name: /place order/i }));

    // 409 triggers re-fetch -> updated ₹184.00 estimate is displayed
    expect(await screen.findByTestId('checkout-shipping-cost')).toHaveTextContent('₹184.00');
    expect(screen.getByTestId('checkout-total')).toHaveTextContent('₹302.00');
  });

  it('opens the courier notice dialog and shows "To be quoted" for review-mode courier orders', async () => {
    (globalThis as any).__reviewBeforePayment = true;
    mockGet.mockResolvedValueOnce({
      data: {
        id: 'o-rev-courier',
        orderNumber: 'FW-REV-C',
        status: 'model_confirmed',
        subtotal: 500,
        reviewBeforePayment: true,
        items: [
          { id: 'p1', fileName: 'gear.stl', quantity: 1, totalPrice: 500, reviewReason: null },
        ],
      },
    });
    try {
      render(
        <MemoryRouter initialEntries={['/checkout?orderId=o-rev-courier']}>
          <CheckoutPage />
        </MemoryRouter>
      );

      await screen.findByText('gear.stl');
      fireEvent.click(screen.getByText('Standard Courier'));

      expect(await screen.findByTestId('courier-quote-notice-dialog')).toBeInTheDocument();
      expect(screen.getByText('Standard Courier Delivery Charges')).toBeInTheDocument();
      expect(screen.getByTestId('delivery-option-cost-courier')).toHaveTextContent('To be quoted');
      expect(screen.getByTestId('checkout-shipping-cost')).toHaveTextContent('To be quoted');
    } finally {
      (globalThis as any).__reviewBeforePayment = false;
    }
  });
});
