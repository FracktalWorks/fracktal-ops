import { test, expect, type Page } from '@playwright/test';

test.describe('E2E Customer Journey Integration Suite', () => {
  test.beforeEach(async ({ page }) => {
    // Mock the reference configuration endpoints
    // Customers read /api/materials/, staff /api/internal/materials/.
    await page.route(/\/api\/(internal\/)?materials\/$/, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          materials: [
            {
              id: 'mat-pla-1',
              name: 'PLA Standard',
              colors: ['Black', 'White', 'Red'],
              pricePerGram: 1,
              isActive: true,
              family: 'fdm',
              density: 1.24
            }
          ]
        })
      });
    });

    await page.route('**/api/internal/machines/', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          machines: [
            {
              id: 'mach-julia-1',
              name: 'Julia 250',
              model: 'Julia',
              buildVolumeX: 250,
              buildVolumeY: 250,
              buildVolumeZ: 250,
              nozzleSizeMm: 0.4,
              costPerHour: 50,
              family: 'fdm',
              isAvailable: true
            }
          ]
        })
      });
    });

    await page.route('**/api/internal/processes/', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          processes: [
            {
              id: 'fdm',
              name: 'FDM',
              description: 'Fused Deposition Modeling',
              family: 'fdm',
              multiplier: 1.0,
              isActive: true
            }
          ]
        })
      });
    });

    await page.route('**/api/infill/', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          infillOptions: [
            {
              id: 'inf-20',
              label: 'Standard',
              percent: 20,
              description: 'Standard 20% infill'
            }
          ]
        })
      });
    });

    await page.route('**/api/precision/', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          precisionLevels: [
            {
              id: 'prec-2',
              label: 'Standard',
              layerHeightMm: 0.2,
              description: '0.2mm layer height'
            }
          ]
        })
      });
    });

    // Mock file upload
    await page.route('**/api/files/upload', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          message: 'Upload successful',
          files: [
            {
              original_name: 'test_box.stl',
              stored_name: 'test_box_stored.stl',
              url: 'http://localhost:8001/api/files/test_box_stored.stl',
              size: 684,
              uploadedFileId: 'file-uuid-1'
            }
          ]
        })
      });
    });

    // Mock initial DFM check
    await page.route('**/api/dfm/analyze', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          overhang: {
            overhang_percentage: 5,
            total_surface_area_mm2: 100,
            overhang_surface_area_mm2: 5,
            threshold_angle_deg: 45,
            total_face_count: 12,
            overhang_face_count: 1
          },
          auto_orient: {
            original_overhang_percentage: 5,
            best_overhang_percentage: 2,
            improvement_percent: 60,
            best_orientation: {
              rotation_x_deg: 90,
              rotation_y_deg: 0,
              rotation_z_deg: 0
            }
          },
          thin_wall: {
            has_thin_walls: false,
            min_wall_thickness_mm: 2.5,
            thin_wall_percentage: 0,
            limit_mm: 2,
            sample_count: 10,
            thin_sample_count: 0,
            thin_regions: []
          },
          manifold: {
            is_manifold: true,
            is_watertight: true,
            has_volume: true,
            has_inverted_normals: false,
            hole_count: 0,
            degenerate_face_count: 0,
            volume_mm3: 1000,
            triangle_count: 12,
            issues: []
          },
          printability_score: 0.85,
          score: 85,
          checks: [],
          recommendations: []
        })
      });
    });
  });

  const STL = Buffer.from('solid ascii\nfacet normal 0 0 0\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid');

  function priced(quoteLineId: string, dfmVerdict: string, dfmScore: number) {
    return {
      quoteLineId, dfmVerdict, dfmScore,
      break_down: { material_cost: 25.0, machineTime_price: 50.0, support_cost: 0.0, post_processing_cost: 10.0 },
      margin_price: 30.0, marginPercent: 35.0, unit_price: 115.0, total_price: 115.0, shipping_price: 0.0,
      calculatedPrice: 115.0, minimumApplied: false, charges: [], totalCharges: 0.0,
      fitReport: dfmVerdict === 'block' ? [{ check: 'thin_wall', action: 'block', message: 'Walls thinner than 0.8 mm' }] : [],
      geometry: { volumeMm3: 1000, surfaceAreaMm2: 100, boundingBox: [10, 10, 10], triangleCount: 12, isManifold: true },
      slicer: { printTimeSeconds: 3600, filamentGrams: 12.4, filamentMeters: 3.1, massGrams: 12.4, layers: 50,
                supportVolumeMm3: 0, infillVolumeMm3: 200, shellVolumeMm3: 800 },
    };
  }

  async function json(page: Page, url: string | RegExp, body: unknown, status = 200) {
    await page.route(url, (route) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) }));
  }

  /** Upload one part, step through the configurator and press Calculate. */
  /** A JWT-shaped token; the app reads only its `exp` (authStore ends a
   *  session whose token has expired). The default expires in 2100. */
  function jwt(expSeconds = 4102444800) {
    const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString('base64url');
    return `${b64({ alg: 'HS256', typ: 'JWT' })}.${b64({ sub: 'cust-e2e', exp: expSeconds })}.e2e-signature`;
  }

  async function uploadAndPrice(page: Page, token = jwt()) {
    // Pricing needs a signed-in customer (InlinePartCard's Calculate gate).
    await page.addInitScript((t) => {
      localStorage.setItem('fracktal-auth-customer', JSON.stringify({
        state: { token: t, isAuthenticated: true,
                 user: { id: 'cust-e2e', name: 'Jane Doe', email: 'jane.doe@example.com', role: 'customer' } },
        version: 0,
      }));
    }, token);
    await json(page, '**/api/auth/me', { id: 'cust-e2e', name: 'Jane Doe', email: 'jane.doe@example.com', role: 'customer' });
    // Checkout fills itself from the account (2026-10-29).
    await json(page, '**/api/account', { id: 'cust-e2e', name: 'Jane Doe', email: 'jane.doe@example.com',
      phone: '9990001111', company: null, emailVerified: true, addresses: [] });
    await page.goto('/');
    await page.locator('input[type="file"]').setInputFiles({ name: 'test_box.stl', mimeType: 'model/stl', buffer: STL });
    const continueBtn = page.locator('button:has-text("Continue")');
    await continueBtn.waitFor({ state: 'visible' });
    await continueBtn.click();
    const card = page.locator('[id^="part-card-"]').first();
    await card.waitFor({ state: 'visible' });
    await card.locator('button:has-text("FDM")').click();
    for (let step = 0; step < 5; step++) await card.locator('button:has-text("Next")').click();
    const calculate = card.locator('button:has-text("Calculate Price")');
    await expect(calculate).toBeEnabled();
    await calculate.click();
  }

  /** Nothing to type: checkout shows the account's own contact details. */
  async function expectSavedContact(page: Page) {
    await expect(page.getByText('jane.doe@example.com')).toBeVisible();
    await expect(page.getByText('9990001111')).toBeVisible();
    await expect(page.getByRole('button', { name: /edit for this order/i })).toBeVisible();
  }

  test('Review before payment: a flagged part joins the submission; Back and resubmit works (#398)', async ({ page }) => {
    await json(page, '**/api/customers/checkout-mode', { reviewBeforePayment: true });
    await json(page, '**/api/pricing/calculate', priced('quote-line-block', 'block', 25));

    const confirmBodies: any[] = [];
    await page.route('**/api/customers/confirm-order', async (route) => {
      confirmBodies.push(route.request().postDataJSON());
      await route.fulfill({ status: 201, contentType: 'application/json',
        body: JSON.stringify({ orderId: 'ord-review', orderNumber: 'FW-REVIEW', status: 'model_confirmed' }) });
    });
    await json(page, '**/api/customers/orders/ord-review', {
      id: 'ord-review', orderNumber: 'FW-REVIEW', status: 'model_confirmed', reviewBeforePayment: true,
      subtotal: 0, taxAmount: 0, totalAmount: 0, deliveryCost: 0, placedAt: new Date().toISOString(),
      items: [{ id: 'oi-1', fileName: 'test_box.stl', quantity: 1, unitPrice: 115, totalPrice: 115,
                materialName: 'PLA Standard', color: 'Black', reviewReason: 'DFM block (score 25)' }],
    });
    let checkoutBody: any = null;
    await page.route('**/api/customers/checkout', async (route) => {
      checkoutBody = route.request().postDataJSON();
      await route.fulfill({ status: 201, contentType: 'application/json',
        body: JSON.stringify({ orderId: 'ord-review', orderNumber: 'FW-REVIEW' }) });
    });
    await json(page, '**/api/customers/orders/all**', { orders: [] });

    await uploadAndPrice(page);

    // The flagged part waits for engineers instead of blocking the project.
    await expect(page.getByText('Needs manual review')).toBeVisible();
    await expect(page.locator('#btn-project-continue')).toHaveText(/Submit for review/);

    // Submit for review -> checkout shows an estimate, not a payable price.
    await page.locator('#btn-project-continue').click();
    await page.locator('#btn-project-continue-confirm').click();
    await expect(page).toHaveURL(/\/checkout\?orderId=ord-review/);
    await expect(page.getByText('Priced in our quote')).toBeVisible();
    await expect(page.getByText('Estimated total')).toBeVisible();
    await expect(page.getByText(/Nothing is charged now/)).toBeVisible();

    // Back to the project and submit again: same order, no error (found live 2026-10-14).
    await page.goBack();
    await page.locator('#btn-project-continue').click();
    await page.locator('#btn-project-continue-confirm').click();
    await expect(page).toHaveURL(/\/checkout\?orderId=ord-review/);
    expect(confirmBodies).toHaveLength(2);
    expect(confirmBodies[1].items.map((i: any) => i.quoteLineId)).toEqual(['quote-line-block']);

    // Submit: no payment is taken.
    await expectSavedContact(page);
    await page.getByRole('button', { name: /submit for review/i }).last().click();
    await expect(page).toHaveURL(/\/orders/);
    expect(checkoutBody.orderId).toBe('ord-review');
  });

  test('Ask an engineer: the question goes with the part in the review submission (#379)', async ({ page }) => {
    await json(page, '**/api/customers/checkout-mode', { reviewBeforePayment: true });
    await json(page, '**/api/pricing/calculate', priced('quote-line-ok', 'pass', 92));
    const confirmBodies: any[] = [];
    await page.route('**/api/customers/confirm-order', async (route) => {
      confirmBodies.push(route.request().postDataJSON());
      await route.fulfill({ status: 201, contentType: 'application/json',
        body: JSON.stringify({ orderId: 'ord-ask', orderNumber: 'FW-ASK', status: 'model_confirmed' }) });
    });
    await json(page, '**/api/customers/orders/ord-ask', {
      id: 'ord-ask', orderNumber: 'FW-ASK', status: 'model_confirmed', reviewBeforePayment: true,
      subtotal: 115, taxAmount: 0, totalAmount: 0, deliveryCost: 0, placedAt: new Date().toISOString(),
      items: [{ id: 'oi-1', fileName: 'test_box.stl', quantity: 1, unitPrice: 115, totalPrice: 115,
                reviewReason: 'Customer asked: Can this be printed in nylon?' }],
    });
    let helpLeadCalls = 0;
    await page.route('**/api/projects/**/help**', (route) => { helpLeadCalls++; return route.fulfill({ status: 200, body: '{}' }); });

    await uploadAndPrice(page);
    // A passing part is ready; the customer still wants an engineer's view.
    await page.getByRole('button', { name: /ask a question about this part/i }).click();
    await page.locator('textarea').fill('Can this be printed in nylon?');
    await page.getByRole('button', { name: /submit request/i }).click();

    await expect(page.getByText('Needs manual review')).toBeVisible();
    await expect(page.getByText('Your question: Can this be printed in nylon?')).toBeVisible();

    await page.locator('#btn-project-continue').click();
    await page.locator('#btn-project-continue-confirm').click();
    await expect(page).toHaveURL(/\/checkout\?orderId=ord-ask/);
    expect(confirmBodies[0].items).toEqual([{ quoteLineId: 'quote-line-ok', quantity: 1, customerNote: 'Can this be printed in nylon?' }]);
    expect(helpLeadCalls).toBe(0); // no separate lead: staff see it on the order
  });

  test('Instant payment mode: a passing part goes straight to checkout', async ({ page }) => {
    await json(page, '**/api/customers/checkout-mode', { reviewBeforePayment: false });
    await json(page, '**/api/pricing/calculate', priced('quote-line-pass-123', 'pass', 85));
    await json(page, '**/api/customers/confirm-order', { orderId: 'order-guest-uuid-123', orderNumber: 'FW-GUEST-123' }, 201);
    await json(page, '**/api/customers/orders/order-guest-uuid-123', {
      id: 'order-guest-uuid-123', orderNumber: 'FW-GUEST-123', status: 'model_confirmed', reviewBeforePayment: false,
      subtotal: 115, taxAmount: 20.7, totalAmount: 135.7, deliveryCost: 0, placedAt: new Date().toISOString(),
      items: [{ id: 'oi-1', fileName: 'test_box.stl', quantity: 1, unitPrice: 115, totalPrice: 115,
                materialName: 'PLA Standard', color: 'Black' }],
    });
    await json(page, '**/api/customers/checkout', { orderId: 'order-guest-uuid-123', orderNumber: 'FW-GUEST-123' }, 201);
    const placed = { id: 'order-guest-uuid-123', orderNumber: 'FW-GUEST-123', status: 'placed', totalAmount: 136,
      placedAt: new Date().toISOString(), items: [{ id: 'oi-1', fileName: 'test_box', quantity: 1 }], projectName: 'test_box' };
    await page.route('**/api/customers/orders/all**', (route) => route.fulfill({
      status: 200, contentType: 'application/json',
      // The placed order, not the Awaiting checkout drafts list.
      body: JSON.stringify({ orders: route.request().url().includes('status_filter=model_confirmed') ? [] : [placed] }),
    }));

    await uploadAndPrice(page);
    await expect(page.locator('#btn-project-continue')).toHaveText(/Continue to checkout/);
    await page.locator('#btn-project-continue').click();
    await page.locator('#btn-project-continue-confirm').click();
    await expect(page).toHaveURL(/\/checkout/);

    await expectSavedContact(page);
    await page.locator('button:has-text("Place Order")').click();
    await expect(page).toHaveURL(/\/orders/);

    await expect(page.getByText('FW-GUEST-123', { exact: true })).toBeVisible();
  });

  // Found live 2026-10-23: a customer whose 7-day login had run out still saw
  // their name in the sidebar, and confirming the order bounced them to
  // /login for no visible reason.
  test('An expired session asks to log in again and keeps the project', async ({ page }) => {
    await page.clock.install();
    await json(page, '**/api/customers/checkout-mode', { reviewBeforePayment: false });
    await json(page, '**/api/pricing/calculate', priced('quote-line-pass-123', 'pass', 85));
    await json(page, '**/api/customers/orders/all**', { orders: [] });
    let confirmCalls = 0;
    await page.route('**/api/customers/confirm-order', (route) => {
      confirmCalls += 1;
      return route.fulfill({ status: 201, contentType: 'application/json',
        body: JSON.stringify({ orderId: 'ord-1', orderNumber: 'FW-1', status: 'model_confirmed' }) });
    });

    await uploadAndPrice(page, jwt(Math.floor(Date.now() / 1000) + 2 * 3600));
    await expect(page.locator('#btn-project-continue')).toHaveText(/Continue to checkout/);

    await page.clock.fastForward('03:00:00'); // the login token is now past its expiry
    await page.locator('#btn-project-continue').click();
    await page.locator('#btn-project-continue-confirm').click();

    await expect(page).toHaveURL(/\/login/);
    await expect(page.getByText('Your session has expired', { exact: true })).toBeVisible();
    await expect(page.getByText('Log in / Sign up').first()).toBeVisible();
    expect(confirmCalls).toBe(0);

    await json(page, '**/api/auth/login', { access_token: jwt(), token_type: 'bearer',
      user: { id: 'cust-e2e', name: 'Jane Doe', email: 'jane.doe@example.com', role: 'customer' } });
    await page.locator('input[type="email"]').fill('jane.doe@example.com');
    await page.locator('input[type="password"]').fill('secret-password');
    await page.locator('button[type="submit"]').click();

    // Back on the same project, still priced, and the order goes through.
    await expect(page.locator('#btn-project-continue')).toHaveText(/Continue to checkout/);
    await page.locator('#btn-project-continue').click();
    await page.locator('#btn-project-continue-confirm').click();
    await expect(page).toHaveURL(/\/checkout\?orderId=ord-1/);
    expect(confirmCalls).toBe(1);
  });

  // #336: one "My Projects" entry holds the projects and the upload.
  test('My Projects: + opens the upload, and the uploaded file shows under My Projects', async ({ page }) => {
    await page.goto('/projects');
    const nav = page.getByRole('navigation').first();
    await expect(nav.getByRole('link', { name: 'Upload', exact: true })).toHaveCount(0);
    await nav.getByRole('button', { name: 'New project: upload files' }).click();
    await expect(page).toHaveURL(/\/$/); // the upload and configure page

    await page.locator('input[type="file"]').setInputFiles({ name: 'bracket.stl', mimeType: 'model/stl', buffer: STL });
    const continueBtn = page.locator('button:has-text("Continue")');
    await continueBtn.waitFor({ state: 'visible' });
    await continueBtn.click();

    // The new file is in the project tree under My Projects.
    await expect(nav.getByText(/bracket/).first()).toBeVisible();
    // The label leads to the My Projects page.
    await nav.getByRole('link', { name: 'My Projects' }).click();
    await expect(page).toHaveURL(/\/projects$/);
  });
});
