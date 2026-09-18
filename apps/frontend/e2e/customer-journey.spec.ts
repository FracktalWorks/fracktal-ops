import { test, expect } from '@playwright/test';

test.describe('E2E Customer Journey Integration Suite', () => {
  test.beforeEach(async ({ page }) => {
    // Mock the reference configuration endpoints
    await page.route('**/api/internal/materials/', async (route) => {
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
          recommendations: []
        })
      });
    });
  });

  test('Design printability checks block low-DFM parts', async ({ page }) => {
    // Mock low DFM pricing calculate response
    await page.route('**/api/pricing/calculate', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          quoteLineId: 'quote-line-block',
          dfmVerdict: 'block',
          dfmScore: 25,
          material_cost: 25.0,
          machineTime_price: 50.0,
          support_cost: 0.0,
          post_processing_cost: 10.0,
          margin_price: 30.0,
          marginPercent: 35.0,
          unit_price: 115.0,
          total_price: 115.0,
          shipping_price: 0.0,
          calculatedPrice: 115.0,
          minimumApplied: false,
          charges: [],
          totalCharges: 0.0,
          fitReport: [
            {
              check: 'thin_wall',
              action: 'block',
              detail: 'Thin wall violation.'
            }
          ],
          geometry: {
            volumeMm3: 1000,
            surfaceAreaMm2: 100,
            boundingBox: [10, 10, 10],
            triangleCount: 12,
            isManifold: true
          },
          slicer: {
            printTimeSeconds: 3600,
            filamentGrams: 12.4,
            filamentMeters: 3.1,
            massGrams: 12.4,
            layers: 50,
            supportVolumeMm3: 0,
            infillVolumeMm3: 200,
            shellVolumeMm3: 800
          }
        })
      });
    });

    await page.goto('/');

    // Upload the file directly to the hidden input element
    const fileInput = page.locator('input[type="file"]');
    await fileInput.setInputFiles({
      name: 'test_box.stl',
      mimeType: 'model/stl',
      buffer: Buffer.from('solid ascii\nfacet normal 0 0 0\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid'),
    });

    // Confirm rename dialog
    const continueBtn = page.locator('button:has-text("Continue")');
    await continueBtn.waitFor({ state: 'visible' });
    await continueBtn.click();

    // Step through the configuration wizard
    const card = page.locator('[id^="part-card-"]').first();
    await card.waitFor({ state: 'visible' });

    // Step 1: Process
    await card.locator('button:has-text("FDM")').click();
    await card.locator('button:has-text("Next")').click();

    // Step 2: Material
    await card.locator('button:has-text("Next")').click();

    // Step 3: Color
    await card.locator('button:has-text("Next")').click();

    // Step 4: Resolution
    await card.locator('button:has-text("Next")').click();

    // Step 5: Density
    await card.locator('button:has-text("Next")').click();

    // Step 6: Quantity (last step)
    // The "Calculate Price" button should be enabled now
    const calculateBtn = card.locator('button:has-text("Calculate Price")');
    await expect(calculateBtn).toBeEnabled();
    await calculateBtn.click();

    // Verify low DFM blocks confirmation
    const confirmBtn = card.locator('button:has-text("Confirm")');
    await expect(confirmBtn).toBeDisabled();

    // Verify warning banner displays block message
    await expect(card.locator('text=DFM Auto-Quote Blocked')).toBeVisible();
    await expect(card.locator('text=This design violates manufacturing rules')).toBeVisible();
  });

  test('Successful customer guest checkout flow', async ({ page }) => {
    // Mock high DFM pricing calculate response
    await page.route('**/api/pricing/calculate', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          quoteLineId: 'quote-line-pass-123',
          dfmVerdict: 'pass',
          dfmScore: 85,
          material_cost: 25.0,
          machineTime_price: 50.0,
          support_cost: 0.0,
          post_processing_cost: 10.0,
          margin_price: 30.0,
          marginPercent: 35.0,
          unit_price: 115.0,
          total_price: 115.0,
          shipping_price: 0.0,
          calculatedPrice: 115.0,
          minimumApplied: false,
          charges: [],
          totalCharges: 0.0,
          geometry: {
            volumeMm3: 1000,
            surfaceAreaMm2: 100,
            boundingBox: [10, 10, 10],
            triangleCount: 12,
            isManifold: true
          },
          slicer: {
            printTimeSeconds: 3600,
            filamentGrams: 12.4,
            filamentMeters: 3.1,
            massGrams: 12.4,
            layers: 50,
            supportVolumeMm3: 0,
            infillVolumeMm3: 200,
            shellVolumeMm3: 800
          }
        })
      });
    });

    // Mock confirm-order submission
    await page.route('**/api/customers/confirm-order', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          orderId: 'order-guest-uuid-123',
          orderNumber: 'FW-GUEST-123'
        })
      });
    });

    // Mock checkout submission
    await page.route('**/api/customers/checkout', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          orderId: 'order-guest-uuid-123',
          orderNumber: 'FW-GUEST-123',
          accountCreated: false,
          accountExists: false,
          access_token: null,
          user: null
        })
      });
    });

    // Mock orders list page query
    await page.route('**/api/customers/orders/all**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          orders: [
            {
              id: 'order-guest-uuid-123',
              orderNumber: 'FW-GUEST-123',
              status: 'placed',
              totalAmount: 136, // Keep it as an integer so toLocaleString matches ₹136 exactly
              placedAt: new Date().toISOString(),
              items: [
                {
                  id: 'item-uuid-123',
                  fileName: 'test_box',
                  quantity: 1
                }
              ],
              projectName: 'Untitled Project'
            }
          ]
        })
      });
    });

    await page.goto('/');

    // Upload the file directly to the hidden input element
    const fileInput = page.locator('input[type="file"]');
    await fileInput.setInputFiles({
      name: 'test_box.stl',
      mimeType: 'model/stl',
      buffer: Buffer.from('solid ascii\nfacet normal 0 0 0\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid'),
    });

    // Confirm rename dialog
    const continueBtn = page.locator('button:has-text("Continue")');
    await continueBtn.waitFor({ state: 'visible' });
    await continueBtn.click();

    // Step through the configuration wizard
    const card = page.locator('[id^="part-card-"]').first();
    await card.waitFor({ state: 'visible' });

    // Step 1: Process
    await card.locator('button:has-text("FDM")').click();
    await card.locator('button:has-text("Next")').click();

    // Step 2: Material
    await card.locator('button:has-text("Next")').click();

    // Step 3: Color
    await card.locator('button:has-text("Next")').click();

    // Step 4: Resolution
    await card.locator('button:has-text("Next")').click();

    // Step 5: Density
    await card.locator('button:has-text("Next")').click();

    // Calculate Price
    const calculateBtn = card.locator('button:has-text("Calculate Price")');
    await expect(calculateBtn).toBeEnabled();
    await calculateBtn.click();

    // Verify Confirm (the decorative card button) is enabled
    const confirmBtn = card.locator('button:has-text("Confirm")');
    await expect(confirmBtn).toBeEnabled();

    // Click the bottom "Get Quote for Entire Project" button to confirm order
    const getQuoteBtn = page.locator('button:has-text("Get Quote for Entire Project")');
    await getQuoteBtn.waitFor({ state: 'visible' });
    await getQuoteBtn.click();

    // Should navigate to checkout page
    await expect(page).toHaveURL(/\/checkout/);

    // Fill in checkout details
    await page.locator('input[placeholder="Enter full name"]').fill('Jane Doe');
    await page.locator('input[placeholder="name@company.com"]').fill('jane.doe@example.com');
    await page.locator('input[placeholder="Phone number"]').fill('9990001111');

    // Submit Checkout Form
    await page.locator('button:has-text("Place Order")').click();

    // Should redirect to orders page
    await expect(page).toHaveURL(/\/orders/);

    // Verify localStorage tracking has guest order ID
    const guestOrdersRaw = await page.evaluate(() => localStorage.getItem('fracktal-guest-order-ids'));
    const guestOrders = JSON.parse(guestOrdersRaw || '[]');
    expect(guestOrders).toContain('order-guest-uuid-123');

    // Verify order is displayed in orders list using strict exact-text locators
    await expect(page.getByText('FW-GUEST-123', { exact: true })).toBeVisible();
    await expect(page.getByText('₹136', { exact: true })).toBeVisible();
  });
});
