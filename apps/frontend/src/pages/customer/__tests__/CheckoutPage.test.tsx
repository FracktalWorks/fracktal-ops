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

describe('CheckoutPage — an account fills it in', () => {
  beforeEach(() => {
    seedCartWithOnePricedItem();
    useCheckoutFormStore.getState().reset();
    mockPost.mockReset();
    mockPut.mockReset();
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

    fireEvent.change(screen.getByPlaceholderText('Street address, building, suite'), { target: { value: '5 Lab Lane' } });
    fireEvent.change(screen.getByPlaceholderText('City'), { target: { value: 'Pune' } });
    fireEvent.change(screen.getByPlaceholderText('State'), { target: { value: 'Maharashtra' } });
    fireEvent.change(screen.getByPlaceholderText('PIN'), { target: { value: '411001' } });
    expect(screen.getByRole('checkbox', { name: /save this address to my account/i })).toBeChecked();

    mockPost.mockImplementation((url: string) =>
      Promise.resolve({ data: url === '/account/addresses'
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
    expect(mockPost).not.toHaveBeenCalled();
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
});
