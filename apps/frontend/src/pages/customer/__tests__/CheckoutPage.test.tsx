import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, cleanup, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import CheckoutPage from '../CheckoutPage';
import { useCustomerJobStore } from '@/store/customerJobStore';
import { useCheckoutFormStore } from '@/store/checkoutFormStore';
import { useCustomerAuthStore } from '@/store/authStore';

// Checkout needs a logged-in customer (2026-10-29) and fills itself from
// their account: contact details and their default saved address, so a
// returning customer doesn't type them again. Per-field validation (#158)
// still applies when something is missing or edited for this order.

vi.mock('@/hooks/useReferenceData', () => ({
  useAllReferenceData: () => ({ infillOptions: [], precisionOptions: [] }),
}));

const { mockPost, mockGet, mockPut } = vi.hoisted(() => ({
  mockPost: vi.fn(),
  mockGet: vi.fn(),
  mockPut: vi.fn(),
}));
vi.mock('axios', () => {
  const stub = {
    post: (...args: any[]) => mockPost(...args),
    get: (...args: any[]) => mockGet(...args),
    put: (...args: any[]) => mockPut(...args),
    create: () => ({
      get: (...args: any[]) => mockGet(...args),
      post: (...args: any[]) => mockPost(...args),
      put: (...args: any[]) => mockPut(...args),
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

// A token the auth store reads as unexpired.
const b64 = (o: object) => btoa(JSON.stringify(o)).replace(/=+$/, '');
const TOKEN = `${b64({ alg: 'HS256' })}.${b64({ sub: 'user-1', exp: Math.floor(Date.now() / 1000) + 3600 })}.sig`;

const OFFICE = { id: 'addr-office', label: 'Office', line1: '12 MG Road', line2: '2nd floor', city: 'Bengaluru',
                 state: 'Karnataka', pincode: '560001', country: 'India', isDefault: true };
const FACTORY = { id: 'addr-factory', label: 'Factory', line1: 'Plot 7, Peenya', line2: null, city: 'Bengaluru',
                  state: 'Karnataka', pincode: '560058', country: 'India', isDefault: false };
const ACCOUNT = { id: 'user-1', name: 'Jane Doe', email: 'jane@example.com', phone: '9876543210',
                  company: 'Acme', emailVerified: true, addresses: [OFFICE, FACTORY] };

function serveAccount(account: object, order?: object) {
  mockGet.mockImplementation((url: string) => {
    if (url === '/account') return Promise.resolve({ data: account });
    if (order && url.includes('/customers/orders/')) return Promise.resolve({ data: order });
    return Promise.resolve({ data: {} });
  });
}

function logIn() {
  useCustomerAuthStore.setState({
    token: TOKEN, isAuthenticated: true, expiredUserId: null,
    user: { id: 'user-1', name: 'Jane Doe', email: 'jane@example.com' },
  });
}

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

function renderCheckout(entry = '/checkout') {
  return render(
    <MemoryRouter initialEntries={[entry]}>
      <Routes>
        <Route path="/checkout" element={<CheckoutPage />} />
        <Route path="/login" element={<p>Login page</p>} />
        <Route path="/orders" element={<p>Orders page</p>} />
        <Route path="/" element={<p>Home</p>} />
      </Routes>
    </MemoryRouter>
  );
}

const placeOrderButton = () => screen.getByRole('button', { name: /place order/i });

// Checkout asks the server for the courier charge (#558); courier can't be
// ordered until it has one.
const COURIER_40 = { deliveryMethod: 'courier', deliveryCost: 40, deliveryCostPaise: 4000, estimatedDays: 7 };
function answerShippingEstimate() {
  mockPost.mockImplementation((url: string) =>
    Promise.resolve({ data: String(url).includes('/checkout/shipping-estimate') ? COURIER_40 : {} }));
}
// Calls that place an order, not the shipping estimate.
const checkoutCalls = () => mockPost.mock.calls.filter(
  ([url]) => String(url).includes('/customers/checkout') && !String(url).includes('shipping-estimate'),
);

describe('CheckoutPage — an account fills it in', () => {
  beforeEach(() => {
    seedCartWithOnePricedItem();
    useCheckoutFormStore.getState().reset();
    mockPost.mockReset();
    mockPut.mockReset();
    answerShippingEstimate();
    serveAccount(ACCOUNT);
    logIn();
  });

  afterEach(() => {
    cleanup();
    useCustomerJobStore.setState({ cart: [] });
    useCustomerAuthStore.setState({ token: null, user: null, isAuthenticated: false, expiredUserId: null });
  });

  it('sends a logged-out visitor to log in, and back here afterwards', async () => {
    useCustomerAuthStore.setState({ token: null, user: null, isAuthenticated: false });
    seedCartWithOnePricedItem(); // logging out cleared it; a visitor arrives with parts
    renderCheckout();
    expect(await screen.findByText('Login page')).toBeInTheDocument();
  });

  it('shows the saved contact details, ready to order without typing anything', async () => {
    renderCheckout();
    expect(await screen.findByText('Jane Doe')).toBeInTheDocument();
    expect(screen.getByText('jane@example.com')).toBeInTheDocument();
    expect(screen.getByText('9876543210')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /edit for this order/i })).toBeInTheDocument();
    await waitFor(() => expect(placeOrderButton()).not.toBeDisabled());
  });

  it('delivers to the default saved address, and switching to another needs no typing', async () => {
    renderCheckout();
    await screen.findByText('Jane Doe');
    fireEvent.click(screen.getByRole('button', { name: /courier/i }));

    const office = await screen.findByRole('radio', { name: /office/i });
    expect(office).toBeChecked();
    expect(screen.getByText('12 MG Road, 2nd floor, Bengaluru, Karnataka 560001')).toBeInTheDocument();
    expect(placeOrderButton()).not.toBeDisabled();

    fireEvent.click(screen.getByRole('radio', { name: /factory/i }));
    expect(useCheckoutFormStore.getState().delivery.address).toMatchObject({ line1: 'Plot 7, Peenya', postalCode: '560058' });
    expect(placeOrderButton()).not.toBeDisabled();
  });

  it('a new address typed at checkout is saved to the account when the order is placed', async () => {
    renderCheckout();
    await screen.findByText('Jane Doe');
    fireEvent.click(screen.getByRole('button', { name: /courier/i }));
    fireEvent.click(await screen.findByRole('radio', { name: /deliver to a different address/i }));
    expect(placeOrderButton()).toBeDisabled();
    await waitFor(() => expect(screen.getByTestId('checkout-shipping-cost')).toHaveTextContent('₹40.00'));

    fireEvent.change(screen.getByPlaceholderText('Street address, building, suite'), { target: { value: '5 Lab Lane' } });
    fireEvent.change(screen.getByPlaceholderText('City'), { target: { value: 'Pune' } });
    fireEvent.change(screen.getByPlaceholderText('State'), { target: { value: 'Maharashtra' } });
    fireEvent.change(screen.getByPlaceholderText('PIN'), { target: { value: '411001' } });
    expect(screen.getByRole('checkbox', { name: /save this address to my account/i })).toBeChecked();

    mockPost.mockImplementation((url: string) =>
      String(url).includes('/checkout/shipping-estimate')
        ? Promise.resolve({ data: COURIER_40 })
        : Promise.resolve({ data: url === '/account/addresses'
          ? { ...FACTORY, id: 'addr-new', line1: '5 Lab Lane' }
          : { orderId: 'ord-123', orderNumber: 'FW-1001' } }));
    fireEvent.click(placeOrderButton());

    await waitFor(() => expect(mockPost.mock.calls.some(([url]) => String(url).endsWith('/customers/checkout'))).toBe(true));
    const saved = mockPost.mock.calls.find(([url]) => url === '/account/addresses');
    expect(saved?.[1]).toMatchObject({ line1: '5 Lab Lane', city: 'Pune', pincode: '411001', isDefault: false });
  });

  it('missing details are asked for: no phone on the account opens the form', async () => {
    serveAccount({ ...ACCOUNT, phone: null });
    renderCheckout();
    const phone = await screen.findByPlaceholderText('Phone number');
    expect(placeOrderButton()).toBeDisabled();
    expect(screen.getByText('Please complete all required customer & delivery fields to enable Place Order.')).toBeInTheDocument();

    fireEvent.change(phone, { target: { value: '9876543210' } });
    expect(placeOrderButton()).not.toBeDisabled();
    // The page asks for a shipping estimate on load (#558); no order is placed.
    expect(checkoutCalls()).toHaveLength(0);
  });

  it('the order email is the login email: it can be seen but not changed', async () => {
    renderCheckout();
    fireEvent.click(await screen.findByRole('button', { name: /edit for this order/i }));
    const email = screen.getByPlaceholderText('name@company.com');
    expect(email).toHaveValue('jane@example.com');
    expect(email).toHaveAttribute('readonly');
  });

  it('review mode: parts in manual review show no price, and the total is an estimate for ready parts', async () => {
    (globalThis as any).__reviewBeforePayment = true;
    serveAccount(ACCOUNT, {
      id: 'o1', orderNumber: 'FW-1', status: 'model_confirmed', subtotal: 5732.98, reviewBeforePayment: true,
      items: [
        { id: 'a', fileName: 'laptop-stand.stl', quantity: 1, totalPrice: 1478.35, reviewReason: null },
        { id: 'b', fileName: 'cassetto.stl', quantity: 1, totalPrice: 1913.53, reviewReason: null },
        { id: 'c', fileName: 'Stanford_Bunny.stl', quantity: 1, totalPrice: 2341.1, reviewReason: 'DFM consult (score 67)' },
        { id: 'd', fileName: 'ratata.stl', quantity: 1, totalPrice: 0, reviewReason: "Couldn't be priced automatically" },
      ],
    });
    try {
      renderCheckout('/checkout?orderId=o1');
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

  it('offers Remove only on a checkout draft with more than one part (#402)', async () => {
    const order = (status: string, ids: string[]) => ({
      id: 'o2', orderNumber: 'FW-2', status, subtotal: 200, reviewBeforePayment: false,
      items: ids.map((id) => ({ id, fileName: `${id}.stl`, quantity: 1, totalPrice: 100, reviewReason: null })),
    });
    const cases: [string, string[], number][] = [
      ['model_confirmed', ['a', 'b'], 2],  // a draft with two parts: each can go
      ['model_confirmed', ['a'], 0],       // the only part: removing it would leave an empty order
      ['placed', ['a', 'b'], 0],           // placed: the server refuses any removal
    ];
    for (const [status, ids, expected] of cases) {
      serveAccount(ACCOUNT, order(status, ids));
      renderCheckout('/checkout?orderId=o2');
      await screen.findByText(`${ids[0]}.stl`);
      expect(screen.queryAllByTitle('Remove item')).toHaveLength(expected);
      cleanup();
    }
  });

  // #478: a masked order (the caller isn't its owner) must never put its
  // masked values into the form; the account still fills it.
  it('does not prefill customer or delivery fields from a masked order', async () => {
    serveAccount({ ...ACCOUNT, addresses: [] }, {
      id: 'guest-ord-1', orderNumber: 'FW-GUEST-1', status: 'model_confirmed',
      subtotal: 500, deliveryCost: 0, taxAmount: 90, totalAmount: 590, masked: true,
      customer: {
        name: 'A*** W***', company: 'C***', email: 'a***@e***.com', phone: '******3210',
        address: 'Hidden: log in to see', city: 'Hidden', state: 'Hidden', pincode: '000000',
      },
      items: [{ id: 'item-1', quantity: 1, material: 'PLA', unitPrice: 500, totalPrice: 500 }],
    });
    renderCheckout('/checkout?orderId=guest-ord-1');

    await screen.findByText('3D model file');
    await screen.findByText('Jane Doe');
    const form = useCheckoutFormStore.getState();
    expect(form.customer).toMatchObject({ fullName: 'Jane Doe', email: 'jane@example.com', phone: '9876543210' });
    expect(form.delivery.address.line1).toBe('');
    expect(screen.queryByText('A*** W***')).not.toBeInTheDocument();
  });

  it('prefills the delivery address from the customer\'s own unmasked order', async () => {
    serveAccount({ ...ACCOUNT, addresses: [] }, {
      id: 'owner-ord-1', orderNumber: 'FW-OWNER-1', status: 'model_confirmed',
      subtotal: 500, deliveryCost: 0, taxAmount: 90, totalAmount: 590,
      customer: {
        name: 'Jane Doe', company: 'Acme', email: 'jane@example.com', phone: '9876543210',
        address: '42 Tech Park', city: 'Bengaluru', state: 'Karnataka', pincode: '560001',
      },
      items: [{ id: 'item-1', fileName: 'bracket.stl', quantity: 1, materialName: 'PLA', unitPrice: 500, totalPrice: 500 }],
    });
    renderCheckout('/checkout?orderId=owner-ord-1');

    await screen.findByText('bracket.stl');
    await waitFor(() => expect(useCheckoutFormStore.getState().delivery.address.line1).toBe('42 Tech Park'));
    expect(useCheckoutFormStore.getState().delivery.address.postalCode).toBe('560001');
    expect(useCheckoutFormStore.getState().customer.email).toBe('jane@example.com');
  });
});

describe('CheckoutPage — server-calculated shipping estimate (#558)', () => {
  beforeEach(() => {
    seedCartWithOnePricedItem();
    useCheckoutFormStore.getState().reset();
    mockPost.mockReset();
    mockGet.mockReset();
    serveAccount({ ...ACCOUNT, addresses: [] });
    logIn();
  });

  afterEach(() => {
    cleanup();
    useCustomerJobStore.setState({ cart: [] });
    useCustomerAuthStore.setState({ token: null, user: null, isAuthenticated: false, expiredUserId: null });
  });

  it('displays server-calculated ₹40 courier estimate (not hardcoded ₹150) and updates total when courier is selected', async () => {
    mockPost.mockImplementation(async (url: string) => {
      if (url.includes('/checkout/shipping-estimate')) {
        return { data: COURIER_40 };
      }
      return { data: { orderId: 'ord-123', orderNumber: 'FW-1001' } };
    });

    renderCheckout();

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

    useCheckoutFormStore.getState().setDelivery({
      method: 'courier',
      address: { line1: '12 MG Rd', line2: '', city: 'Bengaluru', state: 'Karnataka', postalCode: '560001', country: 'India' },
    });

    renderCheckout();

    expect(await screen.findByTestId('shipping-estimate-error')).toBeInTheDocument();
    await screen.findByText('Jane Doe');
    expect(screen.getByTestId('checkout-shipping-cost')).toHaveTextContent('Unavailable');
    expect(screen.getByTestId('checkout-total')).toHaveTextContent('—');
    expect(placeOrderButton()).toBeDisabled();
  });

  it('sends expectedDeliveryCostPaise on courier checkout and refreshes estimate on 409 stale-shipping conflict', async () => {
    let estimateCalls = 0;
    mockPost.mockImplementation(async (url: string, body: any) => {
      if (url.includes('/checkout/shipping-estimate')) {
        estimateCalls += 1;
        return estimateCalls === 1
          ? { data: COURIER_40 }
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

    useCheckoutFormStore.getState().setDelivery({
      method: 'courier',
      address: { line1: '12 MG Rd', line2: '', city: 'Bengaluru', state: 'Karnataka', postalCode: '560001', country: 'India' },
    });

    renderCheckout();

    expect(await screen.findByTestId('checkout-shipping-cost')).toHaveTextContent('₹40.00');
    await screen.findByText('Jane Doe');
    await waitFor(() => expect(placeOrderButton()).not.toBeDisabled());
    fireEvent.click(placeOrderButton());

    // 409 triggers re-fetch -> updated ₹184.00 estimate is displayed
    await waitFor(() => expect(screen.getByTestId('checkout-shipping-cost')).toHaveTextContent('₹184.00'));
    expect(screen.getByTestId('checkout-total')).toHaveTextContent('₹302.00');
    expect(checkoutCalls()[0][1]).toMatchObject({ expectedDeliveryCostPaise: 4000 });
  });
});
