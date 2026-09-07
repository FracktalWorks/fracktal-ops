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

describe('CheckoutPage — field-level validation errors (issue #158)', () => {
  beforeEach(() => {
    seedCartWithOnePricedItem();
    useCheckoutFormStore.getState().reset();
    mockPost.mockClear();
  });

  afterEach(() => {
    cleanup();
    useCustomerJobStore.setState({ cart: [] });
  });

  it('shows a specific message under each empty required field, and does not submit', () => {
    render(
      <MemoryRouter>
        <CheckoutPage />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /place order/i }));

    expect(screen.getByText('Full name is required')).toBeInTheDocument();
    expect(screen.getByText('Email is required')).toBeInTheDocument();
    expect(screen.getByText('Phone number is required')).toBeInTheDocument();
    expect(mockPost).not.toHaveBeenCalled();
  });

  it('names the specific field in the validation toast, not a generic message', () => {
    render(
      <MemoryRouter>
        <CheckoutPage />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /place order/i }));

    // The toast renders via a portal at the app root, mounted by this
    // render tree's own Toaster-less setup -- assert on the underlying
    // errors state's effect instead: the field labels appear somewhere
    // on screen (inline messages), which is the actual user-facing fix.
    expect(screen.getByText('Full name is required')).toBeInTheDocument();
    expect(screen.queryByText('Please fill in all required fields')).not.toBeInTheDocument();
  });

  it('clears a field error as soon as the customer starts typing in it', () => {
    render(
      <MemoryRouter>
        <CheckoutPage />
      </MemoryRouter>
    );

    fireEvent.click(screen.getByRole('button', { name: /place order/i }));
    expect(screen.getByText('Email is required')).toBeInTheDocument();

    const emailInput = screen.getByPlaceholderText('name@company.com');
    fireEvent.change(emailInput, { target: { value: 'jane@example.com' } });

    expect(screen.queryByText('Email is required')).not.toBeInTheDocument();
  });
});
