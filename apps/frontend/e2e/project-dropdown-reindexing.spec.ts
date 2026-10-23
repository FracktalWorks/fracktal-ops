import { test, expect } from '@playwright/test';

test.describe('Issue #165 - Upload File Dropdown Reindexing After Order Placement', () => {
  test.beforeEach(async ({ page }) => {
    // Mock reference endpoints so page loads cleanly
    await page.route('**/api/admin/materials/**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          materials: [
            { id: 'mat-1', name: 'PLA', colors: ['White'], pricePerGram: 1, isActive: true, family: 'fdm', density: 1.24 },
          ],
        }),
      });
    });

    await page.route('**/api/admin/processes/**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          processes: [{ id: 'fdm', name: 'FDM', description: 'FDM', family: 'fdm', multiplier: 1.0, isActive: true }],
        }),
      });
    });

    await page.route('**/api/admin/infill-options/**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ infill_options: [] }),
      });
    });

    await page.route('**/api/admin/precision-options/**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ precision_options: [] }),
      });
    });

    await page.route('**/api/customers/orders/all**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ orders: [] }),
      });
    });

    await page.route('**/api/customers/quotes/all**', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ quotes: [] }),
      });
    });
  });

  test('Upload file dropdown filters ordered items and re-sequences labels sequentially with no gaps', async ({ page }) => {
    await page.goto('/');

    // Seed 3 projects. A guest's projects live in sessionStorage (store/hybridStorage.ts).
    await page.evaluate(() => {
      const initialProjects = {
        state: {
          projects: [
            {
              id: 'proj-uuid-1',
              name: 'Project 1',
              status: 'configuring',
              savedAt: new Date().toISOString(),
              items: [{ id: 'item-1', fileName: 'bracket.stl', quantity: 1 }],
            },
            {
              id: 'proj-uuid-2',
              name: 'Project 2',
              status: 'configuring',
              savedAt: new Date().toISOString(),
              items: [{ id: 'item-2', fileName: 'gear.stl', quantity: 1 }],
            },
            {
              id: 'proj-uuid-3',
              name: 'Project 3',
              status: 'configuring',
              savedAt: new Date().toISOString(),
              items: [{ id: 'item-3', fileName: 'housing.stl', quantity: 1 }],
            },
          ],
          activeSessionProjectId: null,
        },
        version: 3,
      };
      sessionStorage.setItem('fracktal-projects', JSON.stringify(initialProjects));
    });

    await page.reload();

    // One "My Projects" entry holds the project tree and the upload (#336);
    // there is no separate "Upload" section any more.
    const projectsNav = page.getByRole('link', { name: 'My Projects' });
    await expect(projectsNav).toBeVisible();
    await expect(page.getByRole('link', { name: 'Upload', exact: true })).toHaveCount(0);
    await expect(page.getByRole('button', { name: 'New project: upload files' })).toBeVisible();

    const buffer = Buffer.from('solid test\nendsolid test\n');

    async function triggerUpload(fileName: string) {
      const fileInput = page.locator('input[type="file"]').first();
      await fileInput.setInputFiles({
        name: fileName,
        mimeType: 'model/stl',
        buffer,
      });

      // If Rename prompt appears, click Continue
      const continueBtn = page.locator('button:has-text("Continue")');
      await continueBtn.waitFor({ state: 'visible', timeout: 5000 });
      await continueBtn.click();
    }

    // Step 1: Initial upload with 3 projects in store
    await triggerUpload('new_part1.stl');

    // Routing dialog should now be visible
    const dialog = page.locator('[role="dialog"][data-state="open"]');
    await expect(dialog).toBeVisible();

    const existingProjectBtn = dialog.locator('button:has-text("Existing Project")');
    await existingProjectBtn.click();

    // Verify dropdown initially shows Project 1, Project 2, Project 3
    const select = dialog.locator('select[aria-label="Select Project"]');
    await expect(select).toBeVisible();

    const options = select.locator('option');
    await expect(options).toHaveCount(3);
    await expect(options.nth(0)).toHaveText(/^bracket · .+ \(1 part\)$/);
    await expect(options.nth(0)).toHaveAttribute('value', 'proj-uuid-1');
    await expect(options.nth(1)).toHaveText(/^gear · .+ \(1 part\)$/);
    await expect(options.nth(1)).toHaveAttribute('value', 'proj-uuid-2');
    await expect(options.nth(2)).toHaveText(/^housing · .+ \(1 part\)$/);
    await expect(options.nth(2)).toHaveAttribute('value', 'proj-uuid-3');

    // Close the dialog
    await dialog.locator('button:has-text("Cancel")').click();

    // Step 2: Order Project 1 (mark ordered in store)
    await page.evaluate(() => {
      const raw = sessionStorage.getItem('fracktal-projects');
      if (raw) {
        const parsed = JSON.parse(raw);
        parsed.state.projects = parsed.state.projects.map((p: any) =>
          p.id === 'proj-uuid-1' ? { ...p, status: 'ordered' } : p
        );
        sessionStorage.setItem('fracktal-projects', JSON.stringify(parsed));
      }
    });

    // Reload page to simulate revisiting / refreshing after placing an order
    await page.reload();

    // Upload another file
    await triggerUpload('new_part2.stl');

    await expect(dialog).toBeVisible();
    await existingProjectBtn.click();

    // The ordered project drops out; each remaining project keeps its own
    // name from its parts (#389), never a renumbered "Project N".
    const updatedOptions = select.locator('option');
    await expect(updatedOptions).toHaveCount(2);

    await expect(updatedOptions.nth(0)).toHaveText(/^gear · .+ \(1 part\)$/);
    await expect(updatedOptions.nth(0)).toHaveAttribute('value', 'proj-uuid-2');

    await expect(updatedOptions.nth(1)).toHaveText(/^housing · .+ \(1 part\)$/);
    await expect(updatedOptions.nth(1)).toHaveAttribute('value', 'proj-uuid-3');

    // Close dialog
    await dialog.locator('button:has-text("Cancel")').click();

    // Step 3: Now order the gear project (proj-uuid-2)
    await page.evaluate(() => {
      const raw = sessionStorage.getItem('fracktal-projects');
      if (raw) {
        const parsed = JSON.parse(raw);
        parsed.state.projects = parsed.state.projects.map((p: any) =>
          p.id === 'proj-uuid-2' ? { ...p, status: 'ordered' } : p
        );
        sessionStorage.setItem('fracktal-projects', JSON.stringify(parsed));
      }
    });

    await page.reload();

    await triggerUpload('new_part3.stl');
    await expect(dialog).toBeVisible();
    await existingProjectBtn.click();

    // Only the housing project (proj-uuid-3) is left
    const singleOption = select.locator('option');
    await expect(singleOption).toHaveCount(1);
    await expect(singleOption.nth(0)).toHaveText(/^housing · .+ \(1 part\)$/);
    await expect(singleOption.nth(0)).toHaveAttribute('value', 'proj-uuid-3');
  });
});
