import { test, expect, Page } from '@playwright/test';

// The front page's "Vendor bills" playback: PDF.js draws each recorded bill under the page's
// own policy, and each value read is tied to its box on the PDF.

type Watch = { problems: string[] };

async function open(page: Page): Promise<Watch> {
  const watch: Watch = { problems: [] };
  const record = (where: string, text: string) => {
    if (/content security policy|refused to/i.test(text)) watch.problems.push(`${where}: ${text}`);
  };
  page.on('console', message => record('console', message.text()));
  page.on('pageerror', error => watch.problems.push(`pageerror: ${error.message}`));
  page.on('worker', worker => worker.on('console', message => record('worker', message.text())));
  await page.addInitScript(() => {
    document.addEventListener('securitypolicyviolation', event => {
      console.error(`Content Security Policy violation: ${event.violatedDirective} ${event.blockedURI}`);
    });
  });
  const response = await page.goto('/');
  // Without the policy header this test would pass on a page that enforces nothing.
  expect(response!.headers()['content-security-policy']).toContain("default-src 'self'");
  await page.locator('#bills').scrollIntoViewIfNeeded();
  return watch;
}

async function rendered(page: Page, id: string) {
  await expect(page.locator('[data-bill-pages]')).toHaveAttribute('data-rendered', id, { timeout: 20_000 });
  const inked = await page.locator('[data-bill-pages] canvas').first().evaluate((canvas: HTMLCanvasElement) => {
    const { data } = canvas.getContext('2d')!.getImageData(0, 0, canvas.width, canvas.height);
    let dark = 0;
    for (let i = 0; i < data.length; i += 4) if (data[i]! < 128 && data[i + 3]! > 0) dark++;
    return dark;
  });
  expect(inked).toBeGreaterThan(500);
}

test('each recorded bill draws its PDF, decision and payload with no policy violation', async ({ page }) => {
  const watch = await open(page);
  const tabs = page.getByRole('tablist', { name: 'Recorded vendor bills' }).getByRole('tab');
  await expect(tabs).toHaveText(['Matches its PO', 'Price 4% over the PO', 'Bank details changed', 'Printed from Chrome']);
  const verdict = page.locator('[data-bill-verdict]');
  const payload = page.locator('[data-bill-payload]');

  await rendered(page, 'inv-042-clean');
  await expect(verdict).toContainText('Posted: sent to the ERP');
  await expect(payload).toContainText('"po": "PO-25018"');
  await expect(page.locator('[data-bill-pages] .box').first()).toBeVisible();

  await tabs.nth(1).click();
  await rendered(page, 'inv-068-price_over_tolerance');
  await expect(verdict).toContainText('Needs a person: Price over tolerance');
  await expect(verdict).toContainText('4.0%');
  await expect(page.locator('[data-bill-match] tr.over')).toHaveCount(1);
  await expect(payload).toBeHidden();
  await expect(page.locator('[data-bill-payload-note]')).toContainText('Nothing is sent');

  await tabs.nth(2).click();
  await rendered(page, 'inv-076-bank_details_changed');
  await expect(verdict).toContainText('Needs a person: Bank details changed');

  await tabs.nth(3).click();
  await rendered(page, 'chrome-1');
  await expect(verdict).toContainText('Printed to PDF by Chrome');
  await expect(payload).toContainText('"po": "PO-24017"');

  await expect(page.locator('[data-bills-error]')).toBeHidden();
  expect(watch.problems).toEqual([]);
});

test('pointing at a value lights its box on the PDF, and the reverse', async ({ page }) => {
  const watch = await open(page);
  await rendered(page, 'inv-042-clean');
  const row = page.locator('[data-bill-fields] tr[data-key="field-total"]');
  const box = page.locator('[data-bill-pages] .box[data-key="field-total"]');

  await row.hover();
  await expect(box).toHaveClass(/\blit\b/);
  await page.mouse.move(0, 0);
  await expect(box).not.toHaveClass(/\blit\b/);

  await box.hover();
  await expect(row).toHaveClass(/\blit\b/);
  await page.mouse.move(0, 0);
  await expect(row).not.toHaveClass(/\blit\b/);

  const cell = page.locator('[data-bill-lines] td[data-key="line-0-amount"]');
  await cell.focus();
  await expect(page.locator('[data-bill-pages] .box[data-key="line-0-amount"]')).toHaveClass(/\blit\b/);
  expect(watch.problems).toEqual([]);
});

test('the section stays apart from the property flow and fits a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const watch = await open(page);
  await rendered(page, 'inv-042-clean');
  const heading = page.getByRole('heading', { name: 'Vendor bills', exact: true });
  await expect(heading).toBeVisible();
  // "invoice" is a category in the property flow, so this section's tabs never use the word.
  const names = await page.getByRole('tablist', { name: 'Recorded vendor bills' }).getByRole('tab').allTextContents();
  for (const name of [...names, await heading.textContent()]) expect(name!.toLowerCase()).not.toContain('invoice');
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);
  expect(watch.problems).toEqual([]);
});
