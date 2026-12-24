import { test, expect } from '@playwright/test';

test.describe('Issue #192: Self-service payment retry flow', () => {
  test.beforeEach(async ({ page }) => {
    // Mock global reference endpoints to prevent proxy ECONNREFUSED noise
    await page.route('**/api/materials/**', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
    });
    await page.route('**/api/infill/**', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
    });
    await page.route('**/api/precision/**', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify([]) });
    });
    // These tests cover the online retry flow, so online payment must be on.
    // With it off (the default), Pay and Retry are hidden on purpose.
    await page.route('**/api/customers/checkout-mode', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ reviewBeforePayment: false, onlinePaymentsEnabled: true }),
      });
    });
  });

  const createMockOrder = (orderId: string, status: string = 'pending_payment') => ({
    id: orderId,
    orderNumber: `FW-RET-${orderId.slice(-4).toUpperCase()}`,
    status,
    subtotal: 1000,
    deliveryCost: 50,
    taxAmount: 180,
    totalAmount: 1230,
    totalAmountPaise: 123000,
    deliveryMethod: 'courier',
    createdAt: new Date().toISOString(),
    placedAt: new Date().toISOString(),
    customer: {
      name: 'Test Customer',
      email: 'customer@example.com',
      phone: '9876543210',
      address: '100 Industrial Road',
      city: 'Bengaluru',
      state: 'Karnataka',
      pincode: '560001',
    },
    items: [
      {
        id: 'item-1',
        fileName: 'bracket_part.stl',
        quantity: 1,
        unitPrice: 1000,
        totalPrice: 1000,
      },
    ],
  });

  test('Primary retry flow: abandon widget, reload page, retry, complete payment, confirm paid state', async ({ page }) => {
    const orderId = 'order-retry-flow-1';
    let currentStatus = 'pending_payment';
    let transitionToPaidOnIntent = false;

    // Inject mock Razorpay implementation
    await page.addInitScript(() => {
      (window as any).__razorpayCalls = [];
      (window as any).Razorpay = class MockRazorpay {
        options: any;
        constructor(options: any) {
          this.options = options;
          (window as any).__lastRazorpayInstance = this;
          (window as any).__razorpayCalls.push(options);
        }
        open() {
          (window as any).__razorpayOpened = true;
          if ((window as any).__simulateDismiss) {
            // Simulate user closing / abandoning checkout widget
            setTimeout(() => {
              this.options.modal?.ondismiss?.();
            }, 50);
          } else if ((window as any).__simulateSuccess) {
            // Simulate user completing payment successfully
            setTimeout(() => {
              this.options.handler?.({
                razorpay_payment_id: 'pay_mock_123',
                razorpay_order_id: this.options.order_id,
                razorpay_signature: 'sig_mock_123',
              });
            }, 50);
          }
        }
      };
    });

    // Mock order fetch reflecting live currentStatus
    await page.route(`**/api/customers/orders/${orderId}`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(createMockOrder(orderId, currentStatus)),
      });
    });

    // Mock payment intent creation
    await page.route(`**/api/orders/${orderId}/payment-intent`, async (route) => {
      if (transitionToPaidOnIntent) {
        // Once intent is issued and payment flow begins, backend will process capture and flip status to paid
        currentStatus = 'paid';
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          intentId: 'order_rzp_mock_123',
          amount: 123000,
          currency: 'INR',
          orderId,
          orderNumber: 'FW-RET-1',
          keyId: 'rzp_test_mock_key',
        }),
      });
    });

    // Step 1: Start with an order in pending_payment
    await page.goto(`/order/${orderId}`);
    await expect(page.getByText('Awaiting payment', { exact: true }).first()).toBeVisible();
    const retryBtn = page.getByRole('button', { name: 'Retry Payment' });
    await expect(retryBtn).toBeVisible();

    // Step 2: Open retry flow and abandon/close the payment widget
    await page.evaluate(() => {
      (window as any).__simulateDismiss = true;
      (window as any).__simulateSuccess = false;
    });

    await retryBtn.click();

    // Confirm abandonment toast appears
    await expect(page.getByText('Payment not completed', { exact: true })).toBeVisible();
    await expect(page.getByText('Payment was cancelled', { exact: false }).first()).toBeVisible();

    // Step 3: Reload OrderPage
    await page.reload();
    await expect(page.getByText('Awaiting payment', { exact: true }).first()).toBeVisible();
    const retryBtnAfterReload = page.getByRole('button', { name: 'Retry Payment' });
    await expect(retryBtnAfterReload).toBeVisible();

    // Step 4: Configure mock to succeed, click Retry Payment
    await page.evaluate(() => {
      (window as any).__simulateDismiss = false;
      (window as any).__simulateSuccess = true;
    });
    transitionToPaidOnIntent = true;

    await retryBtnAfterReload.click();

    // Step 5: Confirm the order becomes paid and UI reflects the final paid state
    await expect(page.getByText('Payment Successful', { exact: true })).toBeVisible({ timeout: 10000 });
    // Awaiting payment alert should disappear
    await expect(page.getByText('Awaiting payment', { exact: true })).not.toBeVisible();
    // Retry Payment button should be gone
    await expect(page.getByRole('button', { name: 'Retry Payment' })).not.toBeVisible();
  });

  test('Stale-tab race: Clicking Retry on a stale page when order is already paid does not open Razorpay', async ({ page }) => {
    const orderId = 'order-stale-race-2';
    let currentStatus = 'pending_payment';
    let intentRequested = false;

    await page.addInitScript(() => {
      (window as any).__razorpayOpened = false;
      (window as any).Razorpay = class MockRazorpay {
        constructor() {}
        open() {
          (window as any).__razorpayOpened = true;
        }
      };
    });

    // Mock initial order fetch returning pending_payment
    await page.route(`**/api/customers/orders/${orderId}`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(createMockOrder(orderId, currentStatus)),
      });
    });

    await page.route(`**/api/orders/${orderId}/payment-intent`, async (route) => {
      intentRequested = true;
      await route.fulfill({
        status: 409,
        contentType: 'application/json',
        body: JSON.stringify({ detail: 'Order is no longer pending payment.' }),
      });
    });

    // Load page while order is pending_payment
    await page.goto(`/order/${orderId}`);
    await expect(page.getByText('Awaiting payment', { exact: true }).first()).toBeVisible();
    const retryBtn = page.getByRole('button', { name: 'Retry Payment' });
    await expect(retryBtn).toBeVisible();

    // Now out-of-band webhook flips order to 'paid'
    currentStatus = 'paid';

    // Click Retry on the stale page
    await retryBtn.click();

    // Confirm user is notified order is already paid / status changed
    await expect(page.getByText('Order Already Paid', { exact: true })).toBeVisible();

    // Confirm Razorpay widget was never opened
    const wasOpened = await page.evaluate(() => (window as any).__razorpayOpened);
    expect(wasOpened).toBe(false);

    // Confirm no new payment intent was requested from the server
    expect(intentRequested).toBe(false);

    // Confirm UI refreshes to paid state and removes Retry button
    await expect(page.getByText('Awaiting payment', { exact: true })).not.toBeVisible();
    await expect(page.getByRole('button', { name: 'Retry Payment' })).not.toBeVisible();
  });

  test('OrdersListPage retry flow: clicking Retry on order card does not navigate away, completes payment, and updates card', async ({ page }) => {
    const orderId = 'order-list-retry-3';
    let currentStatus = 'pending_payment';
    let transitionToPaidOnIntent = false;

    await page.addInitScript(() => {
      (window as any).__razorpayOpened = false;
      (window as any).Razorpay = class MockRazorpay {
        options: any;
        constructor(options: any) {
          this.options = options;
        }
        open() {
          (window as any).__razorpayOpened = true;
          setTimeout(() => {
            this.options.handler?.({
              razorpay_payment_id: 'pay_mock_list_3',
              razorpay_order_id: this.options.order_id,
              razorpay_signature: 'sig_mock_list_3',
            });
          }, 50);
        }
      };
    });

    // Mock customer orders list endpoint
    await page.route('**/api/customers/orders/all**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          orders: [createMockOrder(orderId, currentStatus)],
        }),
      });
    });

    // Mock single order status endpoint (for live pre-check and polling)
    await page.route(`**/api/customers/orders/${orderId}`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(createMockOrder(orderId, currentStatus)),
      });
    });

    // Mock payment intent creation
    await page.route(`**/api/orders/${orderId}/payment-intent`, async (route) => {
      if (transitionToPaidOnIntent) {
        currentStatus = 'paid';
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          intentId: 'order_rzp_mock_list_3',
          amount: 123000,
          currency: 'INR',
          orderId,
          orderNumber: 'FW-RET-LIST3',
          keyId: 'rzp_test_mock_key',
        }),
      });
    });

    // Navigate to orders list
    await page.goto('/orders');
    await expect(page.getByRole('heading', { name: 'My Orders' })).toBeVisible();

    // Confirm Retry Payment button exists on the pending order card

    const retryBtn = page.getByRole('button', { name: 'Retry Payment' });
    await expect(retryBtn).toBeVisible();

    transitionToPaidOnIntent = true;
    await retryBtn.click();

    // Confirm payment success toast
    await expect(page.getByText('Payment Successful', { exact: true })).toBeVisible({ timeout: 10000 });

    // CRITICAL: URL must remain /orders (event.stopPropagation worked, didn't navigate to /order/:id)
    expect(page.url()).toContain('/orders');
    expect(page.url()).not.toContain(`/order/${orderId}`);

    // Retry Payment button should be gone once updated to paid
    await expect(page.getByRole('button', { name: 'Retry Payment' })).not.toBeVisible();
  });
});

