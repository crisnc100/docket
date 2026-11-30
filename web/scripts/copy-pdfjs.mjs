// The front page loads PDF.js from its own origin, so the pinned pdfjs-dist build is copied
// into dist/home/pdfjs after vite build (which empties dist first). It is copied rather than
// committed, so the version in package-lock.json is the only one there is.
import { copyFileSync, mkdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const web = join(dirname(fileURLToPath(import.meta.url)), '..');
const source = join(web, 'node_modules', 'pdfjs-dist');
const target = join(web, 'dist', 'home', 'pdfjs');
mkdirSync(target, { recursive: true });
for (const [from, to] of [
  ['build/pdf.min.mjs', 'pdf.min.mjs'],
  ['build/pdf.worker.min.mjs', 'pdf.worker.min.mjs'],
  ['LICENSE', 'LICENSE.txt'],
]) {
  copyFileSync(join(source, from), join(target, to));
}
