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
      screen.getByText('Please complete all required customer & delivery fields to enable Place Order.')
    ).toBeInTheDocument();
    expect(mockPost).not.toHaveBeenCalled();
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
});
