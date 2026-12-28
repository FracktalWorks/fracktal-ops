import { test, expect, type Page } from '@playwright/test';

// Forgot / reset password (Metorite 1557), in a real browser: the reset
// link's token leaves the address bar, and a reset ends on the right sign-in
// page without signing anyone in. The backend is mocked.

async function json(page: Page, url: string, body: unknown, status = 200) {
  await page.route(url, (route) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) }));
}

test.describe('Forgot / reset password', () => {
  test('a staff member asks for a link from the staff sign-in page', async ({ page }) => {
    await json(page, '**/api/auth/forgot-password', { message: 'sent' });
    await page.goto('/staff/login');
    await page.getByRole('link', { name: 'Forgot your password?' }).click();
    await expect(page).toHaveURL(/\/forgot-password\?portal=staff$/);
    await page.getByLabel('Email address').fill('asha@fracktal.in');
    await page.getByRole('button', { name: 'Send reset link' }).click();
    await expect(page.getByText('Check your email')).toBeVisible();
    await page.getByRole('link', { name: 'Back to sign in' }).click();
    await expect(page).toHaveURL(/\/staff\/login$/);
  });

  for (const [signIn, path, heading] of [
    ['staff', /\/staff\/login$/, 'Staff sign-in'],
    ['customer', /\/login$/, 'Sign in to your account'],
  ] as const) {
    test(`the link sets a new password, then sends a ${signIn} to sign in`, async ({ page }) => {
      let sent: unknown = null;
      await page.route('**/api/auth/reset-password', async (route) => {
        sent = route.request().postDataJSON();
        await route.fulfill({ status: 200, contentType: 'application/json',
          body: JSON.stringify({ message: 'Your password is changed.', signIn }) });
      });
      await page.goto('/reset-password?token=link-token-123');
      await expect(page.getByRole('heading', { name: 'Set a new password' })).toBeVisible();
      await expect(page).toHaveURL(/\/reset-password$/);

      await page.getByLabel(/New password/).fill('new-password-2');
      await page.getByLabel('Repeat the new password').fill('new-password-2');
      await page.getByRole('button', { name: 'Set new password' }).click();

      await expect(page).toHaveURL(path);
      await expect(page.getByRole('heading', { name: heading })).toBeVisible();
      expect(sent).toEqual({ token: 'link-token-123', password: 'new-password-2' });
      // Nothing was stored: the reset signs nobody in.
      const stored = await page.evaluate(() => [localStorage.getItem('fracktal-auth-staff'), localStorage.getItem('fracktal-auth-customer')]);
      for (const value of stored) expect(value ?? '').not.toContain('access_token');
      expect(JSON.stringify(stored)).not.toMatch(/"token":"[^"]+"/);
    });
  }
});
