import { test, expect, type Page } from '@playwright/test';

// A quote email's link (Metorite 1567), in a real browser: the claim code
// leaves the address bar, survives signing in, and is sent once to claim the
// quote before it loads. The backend is mocked.

const CODE = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJnMSJ9.c2lnbmF0dXJl';
const GROUP = {
  id: 'g1', status: 'sent', subtotal: 1000, taxAmount: 180, shippingPrice: 0, createdAt: '2026-12-01T00:00:00Z',
  items: [{ id: 'q1', status: 'sent', quantity: 1, calculatedPrice: 1000, taxAmount: 180, shippingPrice: 0,
            fileName: 'bracket.stl', createdAt: '2026-12-01T00:00:00Z' }],
};

function sessionToken(): string {
  const b64 = (o: object) => Buffer.from(JSON.stringify(o)).toString('base64url');
  return `${b64({ alg: 'HS256' })}.${b64({ sub: 'u1', exp: Math.floor(Date.now() / 1000) + 3600 })}.sig`;
}

async function mockBackend(page: Page) {
  const claims: unknown[] = [];
  await page.route('**/api/auth/login', (route) => route.fulfill({
    status: 200, contentType: 'application/json',
    body: JSON.stringify({ access_token: sessionToken(), token_type: 'bearer',
      user: { id: 'u1', name: 'Asha', email: 'asha@example.com', role: 'customer' } }),
  }));
  await page.route('**/api/quotes/groups/g1/claim', async (route) => {
    claims.push(route.request().postDataJSON());
    await route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ quoteId: 'g1', claimed: true }) });
  });
  await page.route('**/api/quotes/groups/g1', (route) => {
    const signedIn = Boolean(route.request().headers()['authorization']);
    return route.fulfill({ status: signedIn ? 200 : 401, contentType: 'application/json',
      body: JSON.stringify(signedIn ? GROUP : { detail: 'Not authenticated' }) });
  });
  return claims;
}

test.describe('Quote email link', () => {
  test('a signed-out customer signs in on the quote page and the quote is claimed once', async ({ page }) => {
    const claims = await mockBackend(page);
    await page.goto(`/quote/g1?claim=${CODE}`);
    await expect(page.getByRole('heading', { name: 'Sign in to see your quote' })).toBeVisible();
    await expect(page).toHaveURL(/\/quote\/g1$/);
    expect(claims).toEqual([]);

    await page.getByRole('button', { name: 'Sign in', exact: true }).click();
    const dialog = page.getByRole('dialog');
    await dialog.getByPlaceholder('you@example.com').fill('asha@example.com');
    await dialog.getByPlaceholder('••••••••').fill('password-1');
    await dialog.locator('button[type="submit"]').click();

    await expect(page.getByText('bracket.stl').first()).toBeVisible();
    expect(claims).toEqual([{ token: CODE }]);
    await expect(page).toHaveURL(/\/quote\/g1$/);
    // Used, so not kept anywhere in the browser.
    const kept = await page.evaluate(() => JSON.stringify({ ...sessionStorage }) + JSON.stringify({ ...localStorage }));
    expect(kept).not.toContain(CODE);
  });
});
