# PDF.js on Docket's pages (settled in PR 3, for PR 5)

Version: `pdfjs-dist` 6.5.438 (published 2026-11-01), pinned exactly in `web/package.json`.
`npm run build` copies `build/pdf.min.mjs`, `build/pdf.worker.min.mjs` and the licence into
`web/dist/home/pdfjs/` (`web/scripts/copy-pdfjs.mjs`), so the files are served from Docket's
own origin and no CDN is involved. They are copied at build time rather than committed, so
`package-lock.json` holds the only version there is, and the secret scan never reads a minified
bundle.

## Does it run under the front page's policy?

Yes. The front page's policy is `default-src 'self'; object-src 'none'; base-uri 'none';
frame-ancestors 'none'` (`HOME_HEADERS`, `docket/api.py`). Checked on 2026-11-30 by serving
`web/dist/home` through `serve_home` itself, so the real headers applied, and loading it in
Playwright's Chromium 158 (`web/tests/vendor-bills.spec.ts`). All four recorded bills render,
including the 75 KB Chrome-printed one with embedded subset fonts, and the console shows no
policy violation. To show the check can fail, a probe injected an inline script into the same
page: the console reported the violation and the listener caught it.

What makes it work:
- `pdf.min.mjs` is loaded with `import()` from `/home/pdfjs/`, which `'self'` allows.
- The worker is a same-origin module worker (`GlobalWorkerOptions.workerSrc =
  '/home/pdfjs/pdf.worker.min.mjs'`). With no `worker-src`, the policy falls back to
  `default-src 'self'`. PDF.js only wraps the worker in a `blob:` URL when it is cross-origin,
  so no `blob:` source is needed.
- The worker response carries the same `HOME_HEADERS`, so the worker's own policy is
  `default-src 'self'`. Its fetch of the PDF is same-origin.
- The server sends `.mjs` as `text/javascript` (Python 3.12's `mimetypes`), which module
  scripts and workers need under `nosniff`.
- Embedded fonts are loaded with `new FontFace(name, bytes)`, which fetches nothing.
  Non-embedded standard fonts fall back to system fonts, since `standardFontDataUrl` is unset.
- The boxes are positioned through the CSSOM (`element.style`), which `style-src` does not
  block. Style attributes and inline `<style>` elements are never used.

**`isEvalSupported: false` no longer applies.** Version 6.5 has no `isEvalSupported` option:
the string does not appear in either bundle, and neither file contains `eval(` or
`new Function(`. The PostScript-function path that used `new Function` now compiles to
WebAssembly, with an interpreted JavaScript fallback. Compiling WebAssembly would need
`'wasm-unsafe-eval'`, so the page passes **`useWasm: false`**. That switch covers the
PostScript compiler, the JBIG2 and JPEG 2000 decoders and the ICC colour code, so no wasm
compile is ever attempted and nothing reports a violation. The cost: PDFs with JBIG2 or
JPEG 2000 images draw those images blank. The four bills played here have none.

## Bundle size

| File | Bytes | gzip -9 |
| --- | --- | --- |
| `pdf.min.mjs` | 474,284 | 136,151 |
| `pdf.worker.min.mjs` | 1,271,915 | 378,396 |
| Both | 1,746,199 | 514,547 |

`serve_home` sends files uncompressed. The front page loads PDF.js only after `bills.json`
arrives, so the property demo above it never waits on it.

`pdfjs-dist` has one optional dependency, `@napi-rs/canvas`, a native canvas for Node. `npm ci`
installs it in `web/node_modules` and the Docker build stages. It is never served.

## API changes from 4.x that PR 5 must follow

- `PageViewport.convertToViewportRectangle` is gone. Convert the two corners with
  `convertToViewportPoint(x, y)` (see `web/public/home/bills.js`).
- `page.render({ canvas, viewport })` takes the canvas. `canvasContext` is still accepted.

## The review page's policy (PR 5): the change, not made here

Today (`docket/review_access.py`, `reviewer_page`):

```
default-src 'none'; script-src 'nonce-{nonce}' blob:; style-src 'nonce-{nonce}' blob:;
font-src 'self'; connect-src 'self'; frame-src blob:; object-src 'none'; base-uri 'none';
frame-ancestors 'none'
```

The review app is fetched with the token and run as a `blob:` module (`web/login.html`). So:
- **Bundle PDF.js into the review app** (`import * as pdfjs from 'pdfjs-dist'` in
  `web/src/`). It then arrives inside the app's own blob, and `script-src` needs no change.
  A separate `import('/home/pdfjs/pdf.min.mjs')` would need `'self'` in `script-src`.
- **Add `worker-src 'self'`**, and point `workerSrc` at the absolute path
  `/home/pdfjs/pdf.worker.min.mjs`, not at `import.meta.url`, which is a `blob:` URL there.
  Without `worker-src`, a worker falls back to `script-src`, which has no `'self'`, so it is
  blocked.

The exact line:

```python
f"default-src 'none'; script-src 'nonce-{nonce}' blob:; worker-src 'self'; "
f"style-src 'nonce-{nonce}' blob:; font-src 'self'; connect-src 'self'; "
"frame-src blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
```

Also for PR 5:
- `getDocument` needs `httpHeaders: { Authorization: 'Bearer …' }`, or a `data` buffer the app
  has already fetched, because PDF routes need the token.
- `useWasm: false` as on the front page.
- `frame-src blob:` can go once the `<iframe>` preview is replaced.

Unverified: the review-page change has not been run. Two points are inferred from the policy
fallback rules, not tested: the `FontFace` loads under `font-src 'self'`, and the worker's
fetch of the PDF. The worker's fetch is governed by the worker response's own headers, which
are `HOME_HEADERS` (`default-src 'self'`) when it is served from `/home/`.
