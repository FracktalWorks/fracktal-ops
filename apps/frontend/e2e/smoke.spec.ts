import { test, expect } from '@playwright/test';

test.describe('Customer Portal & Tools Smoke Suite', () => {
  test('Customer Home Page loads and displays main header and branding', async ({ page }) => {
    await page.goto('/');
    
    // Check document title
    await expect(page).toHaveTitle(/Fracktal/i);
    
    // Check main container visibility
    const body = page.locator('body');
    await expect(body).toBeVisible();
  });

  test('Public DFM Checker tool loads standalone route (/dfm-check)', async ({ page }) => {
    await page.goto('/dfm-check');
    
    // Check page content renders clean light theme
    const container = page.locator('.force-light');
    await expect(container).toBeVisible();
    
    // Check heading or logo visibility
    const heading = page.locator('h1, h2, header').first();
    await expect(heading).toBeVisible();
  });

  test('Navigation and brand logo integrity', async ({ page }) => {
    await page.goto('/');
    
    // Find images / brand logo elements on page
    const logoOrHeader = page.locator('header, img, svg').first();
    await expect(logoOrHeader).toBeVisible();
  });
});
