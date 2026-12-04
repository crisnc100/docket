import { test, expect, type Page } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

// Your own units on the beta stack (plan PR 3: R1, R6, R7). The worker answers from a scripted
// model, and the lease comes from tests/browser/test_units_browser.py, mounted at
// DOCKET_UPLOAD_FILES. Script-like unit text here is test data for R7.
const FILES = process.env.DOCKET_UPLOAD_FILES || '/uploads';
const LEASE = 'elm-street-lease.pdf';
const NO_UNITS = 'Read. You have no units of your own yet, so it is waiting for review in the queue.';
const HELD = 'Read and matched against your units. It is waiting for review in the queue.';
const ENDING = 'This sandbox ends in less than five minutes, so it takes no new documents. Start fresh to delete it and upload to a new one.';
const DELETED = 'Deleted. The last copies in the workflow store and on disk are erased within a few minutes.';

async function openDocket(page: Page) {
  const response = await page.goto('/reviewer');
  expect(response!.status()).toBe(200);
  await expect(page.getByRole('heading', { name: 'Try your own PDF' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Your units' })).toBeVisible();
}

async function upload(page: Page) {
  await page.getByLabel('PDF file').setInputFiles({ name: LEASE, mimeType: 'application/pdf', buffer: readFileSync(join(FILES, LEASE)) });
  await page.getByRole('checkbox', { name: "This is a document I'm okay sharing" }).check();
  await page.getByRole('button', { name: 'Upload and read' }).click();
}

async function fillUnit(page: Page, index: number, address: string, tenants: string[]) {
  const unit = page.getByRole('group', { name: `UNIT-${9001 + index}` });
  await unit.getByLabel('Address').fill(address);
  for (const [position, name] of tenants.entries()) await unit.getByLabel(`Tenant ${position + 1}`).fill(name);
}

async function saveUnits(page: Page, count: number) {
  await page.getByRole('button', { name: 'Save units' }).click();
  await expect(page.locator('.units-state')).toHaveText(`Saved ${count} unit${count === 1 ? '' : 's'}. Uploads are matched against them.`);
}

const uploadState = (page: Page) => page.locator('.upload-state');
const storedUnits = (page: Page) => page.evaluate(() => sessionStorage.getItem('docket-units'));

test('the units form renders whole on first load and after a reload with saved units', async ({ page }) => {
  await openDocket(page);
  await expect(page.locator('.units .privacy')).toHaveText(/^Your units stay in this tab until you close it/);
  const unit = page.getByRole('group', { name: 'UNIT-9001' });
  for (const name of ['Address', 'Tenant 1', 'Tenant 2', 'Tenant 3']) await expect(unit.getByLabel(name)).toBeVisible();
  await fillUnit(page, 0, '12 Elm Street Apt 4', ['Jane Roe', 'Sam Roe']);
  await saveUnits(page, 1);
  await page.reload();
  await expect(unit.getByLabel('Tenant 1')).toHaveValue('Jane Roe');
  await expect(unit.getByLabel('Tenant 2')).toHaveValue('Sam Roe');
  await expect(unit.getByLabel('Tenant 3')).toHaveValue('');
  await saveUnits(page, 1);
  await expect(page.locator('.units-saved li')).toHaveText(['UNIT-9001 · 12 Elm Street Apt 4 · Jane Roe, Sam Roe']);
});

test('two tabs with different units: each upload matches the units of the tab that sent it', async ({ browser }) => {
  const context = await browser.newContext();
  const [first, second] = [await context.newPage(), await context.newPage()];
  await openDocket(first);
  await fillUnit(first, 0, '12 Elm Street Apt 4', ['Jane Roe']);
  await saveUnits(first, 1);
  // The second tab shares the sandbox, and saves units the lease does not name.
  await openDocket(second);
  await fillUnit(second, 0, '9 Oak Avenue Apt 2', ['Sam Poe']);
  await saveUnits(second, 1);
  await upload(first);
  await expect(uploadState(first)).toHaveText(HELD, { timeout: 60_000 });
  await expect(first.locator('.candidates li').first()).toContainText('UNIT-9001');

  // A new sandbox, whose first save is revision 1 again: the first tab still sends its own.
  await second.getByRole('button', { name: 'Delete now' }).click();
  await expect(second.getByRole('status').first()).toHaveText(DELETED, { timeout: 60_000 });
  await fillUnit(second, 0, '9 Oak Avenue Apt 2', ['Sam Poe']);
  await saveUnits(second, 1);
  await upload(first);
  await expect(uploadState(first)).toHaveText(HELD, { timeout: 60_000 });
  await expect(first.locator('.candidates li').first()).toContainText('UNIT-9001');
  await context.close();
});

test('R1: an upload finds no unit, then is read again and held with your unit first', async ({ page }) => {
  await openDocket(page);
  await upload(page);
  await expect(uploadState(page)).toHaveText(NO_UNITS, { timeout: 60_000 });
  await expect(page.getByText('No unit was found, so a person looks at it.')).toBeVisible();
  const again = page.getByRole('button', { name: 'Read again with your units' });
  await expect(again).toBeHidden();

  await fillUnit(page, 0, '12 Elm Street Apt 4', ['Jane Roe']);
  await page.getByRole('button', { name: 'Add a unit' }).click();
  await fillUnit(page, 1, '9 Oak Avenue Apt 2', ['Sam Poe']);
  await saveUnits(page, 2);
  await again.click();
  await expect(uploadState(page)).toHaveText(HELD, { timeout: 60_000 });
  await expect(page.getByTestId('document-status')).toHaveText('Status: needs_review');
  const first = page.locator('.candidates li').first();
  await expect(first).toContainText('UNIT-9001');
  await expect(first).toContainText('strong evidence');
  await expect(first).toContainText("Rules' top pick");
  await expect(page.locator('.candidates li')).toHaveCount(1);
  await expect(page.getByRole('navigation', { name: 'Review queue' }).getByRole('link')).toHaveCount(2);
  // Nothing asked the visitor to delete anything to get here.
  await expect(page.locator('.message')).not.toContainText('Delete now');
  await page.screenshot({ path: test.info().outputPath('units-held.png'), fullPage: true });
});

test('R6: units stay in this tab alone, come back after Start fresh, and go with Delete now', async ({ browser }) => {
  const context = await browser.newContext();
  const page = await context.newPage();
  await openDocket(page);
  await fillUnit(page, 0, '12 Elm Street Apt 4', ['Jane Roe']);
  await saveUnits(page, 1);
  expect(await storedUnits(page)).toContain('12 Elm Street Apt 4');
  expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([]);
  await expect(page.locator('.sandbox-line')).toContainText('your units stay in this tab');

  // Another tab of the same browser shares the cookie but not the tab's units.
  const other = await context.newPage();
  await openDocket(other);
  expect(await storedUnits(other)).toBeNull();
  await expect(other.locator('.units-saved li')).toHaveCount(0);
  await expect(other.locator('.sandbox-line')).not.toContainText('your units');
  await other.close();

  // The sandbox's last minutes, as the server answers them: the upload is refused and Start
  // fresh is offered. Everything after that answer is the real stack.
  let refused = false;
  await page.route('**/sandbox/documents', route => {
    if (route.request().method() !== 'POST' || refused) return route.fallback();
    refused = true;
    return route.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ detail: ENDING, code: 'sandbox_ending' }) });
  });
  const [before] = await context.cookies();
  await upload(page);
  await expect(uploadState(page)).toHaveText(ENDING);
  await page.getByRole('button', { name: 'Start fresh' }).click();
  await expect(uploadState(page)).toHaveText(HELD, { timeout: 60_000 });
  const [after] = await context.cookies();
  expect(after.value).not.toBe(before.value);
  // Held with UNIT-9001 first: the new sandbox matched against the units the tab sent it.
  await expect(page.locator('.candidates li').first()).toContainText('UNIT-9001');
  expect(await storedUnits(page)).toContain('12 Elm Street Apt 4');
  await expect(page.locator('.units-saved li')).toHaveText(['UNIT-9001 · 12 Elm Street Apt 4 · Jane Roe']);

  await page.getByRole('button', { name: 'Delete now' }).click();
  await expect(page.getByRole('status').first()).toHaveText(DELETED, { timeout: 60_000 });
  expect(await storedUnits(page)).toBeNull();
  await expect(page.locator('.units-saved li')).toHaveCount(0);
  await expect(page.getByRole('group', { name: 'UNIT-9001' }).getByLabel('Address')).toHaveValue('');
  await page.reload();
  await expect(page.getByRole('heading', { name: 'Your units' })).toBeVisible();
  expect(await storedUnits(page)).toBeNull();
  await expect(page.locator('.units-saved li')).toHaveCount(0);
  await context.close();
});

test('from an upload\'s click until its units check answers, neither a save nor Delete now can run', async ({ page }) => {
  await openDocket(page);
  await fillUnit(page, 0, '12 Elm Street Apt 4', ['Jane Roe']);
  await saveUnits(page, 1);
  // A marker that is not this sandbox's, so the upload sends the tab's units again after the check.
  await page.evaluate(() => sessionStorage.setItem('docket-units-marker', 'not-the-last-save'));
  const sent: string[] = [];
  page.on('request', request => {
    if (request.method() === 'PUT' && request.url().endsWith('/sandbox/units')) sent.push(`units ${request.postData()}`);
    if (request.method() === 'POST' && request.url().endsWith('/sandbox/documents')) sent.push('upload');
  });
  // The specs before this one spend the stack's 5 uploads an hour from this address, and every
  // context shares it. The race is in the page, before the upload's answer, so the stack is
  // answered for it the way R6 is: the units check and both saves still go to the real stack.
  await page.route('**/sandbox/documents', route => route.request().method() === 'POST'
    ? route.fulfill({ status: 409, contentType: 'application/json', body: JSON.stringify({ detail: ENDING, code: 'sandbox_ending' }) })
    : route.fallback());
  let release = () => {};
  const held = new Promise<void>(resolve => { release = resolve; });
  let checking = () => {};
  const checked = new Promise<void>(resolve => { checking = resolve; });
  await page.route('**/sandbox/units', async route => {
    if (route.request().method() !== 'GET') return route.fallback();
    checking();
    await held;
    return route.fallback();
  });
  // The page reads the file before it reads the units, so the file read is held open first.
  await page.evaluate(() => {
    const read = Blob.prototype.arrayBuffer;
    Blob.prototype.arrayBuffer = function (this: Blob) {
      return new Promise<ArrayBuffer>(resolve => {
        (window as unknown as { releaseRead: () => void }).releaseRead = () => resolve(read.call(this));
      });
    };
  });
  const unit = page.getByRole('group', { name: 'UNIT-9001' });
  const formAndDeleteAreDisabled = async () => {
    await expect(page.getByRole('button', { name: 'Save units' })).toBeDisabled();
    await expect(unit.getByLabel('Address')).toBeDisabled();
    await expect(page.getByRole('button', { name: 'Add a unit' })).toBeDisabled();
    await expect(page.getByRole('button', { name: 'Delete now' })).toBeDisabled();
  };
  await upload(page);
  await page.waitForFunction(() => 'releaseRead' in window);
  await formAndDeleteAreDisabled();
  await page.evaluate(() => (window as unknown as { releaseRead: () => void }).releaseRead());
  await checked;
  await formAndDeleteAreDisabled();
  release();
  await expect(uploadState(page)).toHaveText(ENDING, { timeout: 60_000 });
  await expect(page.getByRole('button', { name: 'Delete now' })).toBeEnabled();

  // The newer units, saved after the check, are the last ones the sandbox took.
  await unit.getByLabel('Address').fill('9 Oak Avenue Apt 2');
  await unit.getByLabel('Tenant 1').fill('Sam Poe');
  // The status line still holds the first save's text, so it cannot say this save is done.
  const secondSave = page.waitForResponse(response =>
    response.request().method() === 'PUT' && response.url().endsWith('/sandbox/units'));
  await saveUnits(page, 1);
  expect((await secondSave).ok()).toBe(true);
  await expect.poll(() => storedUnits(page)).toContain('9 Oak Avenue Apt 2');
  expect(sent).toHaveLength(3);
  expect(sent[0]).toContain('12 Elm Street Apt 4');
  expect(sent[1]).toBe('upload');
  expect(sent[2]).toContain('9 Oak Avenue Apt 2');
});

test('R7: unit text that looks like markup shows as text', async ({ page }) => {
  await openDocket(page);
  const address = '<img src=x onerror="window.__ranUnit=1">';
  const tenant = '<script>window.__ranUnit=1</script>';
  await fillUnit(page, 0, address, [tenant]);
  await saveUnits(page, 1);
  await expect(page.locator('.units-saved li')).toHaveText([`UNIT-9001 · ${address} · ${tenant}`]);
  await page.reload();
  await expect(page.getByRole('group', { name: 'UNIT-9001' }).getByLabel('Address')).toHaveValue(address);
  await expect(page.locator('.units-saved li')).toHaveText([`UNIT-9001 · ${address} · ${tenant}`]);
  expect(await page.locator('.units img, .units script').count()).toBe(0);
  expect(await page.evaluate(() => (window as unknown as { __ranUnit?: unknown }).__ranUnit)).toBeUndefined();
});
