import { test, expect, type Page, type Route } from '@playwright/test';

/**
 * #398, staff half of review before payment, end to end in a browser:
 * staff find a submitted order -> see why each part needs a manual review ->
 * build the quote, pricing by hand the part that couldn't be priced -> send;
 * the customer sees "Quote ready", accepts and pays; staff send it to
 * production. Every API call is mocked (no backend).
 */

const ORDER_ID = 'o-review-1';
const GROUP_ID = 'g-quote-1';
const PRICED_URL = 'http://localhost:8001/api/files/quote/' + 'aa'.repeat(32) + '.stl';
const UNPRICED_URL = 'http://localhost:8001/api/files/quote/' + 'bb'.repeat(32) + '.stl';

function order(status: string, extra: Record<string, unknown> = {}) {
  return {
    id: ORDER_ID, orderNumber: 'FW-REVIEW', status, reviewBeforePayment: true,
    reviewStage: status === 'placed' ? 'needs_quote' : null,
    // As the server sends it: never "paid" (that's the webhook or a recorded payment).
    allowedNextStatuses: status === 'paid' ? ['confirmed', 'in_production', 'cancelled', 'refunded'] : ['pending_payment', 'cancelled'],
    deliveryMethod: 'pickup', deliveryCost: 0, estimatedDays: 3, paymentMethod: 'pay_later',
    subtotal: 300, taxAmount: 54, totalAmount: 354, placedAt: '2026-10-22T05:00:00Z', updatedAt: '2026-10-22T05:00:00Z',
    reviewedByStaff: status !== 'placed', sentToProductionAt: null,
    customer: { id: 'c1', name: 'Asha Rao', email: 'asha@example.com' },
    items: [
      { id: 'i1', quantity: 1, unitPrice: 300, totalPrice: 300, fileName: 'bracket.stl', folderPath: PRICED_URL,
        materialName: 'PLA', color: 'Black', infillLabel: '20%',
        reviewReason: 'Customer asked: Can this be nylon?; DFM consult (score 61)',
        dfmFindings: [{ check: 'thin_wall', severity: 'fail', text: 'Thin walls on 12.0% of the part (thinnest 0.60 mm, limit 0.80 mm)' }],
        quoteLine: { id: 'ql-1', dfmVerdict: 'consult', dfmScore: 61, calculatedPrice: 300, materialId: 'mat-pla',
          materialCost: 120, machineTimeCost: 100, supportCost: 0, laborCost: 30,
          slicerJson: { printTimeSeconds: 3600, filamentGrams: 30, filamentMeters: 10, massGrams: 30, layers: 100,
                        supportVolumeMm3: 0, infillVolumeMm3: 1000, shellVolumeMm3: 3000 },
          configJson: { infillPercent: 20 } } },
      { id: 'i2', quantity: 2, unitPrice: 0, totalPrice: 0, fileName: 'croc.stl', folderPath: UNPRICED_URL,
        materialName: 'PLA', color: 'Red', infillLabel: '20%', quoteLine: null,
        reviewReason: "Couldn't be priced automatically: the mesh has gaps and is very detailed (309,223 triangles)" },
    ],
    quoteLineItems: [],
    ...extra,
  };
}

async function json(page: Page, url: string | RegExp, body: unknown, status = 200) {
  await page.route(url, (route) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) }));
}

// JWT-shaped (exp 2100-01-01): the app ends sessions whose token has expired.
// Built here rather than written out, so secret scanners don't flag a fake token.
const b64url = (o: object) => Buffer.from(JSON.stringify(o)).toString('base64url');
const E2E_TOKEN = `${b64url({ alg: 'HS256', typ: 'JWT' })}.${b64url({ sub: 'e2e', exp: 4102444800 })}.e2e-signature`;

async function signIn(page: Page, storeKey: string, user: Record<string, unknown>) {
  await page.addInitScript(([key, u, token]) => {
    localStorage.setItem(key as string, JSON.stringify({ state: { token, isAuthenticated: true, user: u }, version: 0 }));
  }, [storeKey, user, E2E_TOKEN] as const);
}

async function referenceData(page: Page) {
  const pla = { id: 'mat-pla', name: 'PLA', colors: ['Black', 'Red'], pricePerGram: 1, isActive: true, family: 'fdm', density: 1.24 };
  await json(page, /\/api\/(internal\/)?materials\/$/, { materials: [pla] });
  await json(page, '**/api/internal/machines/', { machines: [] });
  await json(page, '**/api/internal/processes/', { processes: [{ id: 'fdm', name: 'FDM', family: 'fdm', multiplier: 1, isActive: true }] });
  await json(page, '**/api/internal/machine-materials/', { machineMaterials: [] });
  await json(page, '**/api/infill/', { infillOptions: [{ id: 'inf-20', label: 'Standard', percent: 20 }] });
  await json(page, '**/api/precision/', { precisionLevels: [{ id: 'prec-2', label: 'Standard', layerHeightMm: 0.2 }] });
  await json(page, '**/api/auth/me', { id: 'u', role: 'internal' });
  // Model previews aren't under test.
  await page.route('**/api/files/quote/**', (route) => route.fulfill({ status: 404, body: '' }));
}

// The customer's side of a sent quote, with online payment on or off.
async function customerQuote(page: Page, onlinePayments: boolean) {
  await signIn(page, 'fracktal-auth-customer', { id: 'c1', name: 'Asha Rao', email: 'asha@example.com', role: 'customer' });
  await referenceData(page);
  await json(page, '**/api/customers/checkout-mode', { reviewBeforePayment: true, onlinePaymentsEnabled: onlinePayments });
  let orderStatus = 'placed';
  let quoteStatus = 'sent';
  const myOrder = () => ({ ...order(orderStatus), reviewStage: orderStatus === 'placed' ? 'quote_sent' : null });
  await page.route('**/api/customers/orders/all**', (route: Route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ orders: route.request().url().includes('status_filter=model_confirmed') ? [] : [myOrder()] }),
  }));
  await page.route(`**/api/customers/orders/${ORDER_ID}`, (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify(myOrder()) }));
  const group = () => ({
    id: GROUP_ID, status: quoteStatus, subtotal: 2800, taxAmount: 504, shippingPrice: 0, createdAt: '2026-10-22T06:00:00Z',
    items: [
      { id: 'q-1', status: quoteStatus, quantity: 2, calculatedPrice: 1250, taxAmount: 450, shippingPrice: 0,
        fileName: 'croc.stl', createdAt: '2026-10-22T06:00:00Z', pricedByHand: true,
        excludedParts: [{ fileName: 'ratata.stl', reason: 'The mesh has gaps we cannot print.' }],
        order: { id: ORDER_ID, orderNumber: 'FW-REVIEW', status: orderStatus } },
      { id: 'q-2', status: quoteStatus, quantity: 1, calculatedPrice: 300, taxAmount: 54, shippingPrice: 0,
        fileName: 'bracket.stl', createdAt: '2026-10-22T06:00:00Z',
        order: { id: ORDER_ID, orderNumber: 'FW-REVIEW', status: orderStatus } },
    ],
  });
  await page.route(`**/api/quotes/groups/${GROUP_ID}`, (route) => route.fulfill({
    status: 200, contentType: 'application/json', body: JSON.stringify(group()) }));
  await page.route(`**/api/quotes/groups/${GROUP_ID}/status`, async (route) => {
    expect(route.request().postDataJSON()).toEqual({ status: 'accepted' });
    quoteStatus = 'accepted';
    orderStatus = 'quote_approved';
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ items: [] }) });
  });
  let intentCalls = 0;
  await page.route(`**/api/orders/${ORDER_ID}/payment-intent`, async (route) => {
    intentCalls++;
    orderStatus = 'paid';  // the webhook confirms the payment
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      intentId: 'order_rzp_1', amount: 330400, currency: 'INR', orderId: ORDER_ID, orderNumber: 'FW-REVIEW', keyId: 'rzp_test_key' }) });
  });
  return { intentCalls: () => intentCalls };
}

test.describe('Review before payment: staff and customer hand-offs (#398)', () => {
  test('staff find the submitted order, see why it needs review, price the unpriced part and send the quote', async ({ page }) => {
    await signIn(page, 'fracktal-auth-staff', { id: 'staff-1', name: 'Ravi', email: 'ravi@fracktal.in', role: 'internal' });
    await referenceData(page);
    // The customer's own priced line on the submitted order: part of the
    // order's one row on Orders & quotes, not a second row (task 1537).
    await json(page, '**/api/quotes/?limit=200**', { quotes: [{
      id: 'ql-1', customer: { name: 'Asha Rao' }, project: null, calculatedPrice: 300, quantity: 1,
      createdAt: '2026-10-22T05:00:00Z', material: { name: 'PLA' }, status: 'accepted', sentAt: null, fileName: 'bracket.stl',
      order: { id: ORDER_ID, orderNumber: 'FW-REVIEW', status: 'placed', reviewStage: 'needs_quote' },
    }] });
    await page.route('**/api/customers/orders/all**', (route: Route) => route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({ orders: route.request().url().includes('status_filter=model_confirmed') ? [] : [order('placed')] }),
    }));
    await json(page, '**/api/customers/orders/needs-quote**', { orders: [order('placed')], count: 1 });
    await json(page, `**/api/customers/orders/${ORDER_ID}`, order('placed'));
    // The part too complex to slice fails automatic pricing again for staff.
    await json(page, '**/api/pricing/calculate', {
      detail: 'This part takes too long to slice automatically with these settings, so it needs a manual review.',
    }, 422);
    let savedQuote: any = null;
    await page.route('**/api/quotes/', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      const raw = route.request().postDataJSON();
      savedQuote = Array.isArray(raw) ? raw : raw.items;
      await route.fulfill({ status: 201, contentType: 'application/json',
        body: JSON.stringify({ items: savedQuote.map((q: any, i: number) => ({ id: `q-${i}`, quoteGroupId: GROUP_ID, ...q })) }) });
    });
    let sentGroup = '';
    await page.route('**/api/quotes/groups/*/send', async (route) => {
      sentGroup = route.request().url().split('/groups/')[1].split('/')[0];
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ emailSent: false }) });
    });

    // Today tells staff a submitted order is waiting on them.
    await page.goto('/dashboard');
    await expect(page.getByTestId('today-needs-quote-count')).toHaveText('1');
    await page.getByTestId('today-needs-quote').getByRole('link', { name: /view all 1/i }).click();
    await expect(page).toHaveURL(/\/dashboard\/orders\?stage=needs_quote$/);
    await expect(page.getByTestId('tab-needs_quote')).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByTestId('review-stage-needs_quote')).toBeVisible();
    await page.getByRole('link', { name: 'FW-REVIEW', exact: true }).click();

    // The order: why each part needs a manual review, and only valid next statuses.
    await expect(page).toHaveURL(new RegExp(`/dashboard/orders/${ORDER_ID}$`));
    await expect(page.getByText('Customer asked: Can this be nylon?; DFM consult (score 61)')).toBeVisible();
    await expect(page.getByTestId('dfm-findings-i1')).toContainText('thinnest 0.60 mm, limit 0.80 mm');
    // The part that couldn't be priced isn't in the total, and the summary says so.
    await expect(page.getByTestId('unpriced-parts-note')).toContainText('1 of 2 parts priced. croc.stl needs a price');
    await expect(page.getByText('Total so far')).toBeVisible();
    // The unpriced part's label, and the order's stage badge, both read "Needs a quote" (#378).
    await expect(page.locator('p', { hasText: 'Needs a quote' })).toBeVisible();
    await expect(page.getByTestId('review-stage-needs_quote')).toHaveText('Needs a quote');
    // Not before the customer has accepted and paid (#433).
    await expect(page.getByTestId('quote-loop-note')).toBeVisible();
    await expect(page.getByRole('button', { name: /send to production/i })).toHaveCount(0);
    await expect(page.getByRole('combobox')).toBeVisible();
    const statuses = await page.getByRole('combobox').locator('option').allTextContents();
    expect(statuses.join('|')).not.toMatch(/In production/);

    // Approve -> quote builder for this order.
    await page.getByRole('button', { name: /approve & create quote/i }).click();
    await page.getByRole('button', { name: /approve & build quote/i }).click();
    await expect(page).toHaveURL(new RegExp(`/dashboard/quote/new\\?orderId=${ORDER_ID}`));

    // The unpriced part says why and blocks sending until staff price it.
    const croc = page.locator('[data-testid="part-price-i2"]');
    await expect(croc).toContainText("Couldn't be priced automatically");
    await expect(croc).toContainText('Needs a price');
    const send = page.getByRole('button', { name: 'Send to Customer', exact: true });
    await expect(send).toBeDisabled();
    await page.getByLabel('Unit price for croc.stl').fill('1250');
    await page.getByLabel('Unit price for croc.stl').press('Enter');
    await expect(croc).toContainText('× 2 = ₹2,500.00');
    await expect(send).toBeEnabled();

    await send.click();
    // The builder still goes to /dashboard/quotes, which opens the Needs a quote tab now.
    await expect(page).toHaveURL(/\/dashboard\/orders\?stage=needs_quote$/);
    expect(sentGroup).toBe(GROUP_ID);
    // One quote line per part, both on this order; the hand price is the unit price.
    expect(savedQuote).toHaveLength(2);
    expect(savedQuote.every((q: any) => q.orderId === ORDER_ID)).toBe(true);
    const crocLine = savedQuote.find((q: any) => q.folderPath === UNPRICED_URL);
    expect(crocLine.calculatedPrice).toBe(1250);
    expect(crocLine.quantity).toBe(2);
    expect(crocLine.configJson.priceSource).toBe('manual'); // the server records who
    expect(savedQuote.find((q: any) => q.folderPath === PRICED_URL).configJson.priceSource).toBe('slice');
  });

  test('staff leave a part out of the quote, with the reason the customer will see', async ({ page }) => {
    await signIn(page, 'fracktal-auth-staff', { id: 'staff-1', name: 'Ravi', email: 'ravi@fracktal.in', role: 'internal' });
    await referenceData(page);
    await json(page, '**/api/quotes/?limit=200**', { quotes: [] });
    await json(page, `**/api/customers/orders/${ORDER_ID}`, order('placed'));
    await json(page, '**/api/pricing/calculate', { detail: 'This part takes too long to slice automatically.' }, 422);
    let savedQuote: any = null;
    await page.route('**/api/quotes/', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      const raw = route.request().postDataJSON();
      savedQuote = Array.isArray(raw) ? raw : raw.items;
      await route.fulfill({ status: 201, contentType: 'application/json',
        body: JSON.stringify({ items: savedQuote.map((q: any, i: number) => ({ id: `q-${i}`, quoteGroupId: GROUP_ID, ...q })) }) });
    });
    await json(page, '**/api/quotes/groups/*/send', { emailSent: false });

    await page.goto(`/dashboard/orders/${ORDER_ID}`);
    await page.getByRole('button', { name: /approve & create quote/i }).click();
    await page.getByRole('button', { name: /approve & build quote/i }).click();
    await expect(page).toHaveURL(new RegExp(`/dashboard/quote/new\\?orderId=${ORDER_ID}`));

    await page.getByRole('button', { name: 'Remove croc.stl' }).click();
    const leaveOut = page.getByRole('button', { name: 'Leave it out' });
    await expect(leaveOut).toBeDisabled(); // a reason is required
    await page.getByTestId('leave-out-reason').fill('The mesh has gaps we cannot print. Please send a repaired file.');
    await leaveOut.click();
    await expect(page.getByTestId('excluded-parts')).toContainText('croc.stl: The mesh has gaps');

    await page.getByRole('button', { name: 'Send to Customer', exact: true }).click();
    await expect(page).toHaveURL(/\/dashboard\/orders\?stage=needs_quote$/);
    expect(savedQuote).toHaveLength(1);
    expect(savedQuote[0].configJson.excludedParts).toEqual([
      { fileName: 'croc.stl', folderPath: UNPRICED_URL, reason: 'The mesh has gaps we cannot print. Please send a repaired file.' },
    ]);
  });

  test('the customer sees "Quote ready", accepts it and pays', async ({ page }) => {
    await page.addInitScript(() => {
      (window as any).Razorpay = class {
        options: any;
        constructor(options: any) { this.options = options; }
        open() {
          setTimeout(() => this.options.handler?.({ razorpay_payment_id: 'pay_1', razorpay_order_id: this.options.order_id, razorpay_signature: 's' }), 50);
        }
      };
    });

    const mocks = await customerQuote(page, true);

    // Without email (#395) the app says the quote is ready.
    await page.goto('/orders');
    await expect(page.getByText('Quote ready')).toBeVisible();
    await expect(page.getByTestId(`view-quote-${ORDER_ID}`)).toBeVisible();

    await page.goto(`/quote/${GROUP_ID}`);
    // A part the quote leaves out is named with its reason; a hand price is labelled.
    await expect(page.getByTestId('quote-excluded-parts')).toContainText('ratata.stl: The mesh has gaps we cannot print.');
    await expect(page.getByText('Priced by our engineers')).toBeVisible();
    // Every part can be previewed, not just the first (#433).
    await expect(page.getByTestId('quote-part-tab-0')).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByText('Qty: 2')).toBeVisible();
    await page.getByTestId('quote-part-tab-1').click();
    await expect(page.getByTestId('quote-part-tab-1')).toHaveAttribute('aria-selected', 'true');
    await expect(page.getByText('Qty: 1')).toBeVisible();
    await page.getByRole('button', { name: /accept quote/i }).click();
    const pay = page.getByRole('button', { name: /pay ₹/i });
    await expect(pay).toBeVisible();
    await pay.click();
    await expect(page.getByText(/is paid/)).toBeVisible();
    expect(mocks.intentCalls()).toBe(1);
    await expect(page.getByRole('button', { name: /pay ₹/i })).toHaveCount(0);
  });

  test('while online payment is off, accepting the quote shows how payment happens and opens no checkout', async ({ page }) => {
    const mocks = await customerQuote(page, false);

    await page.goto('/orders');
    await expect(page.getByText('Quote ready')).toBeVisible();

    await page.goto(`/quote/${GROUP_ID}`);
    await page.getByRole('button', { name: /accept quote/i }).click();
    await expect(page.getByTestId('quote-offline-payment')).toBeVisible();
    await expect(page.getByTestId('quote-offline-payment')).toContainText('payment details');
    await expect(page.getByRole('button', { name: /pay ₹/i })).toHaveCount(0);
    expect(mocks.intentCalls()).toBe(0);
  });

  test('approved but unpaid: staff see why, record the bank transfer, then production opens', async ({ page }) => {
    await signIn(page, 'fracktal-auth-staff', { id: 'staff-1', name: 'Ravi', email: 'ravi@fracktal.in', role: 'internal' });
    await referenceData(page);
    let paid = false;
    let recorded: any = null;
    const current = () => paid
      ? { ...order('paid'), productionBlockedReason: null,
          paymentRecord: { method: 'bank_transfer', reference: 'UTR123456', amount: 354, by: 'Ravi', at: null } }
      : { ...order('quote_approved'), productionBlockedReason: 'Order FW-REVIEW was submitted for review: it goes to production once the customer has accepted the quote and the payment is confirmed.' };
    await page.route(`**/api/customers/orders/${ORDER_ID}`, (route) => route.fulfill({
      status: 200, contentType: 'application/json', body: JSON.stringify(current()) }));
    await page.route(`**/api/customers/orders/${ORDER_ID}/payments/manual`, async (route) => {
      recorded = route.request().postDataJSON();
      paid = true;
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ status: 'paid' }) });
    });

    await page.goto(`/dashboard/orders/${ORDER_ID}`);
    // No Send to Production to be refused later; the reason instead.
    await expect(page.getByTestId('awaiting-payment-note')).toContainText('Waiting for payment of ₹354');
    await expect(page.getByRole('button', { name: /send to production/i })).toHaveCount(0);
    // "Paid" isn't something to pick from the status menu.
    const statuses = await page.getByRole('combobox').locator('option').allTextContents();
    expect(statuses).not.toContain('Paid');

    await page.getByRole('button', { name: 'Record payment' }).click();
    const save = page.getByRole('button', { name: 'Record payment' }).last();
    await expect(save).toBeDisabled(); // a reference is required
    await page.getByTestId('payment-reference').fill('UTR123456');
    await save.click();

    expect(recorded).toEqual({ method: 'bank_transfer', reference: 'UTR123456', amount: 354 });
    await expect(page.getByTestId('payment-record')).toContainText('ref UTR123456');
    await expect(page.getByTestId('payment-record')).toContainText('recorded by Ravi');
    await expect(page.getByRole('button', { name: /send to production/i })).toBeEnabled();
  });

  test('once paid, staff send it to production', async ({ page }) => {
    await signIn(page, 'fracktal-auth-staff', { id: 'staff-1', name: 'Ravi', email: 'ravi@fracktal.in', role: 'internal' });
    await referenceData(page);
    await json(page, `**/api/customers/orders/${ORDER_ID}`, order('paid'));
    let sent = false;
    await page.route(`**/api/customers/orders/${ORDER_ID}/send-to-production`, async (route) => {
      sent = true;
      await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ message: 'Sent', emailSent: false }) });
    });

    await page.goto(`/dashboard/orders/${ORDER_ID}`);
    await expect(page.getByRole('combobox')).toBeVisible();
    const statuses = await page.getByRole('combobox').locator('option').allTextContents();
    expect(statuses.join('|')).toMatch(/In production/);
    const toProduction = page.getByRole('button', { name: /send to production/i });
    await expect(toProduction).toBeEnabled();
    await toProduction.click();
    await expect.poll(() => sent, { timeout: 10_000 }).toBe(true);
  });

  // Found live 2026-10-23: the staff quote page printed the signed file link
  // as "Folder path", and its one long unbroken string ran past the card.
  test('staff quote page: the model file is a link, and long values stay inside their card', async ({ page }) => {
    await signIn(page, 'fracktal-auth-staff', { id: 'staff-1', name: 'Ravi', email: 'ravi@fracktal.in', role: 'internal' });
    await referenceData(page);
    const signed = `${PRICED_URL}?exp=1792825159&sig=${'d'.repeat(32)}`;
    await json(page, '**/api/quotes/q-long', {
      id: 'q-long', status: 'sent', statusUpdatedAt: '2026-10-23T06:00:00Z', createdAt: '2026-10-23T06:00:00Z',
      customer: { name: 'Asha Rao', company: 'XYZ.Co', email: `asha.${'x'.repeat(90)}@example.com` }, // no break points, like a file hash
      order: { id: ORDER_ID, orderNumber: 'FW-REVIEW' }, fileName: 'USB-holder-Base.stl', folderPath: signed,
      calculatedPrice: 184.46, taxAmount: 33.2, shippingPrice: 0, quantity: 1, layers: 29, supportType: 'none',
      material: { name: 'PLA' }, process: { name: 'FDM' }, machine: null,
      internalNotes: `Check ${'y'.repeat(160)}`,
    });
    await page.setViewportSize({ width: 1024, height: 900 });

    await page.goto('/dashboard/quote/q-long');
    const link = page.getByTestId('model-file-link');
    await expect(link).toHaveText('USB-holder-Base.stl');
    await expect(link).toHaveAttribute('href', signed);
    await expect(page.getByText('?exp=', { exact: false })).toHaveCount(0);
    await expect(page.getByRole('link', { name: 'FW-REVIEW (all parts)' })).toHaveAttribute('href', `/dashboard/orders/${ORDER_ID}`);

    // Nothing wider than the card it sits in, and no sideways page scroll.
    const spills = await page.evaluate(() =>
      [...document.querySelectorAll('.card-industrial')].filter((c) => c.scrollWidth > c.clientWidth + 1).length);
    expect(spills).toBe(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    // For a person to look at: after the startup splash (1.7 s) has gone.
    await expect(page.getByText('Loading...', { exact: true })).toHaveCount(0, { timeout: 5_000 });
    await page.screenshot({ path: 'test-results/staff-quote-long-values.png', fullPage: true });
  });
});

// Task 1537: one Orders & quotes list. A submitted order and a walk-in staff
// quote (no order) are both one row; the old All Quotes URL opens the Needs a
// quote tab.
test.describe('Orders & quotes: one list for every request', () => {
  test('lists a submitted order and a walk-in quote, one row each', async ({ page }) => {
    await signIn(page, 'fracktal-auth-staff', { id: 'staff-1', name: 'Ravi', email: 'ravi@fracktal.in', role: 'internal' });
    await referenceData(page);
    const submitted = { ...order('placed'), productionBlockedReason: 'submitted for review' };
    const others = [
      { ...order('quote_approved'), id: 'o-acc', orderNumber: 'FW-ACCEPTED', reviewStage: null, items: [{ id: 'p1', quantity: 1, unitPrice: 354, totalPrice: 354, fileName: 'part.stl', materialName: 'PLA' }],
        productionBlockedReason: 'waiting for the customer to pay', customer: { id: 'c2', name: 'Meera Iyer', company: 'Iyer Labs', email: 'm@x.in' } },
      { ...order('paid'), id: 'o-paid', orderNumber: 'FW-PAID', reviewBeforePayment: false, productionBlockedReason: null, items: [{ id: 'p1', quantity: 1, unitPrice: 354, totalPrice: 354, fileName: 'part.stl', materialName: 'PLA' }],
        customer: { id: 'c3', name: 'Kiran Das', company: 'Das Robotics', email: 'k@x.in' } },
      { ...order('in_production'), id: 'o-prod', orderNumber: 'FW-PROD', reviewBeforePayment: false, productionBlockedReason: null, items: [{ id: 'p1', quantity: 1, unitPrice: 354, totalPrice: 354, fileName: 'part.stl', materialName: 'PLA' }],
        sentToProductionAt: '2026-10-23T05:00:00Z', customer: { id: 'c4', name: 'Arun Rao', email: 'a@x.in' } },
    ];
    const walkIn = (id: string, fileName: string, calculatedPrice: number) => ({
      id, quoteGroupId: 'g-walk-in', customer: { name: 'Walk-in Wanda', company: 'Wanda Works', email: 'w@x.in' },
      order: null, project: null, calculatedPrice, quantity: 1, createdAt: '2026-10-22T07:00:00Z',
      material: { name: 'PETG' }, status: 'sent', sentAt: '2026-10-22T07:00:00Z', fileName,
    });
    await json(page, '**/api/quotes/?limit=200**', { quotes: [
      { id: 'ql-1', customer: { name: 'Asha Rao' }, project: null, calculatedPrice: 300, quantity: 1,
        createdAt: '2026-10-22T05:00:00Z', material: { name: 'PLA' }, status: 'accepted', sentAt: null, fileName: 'bracket.stl',
        order: { id: ORDER_ID, orderNumber: 'FW-REVIEW', status: 'placed', reviewStage: 'needs_quote' } },
      walkIn('aaaa1111-0000-4000-8000-000000000001', 'gear.stl', 420),
      walkIn('aaaa1111-0000-4000-8000-000000000002', 'cover.stl', 180),
    ] });
    await page.route('**/api/customers/orders/all**', (route: Route) => route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({ orders: route.request().url().includes('status_filter=model_confirmed') ? [] : [submitted, ...others] }),
    }));
    await json(page, '**/api/customers/orders/needs-quote**', { orders: [submitted], count: 1 });

    // The usual staff laptop: every column, the action buttons too, fits
    // without a sideways scroll (a Windows scrollbar takes about 15 px).
    await page.setViewportSize({ width: 1280, height: 800 });

    // The old All Quotes URL lands on the Needs a quote tab.
    await page.goto('/dashboard/quotes');
    await expect(page).toHaveURL(/\/dashboard\/orders\?stage=needs_quote$/);
    await expect(page.getByTestId('tab-count-needs_quote')).toHaveText('1');
    await expect(page.getByRole('link', { name: 'FW-REVIEW', exact: true })).toBeVisible();
    await expect(page.getByText('Loading...', { exact: true })).toHaveCount(0, { timeout: 5_000 });
    await page.screenshot({ path: 'test-results/orders-and-quotes-needs-a-quote.png', fullPage: true });

    // Open: the submitted order and the walk-in quote, each once.
    await page.getByTestId('tab-open').click();
    await expect(page).toHaveURL(/\/dashboard\/orders$/);
    await expect(page.getByTestId('tab-count-open')).toHaveText('5');
    await expect(page.getByRole('link', { name: 'FW-REVIEW', exact: true })).toHaveCount(1);
    const walk = page.getByRole('row').filter({ hasText: 'Walk-in Wanda' });
    await expect(walk).toHaveCount(1);
    await expect(walk).toContainText('QI-AAAA1111');
    await expect(walk).toContainText('Quote sent');
    await expect(walk).toContainText('₹600.00');
    const fit = await page.locator('table').evaluate((t) => {
      const wrap = t.parentElement!;
      const scroll = wrap.scrollWidth;
      const client = wrap.clientWidth;
      // Still fits 15 px narrower, the width a Windows scrollbar takes.
      wrap.style.width = `${client - 15}px`;
      const narrowScroll = wrap.scrollWidth;
      const narrowClient = wrap.clientWidth;
      wrap.style.width = '';
      return { scroll, client, narrowScroll, narrowClient };
    });
    expect(fit.scroll, `table ${fit.scroll}px in a ${fit.client}px wrapper`).toBeLessThanOrEqual(fit.client);
    expect(fit.narrowScroll, `15 px narrower: table ${fit.narrowScroll}px in ${fit.narrowClient}px`).toBeLessThanOrEqual(fit.narrowClient);
    await expect(page.getByRole('link', { name: 'Send to production for FW-PAID' })).toBeInViewport({ ratio: 1 });
    await page.screenshot({ path: 'test-results/orders-and-quotes-open.png', fullPage: true });

    // An empty tab says so in one sentence.
    await page.getByTestId('tab-shipped').click();
    await expect(page.getByText('No requests in the Shipped tab right now.')).toBeVisible();
    await page.screenshot({ path: 'test-results/orders-and-quotes-empty-shipped.png', fullPage: true });

    // A row opens its page: the walk-in quote's.
    await page.getByTestId('tab-quote_sent').click();
    await page.getByRole('row').filter({ hasText: 'Walk-in Wanda' }).getByText('Wanda Works').click();
    await expect(page).toHaveURL(/\/dashboard\/quote\/aaaa1111-0000-4000-8000-000000000001$/);
  });

  test('fits a 1280 px screen with real-world wide rows', async ({ page }) => {
    await signIn(page, 'fracktal-auth-staff', { id: 'staff-1', name: 'Ravi', email: 'ravi@fracktal.in', role: 'internal' });
    await referenceData(page);
    const part = (totalPrice: number) => [{ id: 'p1', quantity: 1, unitPrice: totalPrice, totalPrice, fileName: 'part.stl', materialName: 'PLA' }];
    const wideCustomer = { id: 'c9', name: 'Venkataraghavan Subramaniam', company: 'Venkataraghavan Precision Engineering Pvt Ltd', email: 'v@x.in' };
    const orders = [
      // A 14-character order number, a declined quote, a six-figure total, a long company.
      { ...order('placed'), id: 'o-rej', orderNumber: 'FW-1A287C278F7', reviewStage: 'quote_rejected',
        productionBlockedReason: 'submitted for review', totalAmount: 123456.78, items: part(123456.78), customer: wideCustomer },
      { ...order('quote_approved'), id: 'o-acc', orderNumber: 'FW-9C61D04E2B3', reviewStage: null, totalAmount: 123456.78,
        items: part(123456.78), productionBlockedReason: 'waiting for the customer to pay',
        customer: { id: 'c2', name: 'Meera Iyer', company: 'Iyer Labs', email: 'm@x.in' } },
      { ...order('paid'), id: 'o-paid', orderNumber: 'FW-4E0B9A7731C', reviewBeforePayment: false, productionBlockedReason: null,
        totalAmount: 1234567.89, items: part(1234567.89), customer: wideCustomer },
      { ...order('placed'), id: 'o-bank', orderNumber: 'FW-77D2E0A1B9F', reviewBeforePayment: false, reviewStage: null,
        productionBlockedReason: 'no payment is recorded yet', totalAmount: 98765.43, items: part(98765.43), customer: wideCustomer },
    ];
    // And a walk-in quote, whose part name sub-line is the widest first column.
    await json(page, '**/api/quotes/?limit=200**', { quotes: [
      { id: 'bbbb2222-0000-4000-8000-000000000001', quoteGroupId: 'g-wide', customer: { name: 'Walk-in Wanda', company: 'Wanda Works' },
        order: null, project: null, calculatedPrice: 123456.78, quantity: 1, createdAt: '2026-10-22T07:00:00Z',
        material: { name: 'PETG' }, status: 'sent', sentAt: '2026-10-22T07:00:00Z', fileName: 'gearbox-housing-left-v3-final.stl' },
      { id: 'bbbb2222-0000-4000-8000-000000000002', quoteGroupId: 'g-wide', customer: { name: 'Walk-in Wanda', company: 'Wanda Works' },
        order: null, project: null, calculatedPrice: 100, quantity: 1, createdAt: '2026-10-22T07:00:00Z',
        material: { name: 'PETG' }, status: 'sent', sentAt: '2026-10-22T07:00:00Z', fileName: 'cover.stl' },
    ] });
    await page.route('**/api/customers/orders/all**', (route: Route) => route.fulfill({
      status: 200, contentType: 'application/json',
      body: JSON.stringify({ orders: route.request().url().includes('status_filter=model_confirmed') ? [] : orders }),
    }));
    await json(page, '**/api/customers/orders/needs-quote**', { orders: [orders[0]], count: 1 });
    await page.setViewportSize({ width: 1280, height: 800 });

    const fits = async () => {
      const fit = await page.locator('table').evaluate((t) => {
        const wrap = t.parentElement!;
        const scroll = wrap.scrollWidth;
        const client = wrap.clientWidth;
        // Still fits 15 px narrower, the width a Windows scrollbar takes.
        wrap.style.width = `${client - 15}px`;
        const narrowScroll = wrap.scrollWidth;
        const narrowClient = wrap.clientWidth;
        wrap.style.width = '';
        return { scroll, client, narrowScroll, narrowClient };
      });
      expect(fit.scroll, `table ${fit.scroll}px in a ${fit.client}px wrapper`).toBeLessThanOrEqual(fit.client);
      expect(fit.narrowScroll, `15 px narrower: table ${fit.narrowScroll}px in ${fit.narrowClient}px`).toBeLessThanOrEqual(fit.narrowClient);
    };

    await page.goto('/dashboard/orders');
    await expect(page.getByTestId('tab-count-open')).toHaveText('5');
    await expect(page.getByText('Loading...', { exact: true })).toHaveCount(0, { timeout: 5_000 });
    await expect(page.getByText('₹12,34,567.89')).toBeVisible();
    await fits();
    await expect(page.getByRole('link', { name: 'Create revised quote for FW-1A287C278F7' })).toBeInViewport({ ratio: 1 });
    await page.screenshot({ path: 'test-results/orders-and-quotes-wide-rows.png', fullPage: true });
    await page.getByTestId('tab-needs_quote').click();
    await expect(page.getByText('FW-1A287C278F7')).toBeVisible();
    await fits();
  });

  test('Save Draft on a new walk-in quote, and it is under Needs a quote as "Quote not sent"', async ({ page }) => {
    await signIn(page, 'fracktal-auth-staff', { id: 'staff-1', name: 'Ravi', email: 'ravi@fracktal.in', role: 'internal' });
    await referenceData(page);
    const DRAFT_ID = 'cccc3333-0000-4000-8000-000000000001';
    const DRAFT_GROUP = 'dddd4444-0000-4000-8000-000000000001';
    const STL = Buffer.from('solid ascii\nfacet normal 0 0 0\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid');
    await page.route('**/api/files/upload', (route) => route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({
      message: 'ok',
      files: [{ original_name: 'gear.stl', stored_name: 'gear.stl', url: PRICED_URL, size: STL.length, geometryHash: 'aa'.repeat(32), analysis: null }],
    }) }));
    await json(page, '**/api/pricing/calculate', { detail: 'This part takes too long to slice automatically.' }, 422);
    let saved: any[] | null = null;
    await page.route('**/api/quotes/', async (route) => {
      if (route.request().method() !== 'POST') return route.fallback();
      const raw = route.request().postDataJSON();
      saved = Array.isArray(raw) ? raw : raw.items;
      await route.fulfill({ status: 201, contentType: 'application/json',
        body: JSON.stringify({ items: saved!.map((q: any) => ({ ...q, id: DRAFT_ID, quoteGroupId: DRAFT_GROUP })) }) });
    });
    // As the server answers: the default list leaves a staff draft with no
    // order or project out; includeSelfServeDrafts=true returns it, next to a
    // customer's own price line (no quote group).
    await page.route('**/api/quotes/?limit=200**', (route) => {
      const drafts = route.request().url().includes('includeSelfServeDrafts=true');
      const now = new Date().toISOString();
      const quotes = drafts && saved ? [
        { id: DRAFT_ID, quoteGroupId: DRAFT_GROUP, status: 'draft', sentAt: null, order: null, project: null,
          customer: { name: 'Walk-in Wanda', company: 'Wanda Works', email: 'w@x.in' }, calculatedPrice: 0, quantity: 1,
          createdAt: now, material: { name: 'PLA' }, fileName: 'gear.stl' },
        { id: 'eeee5555-0000-4000-8000-000000000001', quoteGroupId: null, status: 'draft', sentAt: null, order: null, project: null,
          customer: null, calculatedPrice: 120, quantity: 1, createdAt: now, material: { name: 'PLA' }, fileName: 'self-serve.stl' },
      ] : [];
      return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ quotes }) });
    });
    await page.route('**/api/customers/orders/all**', (route) => route.fulfill({
      status: 200, contentType: 'application/json', body: JSON.stringify({ orders: [], total: 0 }) }));
    await json(page, '**/api/customers/orders/needs-quote**', { orders: [], count: 0 });

    await page.goto('/dashboard/quote/new');
    await page.locator('input[type="file"]').first().setInputFiles({ name: 'gear.stl', mimeType: 'model/stl', buffer: STL });
    await expect(page.getByText('Parts (1)')).toBeVisible();
    await page.getByRole('button', { name: 'Save Draft' }).click();

    // The builder lands on the Needs a quote tab, and the draft is there.
    await expect(page).toHaveURL(/\/dashboard\/orders\?stage=needs_quote$/);
    expect(saved).toHaveLength(1);
    // A walk-in draft: saved as a draft, with no order.
    expect(saved![0].status).toBe('draft');
    expect(saved![0].orderId ?? null).toBeNull();
    const row = page.getByRole('row').filter({ hasText: 'QI-CCCC3333' });
    await expect(row).toHaveCount(1);
    await expect(row).toContainText('Quote not sent');
    await expect(row.getByRole('link', { name: 'Send quote for QI-CCCC3333' })).toHaveAttribute('href', `/dashboard/quote/${DRAFT_ID}`);
    await expect(page.getByTestId('tab-count-needs_quote')).toHaveText('1');
    // Not the customer's own price line.
    await expect(page.getByText('QI-EEEE5555')).toHaveCount(0);
  });
});
