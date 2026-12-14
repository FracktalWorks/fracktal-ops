import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import axios from 'axios';
import { retryOrderPayment } from '../orderPayment';
import * as razorpayLib from '../razorpay';

vi.mock('axios');
vi.mock('@/lib/api', () => ({
  getAuthHeaders: () => ({ Authorization: 'Bearer mock-token' }),
}));

describe('orderPayment — retryOrderPayment helper', () => {
  const backendUrl = 'http://localhost:8001/api';
  const orderId = 'test-order-123';

  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('aborts and alerts when live order is already paid without opening Razorpay', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: { id: orderId, status: 'paid' },
    });
    const openCheckoutSpy = vi.spyOn(razorpayLib, 'openRazorpayCheckout');
    const toastSpy = vi.fn();

    const result = await retryOrderPayment(orderId, backendUrl, { onToast: toastSpy });

    expect(result.outcome).toBe('already_paid');
    expect(result.orderPaid).toBe(true);
    expect(openCheckoutSpy).not.toHaveBeenCalled();
    expect(axios.post).not.toHaveBeenCalled();
    expect(toastSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        title: 'Order Already Paid',
      }),
    );
  });

  it('treats an order paid and then moved on as already paid', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: { id: orderId, status: 'in_production', paidAt: '2026-10-20T09:30:00' },
    });
    const openCheckoutSpy = vi.spyOn(razorpayLib, 'openRazorpayCheckout');

    const result = await retryOrderPayment(orderId, backendUrl, { onToast: vi.fn() });

    expect(result.outcome).toBe('already_paid');
    expect(openCheckoutSpy).not.toHaveBeenCalled();
  });

  it('aborts and alerts when live order is cancelled without opening Razorpay', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: { id: orderId, status: 'cancelled' },
    });
    const openCheckoutSpy = vi.spyOn(razorpayLib, 'openRazorpayCheckout');
    const toastSpy = vi.fn();

    const result = await retryOrderPayment(orderId, backendUrl, { onToast: toastSpy });

    expect(result.outcome).toBe('conflict');
    expect(result.orderPaid).toBe(false);
    expect(openCheckoutSpy).not.toHaveBeenCalled();
    expect(axios.post).not.toHaveBeenCalled();
  });

  it('requests payment-intent, opens Razorpay checkout, and polls for paid status', async () => {
    // 1. Live status check returns pending_payment
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: { id: orderId, status: 'pending_payment' },
    });
    // 2. Payment intent response
    const mockIntent = {
      intentId: 'rzp_order_999',
      amount: 150000,
      currency: 'INR',
      keyId: 'rzp_key_test',
      orderNumber: 'FW-999',
    };
    vi.mocked(axios.post).mockResolvedValueOnce({ data: mockIntent });

    // 3. Spy on openRazorpayCheckout and pollForOrderPaid
    const openCheckoutSpy = vi.spyOn(razorpayLib, 'openRazorpayCheckout').mockResolvedValueOnce();
    const pollSpy = vi.spyOn(razorpayLib, 'pollForOrderPaid').mockResolvedValueOnce(true);
    const toastSpy = vi.fn();

    const result = await retryOrderPayment(orderId, backendUrl, {
      customer: { name: 'Alice', email: 'alice@example.com', phone: '9999999999' },
      onToast: toastSpy,
    });

    expect(result.outcome).toBe('paid');
    expect(result.orderPaid).toBe(true);
    expect(axios.post).toHaveBeenCalledWith(
      `${backendUrl}/orders/${orderId}/payment-intent`,
      {},
      { headers: { Authorization: 'Bearer mock-token' } },
    );
    expect(openCheckoutSpy).toHaveBeenCalledWith(mockIntent, {
      name: 'Alice',
      email: 'alice@example.com',
      contact: '9999999999',
    });
    expect(pollSpy).toHaveBeenCalledWith(orderId, backendUrl, 30_000);
    expect(toastSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        title: 'Payment Successful',
      }),
    );
  });

  it('allows quote_approved order to request payment-intent and open Razorpay checkout', async () => {
    // 1. Live status check returns quote_approved
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: { id: orderId, status: 'quote_approved' },
    });
    // 2. Payment intent response
    const mockIntent = {
      intentId: 'rzp_order_quote_777',
      amount: 250000,
      currency: 'INR',
      keyId: 'rzp_key_test',
      orderNumber: 'FW-QUOTE777',
    };
    vi.mocked(axios.post).mockResolvedValueOnce({ data: mockIntent });

    const openCheckoutSpy = vi.spyOn(razorpayLib, 'openRazorpayCheckout').mockResolvedValueOnce();
    const pollSpy = vi.spyOn(razorpayLib, 'pollForOrderPaid').mockResolvedValueOnce(true);
    const toastSpy = vi.fn();

    const result = await retryOrderPayment(orderId, backendUrl, {
      customer: { name: 'Bob', email: 'bob@example.com', phone: '8888888888' },
      onToast: toastSpy,
    });

    expect(result.outcome).toBe('paid');
    expect(result.orderPaid).toBe(true);
    expect(axios.post).toHaveBeenCalledWith(
      `${backendUrl}/orders/${orderId}/payment-intent`,
      {},
      { headers: { Authorization: 'Bearer mock-token' } },
    );
    expect(openCheckoutSpy).toHaveBeenCalledWith(mockIntent, {
      name: 'Bob',
      email: 'bob@example.com',
      contact: '8888888888',
    });
    expect(pollSpy).toHaveBeenCalledWith(orderId, backendUrl, 30_000);
  });

  it('returns confirming when payment widget completes but webhook polling times out', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: { id: orderId, status: 'pending_payment' },
    });
    vi.mocked(axios.post).mockResolvedValueOnce({
      data: { intentId: 'rzp_order_888', amount: 100000, currency: 'INR', keyId: 'key' },
    });
    vi.spyOn(razorpayLib, 'openRazorpayCheckout').mockResolvedValueOnce();
    vi.spyOn(razorpayLib, 'pollForOrderPaid').mockResolvedValueOnce(false);
    const toastSpy = vi.fn();

    const result = await retryOrderPayment(orderId, backendUrl, { onToast: toastSpy });

    expect(result.outcome).toBe('confirming');
    expect(result.orderPaid).toBe(false);
    expect(toastSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        title: 'Payment confirming',
      }),
    );
  });

  it('handles customer dismissal/cancellation cleanly and keeps retry available', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: { id: orderId, status: 'pending_payment' },
    });
    vi.mocked(axios.post).mockResolvedValueOnce({
      data: { intentId: 'rzp_order_777', amount: 100000, currency: 'INR', keyId: 'key' },
    });
    vi.spyOn(razorpayLib, 'openRazorpayCheckout').mockRejectedValueOnce(new Error('Payment cancelled'));
    const toastSpy = vi.fn();

    const result = await retryOrderPayment(orderId, backendUrl, { onToast: toastSpy });

    expect(result.outcome).toBe('cancelled');
    expect(result.orderPaid).toBe(false);
    expect(toastSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        title: 'Payment not completed',
        description: expect.stringContaining('Payment was cancelled'),
      }),
    );
  });

  it('handles 409 conflict error when backend rejects intent creation', async () => {
    vi.mocked(axios.get).mockResolvedValueOnce({
      data: { id: orderId, status: 'pending_payment' },
    });
    const conflictErr = {
      response: {
        status: 409,
        data: { detail: 'Order is no longer pending payment.' },
      },
    };
    vi.mocked(axios.post).mockRejectedValueOnce(conflictErr);
    const toastSpy = vi.fn();

    const result = await retryOrderPayment(orderId, backendUrl, { onToast: toastSpy });

    expect(result.outcome).toBe('conflict');
    expect(result.orderPaid).toBe(false);
    expect(toastSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        title: 'Order Status Changed',
        description: 'Order is no longer pending payment.',
      }),
    );
  });
});
