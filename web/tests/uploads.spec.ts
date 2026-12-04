import { test, expect, type Frame, type Page, type Request } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

// Uploads on the beta stack (plan PR 2, U7 and U10, and the page's half of U9). The files come
// from tests/browser/test_upload_browser.py, mounted at DOCKET_UPLOAD_FILES.
const FILES = process.env.DOCKET_UPLOAD_FILES || '/uploads';
const NOT_PDF = 'That file is not a PDF.';

async function openDocket(page: Page) {
  const uploads: Request[] = [];
  page.on('request', request => {
    if (request.method() === 'POST' && request.url().endsWith('/sandbox/documents')) uploads.push(request);
  });
  const response = await page.goto('/reviewer');
  expect(response!.status()).toBe(200);
  await expect(page.getByRole('navigation', { name: 'Review queue' })).toBeVisible();
  return uploads;
}

async function upload(page: Page, name: string, buffer: Buffer, mimeType = 'application/pdf') {
  await page.getByLabel('PDF file').setInputFiles({ name, mimeType, buffer });
  await page.getByRole('checkbox', { name: "This is a document I'm okay sharing" }).check();
  await page.getByRole('button', { name: 'Upload and read' }).click();
}

const panelState = (page: Page) => page.locator('.upload-state');

// Every frame but the page itself and the sample stage's preview, with the PDF viewer's own
// frames inside it. The preview is a server-made sample, never a visitor's file.
async function framesOutsideSamplePreview(page: Page) {
  const outside: string[] = [];
  for (const frame of page.frames()) {
    if (frame === page.mainFrame()) continue;
    let top: Frame = frame;
    while (top.parentFrame() !== page.mainFrame()) top = top.parentFrame()!;
    if (await (await top.frameElement()).getAttribute('title') !== 'Sample preview') outside.push(frame.url());
  }
  return outside;
}

test('U7: with the uploads switch off, the page offers no upload', async ({ page }) => {
  const uploads = await openDocket(page);
  await expect(page.getByRole('button', { name: 'Send this one' })).toBeEnabled();
  await expect(page.getByRole('heading', { name: 'Try your own PDF' })).toBeHidden();
  await expect(page.getByRole('button', { name: 'Upload and read' })).toBeHidden();
  expect(uploads).toEqual([]);
});

test('Upload and read stays off until the visitor ticks that the document is fine to share', async ({ page }) => {
  const uploads = await openDocket(page);
  await expect(page.locator('.upload-consent')).toContainText("This is your data. Only upload a document you're okay sharing.");
  await expect(page.locator('.upload-consent')).toContainText('Docket deletes your file within an hour');
  await expect(page.locator('.upload-consent')).toContainText("may be sent to Anthropic's AI model");
  const consent = page.getByRole('checkbox', { name: "This is a document I'm okay sharing" });
  const send = page.getByRole('button', { name: 'Upload and read' });
  await expect(consent).not.toBeChecked();
  await page.getByLabel('PDF file').setInputFiles({ name: 'w9.pdf', mimeType: 'application/pdf', buffer: readFileSync(join(FILES, 'irs-fw9-fillable-form.pdf')) });
  await expect(send).toBeDisabled();
  await consent.check();
  await expect(send).toBeEnabled();
  await consent.uncheck();
  await expect(send).toBeDisabled();
  // The click handler refuses too, even if the button is enabled by hand.
  await send.evaluate(node => { (node as HTMLButtonElement).disabled = false; });
  await send.click();
  await page.waitForTimeout(500);
  expect(uploads).toEqual([]);
  await consent.check();
  await page.reload();
  await expect(page.getByRole('checkbox', { name: "This is a document I'm okay sharing" })).not.toBeChecked();
  await page.waitForTimeout(500);
  expect(uploads).toEqual([]);
});

test('with sending turned off, the panel still shows the warning, the box and why nothing can be sent', async ({ page }) => {
  await page.route('**/sandbox/documents', route => route.request().method() === 'GET'
    ? route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ state: 'answers_off' }) })
    : route.fallback());
  const uploads = await openDocket(page);
  await expect(panelState(page)).toHaveText('Live answers are turned off right now.');
  await expect(page.locator('.upload-consent')).toContainText("Only upload a document you're okay sharing.");
  const consent = page.getByRole('checkbox', { name: "This is a document I'm okay sharing" });
  await consent.check();
  await expect(page.getByRole('button', { name: 'Upload and read' })).toBeDisabled();
  expect(uploads).toEqual([]);
});

test('U10: an HTML or SVG file, even named .pdf, is refused in the browser and never rendered', async ({ page }) => {
  const uploads = await openDocket(page);
  // The sample preview loads on its own, so it is in place before the uploads are tried.
  const samplePreview = page.locator('iframe[title="Sample preview"]');
  await expect(samplePreview).toHaveAttribute('src', /^blob:/);
  const shownBefore = await samplePreview.getAttribute('src');
  await page.evaluate(() => {
    window.addEventListener('message', event => { (window as unknown as { rendered: unknown }).rendered = event.data; });
  });
  const html = Buffer.from('<html><body><script>parent.postMessage("rendered", "*")</script></body></html>');
  const svg = Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" onload="parent.postMessage(\'rendered\', \'*\')"/>');
  await expect(page.getByRole('button', { name: 'Upload and read' })).toBeDisabled();
  await upload(page, 'lease.pdf', html);
  await expect(panelState(page)).toHaveText(NOT_PDF);
  await upload(page, 'scan.pdf', svg, 'image/svg+xml');
  await expect(panelState(page)).toHaveText(NOT_PDF);
  await page.waitForTimeout(500);
  expect(uploads).toEqual([]);
  // The exemption below covers only the one sample preview, still showing the same sample.
  await expect(samplePreview).toHaveCount(1);
  await expect(samplePreview).toHaveAttribute('src', shownBefore!);
  expect(await framesOutsideSamplePreview(page)).toEqual([]);
  await expect(page.locator('iframe:not([title="Sample preview"]), object, embed')).toHaveCount(0);
  expect(await page.evaluate(() => (window as unknown as { rendered?: unknown }).rendered)).toBeUndefined();
});

test('an upload is read and held, shows what was read under its own name, and sends no name', async ({ page }) => {
  const uploads = await openDocket(page);
  const name = 'irs-fw9-fillable-form.pdf';
  const bytes = readFileSync(join(FILES, name));
  await upload(page, name, bytes);
  await expect(panelState(page)).toHaveText('Read. You have no units of your own yet, so it is waiting for review in the queue.', { timeout: 60_000 });
  await expect(page.getByRole('heading', { name, level: 2 })).toBeVisible();
  await expect(page.getByText(/^Read 6 pages and [\d,]+ characters$/)).toBeVisible();
  await expect(page.locator('.scan-hint')).toHaveCount(0);
  await expect(page.getByText('No unit was found, so a person looks at it.')).toBeVisible();
  await expect(page.locator('iframe[title="PDF preview"]')).toHaveAttribute('src', /^blob:/);
  await expect(page.getByRole('navigation', { name: 'Review queue' }).getByRole('link', { name: new RegExp(name) })).toBeVisible();
  // The page's half of "the server never sees the file name": nothing in the request names it.
  expect(uploads).toHaveLength(1);
  const [sent] = uploads;
  expect(sent.postDataBuffer()!.equals(bytes)).toBe(true);
  expect(JSON.stringify(await sent.allHeaders())).not.toContain('fw9');
  expect(sent.url()).not.toContain('fw9');
  await expect(page.getByRole('link', { name: 'how Anthropic handles it' })).toHaveAttribute('href', 'https://privacy.claude.com/en/articles/7996866');
  await page.screenshot({ path: test.info().outputPath('upload-read.png'), fullPage: true });
});

test('a busy answer turns sending off until the page checks again', async ({ page }) => {
  await openDocket(page);
  await page.route('**/sandbox/documents', route => route.request().method() === 'POST'
    ? route.fulfill({ status: 503, contentType: 'application/json', body: JSON.stringify({ detail: 'Busy. Try again in a minute.' }) })
    : route.fallback());
  await upload(page, 'irs-fw9-fillable-form.pdf', readFileSync(join(FILES, 'irs-fw9-fillable-form.pdf')));
  await expect(panelState(page)).toHaveText('Busy. Try again in a minute.');
  const send = page.getByRole('button', { name: 'Upload and read' });
  await expect(send).toBeDisabled();
  await page.unroute('**/sandbox/documents');
  await page.getByRole('button', { name: 'Refresh queue' }).click();
  await expect(send).toBeEnabled();
});

test('a scan gets the no-text hint and a crafted file is refused at the parser limits', async ({ page }) => {
  await openDocket(page);
  await upload(page, 'scan.pdf', readFileSync(join(FILES, 'nara-jfk-104-10003-10041-scan.pdf')));
  await expect(panelState(page)).toHaveText(/waiting for review/, { timeout: 60_000 });
  await expect(page.getByText(/^Read 1 page and 0 characters$/)).toBeVisible();
  await expect(page.locator('.scan-hint')).toHaveText(/may be a scan/);

  await upload(page, 'bomb.pdf', readFileSync(join(FILES, 'flate-bomb-chained-2gib.pdf')));
  const stopped = 'Docket could not read this PDF. The file is damaged, or it would take too much work to read. Try saving it as a new PDF and uploading that one.';
  await expect(panelState(page)).toHaveText(stopped, { timeout: 60_000 });
  await expect(page.getByText('Not read', { exact: true })).toBeVisible();
  await expect(page.getByText('Reason: parse_limit')).toBeVisible();
});
