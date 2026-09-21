import { test, expect } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';

test.describe('3D Model Viewer Render Verification', () => {
  test('renders 3D model visibly with vertex colors upon loading STL', async ({ page }) => {
    const consoleErrors: string[] = [];
    page.on('console', (msg) => {
      console.log('PAGE LOG:', msg.type(), msg.text());
      if (msg.type() === 'error') {
        consoleErrors.push(msg.text());
      }
    });
    page.on('requestfailed', (req) => {
      console.log('REQUEST FAILED:', req.url(), req.failure()?.errorText);
    });
    page.on('response', (res) => {
      if (res.status() >= 400) {
        console.log('HTTP ERROR RESPONSE:', res.status(), res.url());
      }
    });

    // Mock the DFM analyze API so the page finishes analysis cleanly
    const mockReport = JSON.stringify({
      printability_score: 85,
      wall_thickness: { thin_regions: [], thin_face_indices: [], has_thin_walls: false, min_wall_thickness_mm: 2, thin_wall_percentage: 0, limit_mm: 2 },
      overhang: { overhang_face_centroids: [], overhang_face_indices: [], overhang_percentage: 0, threshold_angle_deg: 45 },
      cavity: { cavities: [], narrow_openings: [], narrow_opening_face_indices: [], trapped_cavity_count: 0, total_cavity_volume_mm3: 0, narrow_opening_count: 0 },
      mesh_integrity: {
        hole_locations: [],
        degenerate_face_locations: [],
        degenerate_face_indices: [],
        non_manifold_face_indices: [],
        is_valid_format: true,
        is_watertight: true,
        is_manifold: true,
        has_inverted_normals: false,
        has_volume: true,
        hole_count: 0,
        non_manifold_edge_count: 0,
        degenerate_face_count: 0,
        volume_mm3: 1000,
        triangle_count: 12,
        issues: [],
        unit_scale_warning: null,
      },
      sharp_corners: { corners: [], corner_face_indices: [], sharp_corner_count: 0, min_angle_deg: 90 },
      support_risk: {
        bridges: [],
        bridge_face_indices: [],
        trapped_overhangs: [],
        trapped_overhang_face_indices: [],
        bridge_count: 0,
        max_bridge_span_mm: 0,
        trapped_overhang_count: 0,
      },
      warping_risk: { location: null, largest_flat_base_area_mm2: 0, face_indices: [], has_high_warping_risk: false, risk_level: 'low' },
      build_volume: null,
      auto_orient: null,
      checks: [],
      recommendations: [],
    });

    await page.route('**/dfm-api/**', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: mockReport });
    });
    await page.route('**/analyze', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: mockReport });
    });

    await page.goto('/dfm-check');
    await expect(page.locator('h1, h2, p:has-text("DFM")').first()).toBeVisible();

    const stlPath = path.resolve(process.cwd(), '../slicer-service/test_box.stl');
    const stlBuffer = fs.readFileSync(stlPath);

    const fileInput = page.locator('input[type="file"]');
    await fileInput.setInputFiles({
      name: 'test_box.stl',
      mimeType: 'model/stl',
      buffer: stlBuffer,
    });

    // Verify canvas is mounted
    const canvas = page.locator('canvas');
    await expect(canvas).toBeVisible({ timeout: 10000 });

    // Allow Three.js multiple frames to load the geometry and render
    await page.waitForTimeout(2000);

    // Verify canvas size is non-zero
    const box = await canvas.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.width).toBeGreaterThan(100);
    expect(box!.height).toBeGreaterThan(100);

    // Save screenshot of the canvas and container
    const screenshotPath = path.resolve('test-results', 'viewer_rendered.png');
    await canvas.screenshot({ path: screenshotPath });

    // Also take a full page screenshot
    const fullPagePath = path.resolve('test-results', 'dfm_page_rendered.png');
    await page.screenshot({ path: fullPagePath });

    // Verify volume stat rendered
    await expect(page.locator('text=1.00 cm³')).toBeVisible();

    // Verify screenshot file exists and has substantial size (indicating rendered 3D geometry rather than blank canvas)
    expect(fs.existsSync(screenshotPath)).toBe(true);
    const stats = fs.statSync(screenshotPath);
    expect(stats.size).toBeGreaterThan(20000); // Rendered 3D scene screenshot is > 30KB; blank canvas was ~7KB

    // Confirm no critical shader, WebGL, or vertex color errors were logged
    const vertexColorErrors = consoleErrors.filter((e) =>
      /vertexColors|attribute 'color'|GL_INVALID|Shader|compile/i.test(e)
    );
    expect(vertexColorErrors).toEqual([]);
  });
});
