// Plays back recorded vendor bills from bills.json. Nothing here reads or checks a bill: every
// value comes from docket/invoices/front_demo.py, which tests/test_invoice_front_demo.py keeps
// in step with what the reader and the controls decide.

const PDFJS = '/home/pdfjs/pdf.min.mjs';
const PDFJS_WORKER = '/home/pdfjs/pdf.worker.min.mjs';
// Canvas pixels per CSS pixel of a page drawn at its widest, so text stays sharp on phones
// and high-density screens without drawing again on resize.
const RENDER_SCALE = 2;
// Boxes sit this many PDF points outside the words they mark, so the outline does not cover
// the first and last glyph.
const BOX_PAD = 1.5;

const LEVELS = { checked: 'Checked', read: 'Read', suggested: 'Suggested', not_found: 'Not found' };
const FIELDS = {
  vendor_name: 'Vendor',
  tax_id: 'Tax ID',
  remit_to: 'Remit-to address',
  invoice_number: 'Invoice number',
  invoice_date: 'Invoice date',
  due_date: 'Due date',
  po_number: 'PO number',
  currency: 'Currency',
  subtotal: 'Subtotal',
  tax: 'Tax',
  shipping: 'Shipping',
  total: 'Total',
  bank_account: 'Bank account',
};
const LINE_COLUMNS = ['description', 'quantity', 'unit_price', 'amount'];
const CHECK_STATUS = { pass: 'Passed', fail: 'Failed', 'not run': 'Not run' };
const SETS = {
  'seed-23': 'A generated test bill from seed 23.',
  wild: 'Printed to PDF by Chrome, not by Docket’s own generator.',
};

const el = (tag, attrs = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === 'class') node.className = value;
    else node.setAttribute(key, value);
  }
  node.append(...children.filter(child => child !== null && child !== undefined));
  return node;
};
const capital = text => text.charAt(0).toUpperCase() + text.slice(1);

let pdfjs = null;
function loadPdfjs() {
  pdfjs ??= import(PDFJS).then(lib => {
    lib.GlobalWorkerOptions.workerSrc = PDFJS_WORKER;
    return lib;
  });
  return pdfjs;
}

function levelTag(level) {
  return el('span', { class: `level ${level}` }, LEVELS[level] ?? level);
}

function fieldRows(doc) {
  return Object.entries(FIELDS).map(([name, label]) => {
    const found = doc.fields[name];
    const key = `field-${name}`;
    const value = found.value ?? '';
    const attrs = found.box ? { 'data-key': key, tabindex: '0' } : {};
    return el('tr', attrs,
      el('th', { scope: 'row' }, label),
      el('td', { class: 'value' }, value || el('span', { class: 'none' }, 'none')),
      el('td', {}, levelTag(found.level), el('span', { class: 'rule' }, found.rule)),
    );
  });
}

function lineRows(doc) {
  return doc.lines.map((line, index) => el('tr', {},
    ...LINE_COLUMNS.map(column => {
      const found = line[column];
      const attrs = { class: `cell ${found.level}`, title: `${LEVELS[found.level]}: ${found.rule}` };
      if (found.box) Object.assign(attrs, { 'data-key': `line-${index}-${column}`, tabindex: '0' });
      return el('td', attrs, found.value ?? '', el('span', { class: 'visually-hidden' }, ` (${LEVELS[found.level]})`));
    }),
  ));
}

const FLAG_WORDS = {
  line_not_on_po: 'Not on the PO',
  price_variance: 'Price over the limit',
  qty_exceeds_received: 'More than arrived',
};

function matchRows(doc) {
  return doc.match.map(row => {
    const flagged = row.flagged.length > 0;
    const difference = row.variance === null
      ? '—'
      : `${row.variance}, ${row.excess} over on the line`;
    return el('tr', { class: flagged ? 'over' : '' },
      el('td', {}, String(row.line)),
      el('td', {}, row.po_line === null ? 'none' : `${row.po_line}: ${row.po_description ?? ''}`),
      el('td', {}, `${row.quantity ?? '?'} / ${row.open_to_bill ?? '?'}`),
      el('td', {}, `${row.unit_price ?? '?'} / ${row.po_unit_price ?? '?'}`),
      el('td', {}, difference, ...row.flagged.map(code => el('strong', { class: 'flag' }, FLAG_WORDS[code] ?? code))),
    );
  });
}

function verdict(doc, count) {
  const d = doc.decision;
  const where = el('p', { class: 'source' }, SETS[doc.set] ?? '');
  if (d.post) {
    return [
      el('div', { class: 'outcome filed' },
        el('strong', {}, 'Posted: sent to the ERP'),
        el('p', {}, `All ${count} checks passed. Vendor ${doc.vendor.id}, matched to ${doc.vendor.po}.`)),
      where,
    ];
  }
  return [
    el('div', { class: 'outcome held' },
      el('strong', {}, `Needs a person: ${d.reason_words}`),
      el('p', {}, capital(d.detail))),
    where,
  ];
}

function checks(doc) {
  return doc.controls.map(control => el('li', { class: control.status.replace(' ', '-') },
    el('span', { class: 'check-name' }, capital(control.name)),
    el('span', { class: 'check-status' }, CHECK_STATUS[control.status] ?? control.status),
    control.detail ? el('span', { class: 'check-detail' }, control.detail) : null,
  ));
}

function boxesFor(doc) {
  const boxes = [];
  for (const [name, found] of Object.entries(doc.fields)) {
    if (found.box && FIELDS[name]) boxes.push({ key: `field-${name}`, page: found.page, box: found.box });
  }
  doc.lines.forEach((line, index) => {
    for (const column of LINE_COLUMNS) {
      const found = line[column];
      if (found.box) boxes.push({ key: `line-${index}-${column}`, page: found.page, box: found.box });
    }
  });
  return boxes;
}

function setup(data) {
  const docs = new Map(data.documents.map(doc => [doc.id, doc]));
  const tabs = [...document.querySelectorAll('[data-bill]')];
  const panel = document.querySelector('[data-bill-run]');
  const pages = panel.querySelector('[data-bill-pages]');
  const pdfNote = panel.querySelector('[data-bill-pdf-note]');
  const limits = panel.querySelector('[data-bill-limits]');
  let drawing = 0;
  let task = null;

  const p = data.policy;
  limits.textContent = `Limits: each unit price within ${p.price_tolerance_percent}% of the PO's, and at most ${p.price_line_excess} more on a line than at the PO price. Each quantity at most what is open to bill: received, less what was already billed.`;

  async function drawPdf(doc) {
    const turn = ++drawing;
    if (task) task.destroy();
    task = null;
    pages.replaceChildren();
    pdfNote.hidden = true;
    try {
      const lib = await loadPdfjs();
      if (turn !== drawing) return;
      task = lib.getDocument({ url: doc.pdf, useWasm: false, enableXfa: false });
      const pdf = await task.promise;
      const boxes = boxesFor(doc);
      for (let number = 1; number <= pdf.numPages; number++) {
        const page = await pdf.getPage(number);
        if (turn !== drawing) return;
        const base = page.getViewport({ scale: 1 });
        const viewport = page.getViewport({ scale: RENDER_SCALE });
        const canvas = el('canvas', { 'aria-hidden': 'true' });
        canvas.width = Math.ceil(viewport.width);
        canvas.height = Math.ceil(viewport.height);
        const sheet = el('div', { class: 'bill-page', role: 'img', 'aria-label': `Page ${number} of ${doc.file}` }, canvas);
        sheet.style.aspectRatio = `${base.width} / ${base.height}`;
        for (const item of boxes.filter(b => b.page === number)) {
          const [x0, y0, x1, y1] = item.box;
          const [ax, ay] = base.convertToViewportPoint(x0 - BOX_PAD, y0 - BOX_PAD);
          const [bx, by] = base.convertToViewportPoint(x1 + BOX_PAD, y1 + BOX_PAD);
          const mark = el('span', { class: 'box', 'data-key': item.key, 'aria-hidden': 'true' });
          Object.assign(mark.style, {
            left: `${(Math.min(ax, bx) / base.width) * 100}%`,
            top: `${(Math.min(ay, by) / base.height) * 100}%`,
            width: `${(Math.abs(bx - ax) / base.width) * 100}%`,
            height: `${(Math.abs(by - ay) / base.height) * 100}%`,
          });
          sheet.append(mark);
        }
        pages.append(sheet);
        await page.render({ canvas, viewport }).promise;
        if (turn !== drawing) return;
      }
      pages.dataset.rendered = doc.id;
    } catch (error) {
      if (turn !== drawing || error?.name === 'RenderingCancelledException') return;
      pdfNote.textContent = 'The PDF did not load here. The values Docket read are still listed.';
      pdfNote.hidden = false;
    }
  }

  function show(id) {
    const doc = docs.get(id);
    panel.querySelector('[data-bill-file]').textContent = doc.file;
    panel.querySelector('[data-bill-verdict]').replaceChildren(...verdict(doc, data.checks));
    panel.querySelector('[data-bill-fields] tbody').replaceChildren(...fieldRows(doc));
    panel.querySelector('[data-bill-lines] tbody').replaceChildren(...lineRows(doc));
    const match = panel.querySelector('[data-bill-match]');
    match.querySelector('tbody').replaceChildren(...matchRows(doc));
    match.hidden = doc.match.length === 0;
    panel.querySelector('[data-bill-no-match]').hidden = doc.match.length > 0;
    panel.querySelector('[data-bill-checks]').replaceChildren(...checks(doc));
    const payload = panel.querySelector('[data-bill-payload]');
    const note = panel.querySelector('[data-bill-payload-note]');
    if (doc.bill) {
      note.textContent = 'The bill Docket would send to the ERP, as JSON. Amounts are decimal strings, so no cent is lost to rounding.';
      payload.textContent = JSON.stringify(doc.bill, null, 2);
      payload.hidden = false;
    } else {
      note.textContent = 'Nothing is sent. A held bill stays in Docket until a person approves, corrects or rejects it.';
      payload.textContent = '';
      payload.hidden = true;
    }
    pages.dataset.rendered = '';
    drawPdf(doc);
  }

  function light(key, on) {
    for (const node of panel.querySelectorAll(`[data-key="${key}"]`)) node.classList.toggle('lit', on);
  }
  for (const [enter, leave] of [['mouseover', 'mouseout'], ['focusin', 'focusout']]) {
    panel.addEventListener(enter, event => {
      const key = event.target.closest?.('[data-key]')?.dataset.key;
      if (key) light(key, true);
    });
    panel.addEventListener(leave, event => {
      const key = event.target.closest?.('[data-key]')?.dataset.key;
      if (key) light(key, false);
    });
  }

  function select(tab) {
    for (const other of tabs) {
      const on = other === tab;
      other.setAttribute('aria-selected', String(on));
      other.tabIndex = on ? 0 : -1;
    }
    panel.setAttribute('aria-labelledby', tab.id);
    show(tab.dataset.bill);
  }
  for (const tab of tabs) {
    tab.addEventListener('click', () => select(tab));
    tab.addEventListener('keydown', event => {
      const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
      if (!step) return;
      event.preventDefault();
      const next = tabs[(tabs.indexOf(tab) + step + tabs.length) % tabs.length];
      next.focus();
      select(next);
    });
  }
  select(tabs.find(tab => tab.getAttribute('aria-selected') === 'true') ?? tabs[0]);
}

function fillFacts(data) {
  for (const node of document.querySelectorAll('[data-bill-fact]')) {
    const value = node.dataset.billFact.split('.').reduce((at, key) => at?.[key], data);
    if (value !== undefined) node.textContent = String(value);
  }
}

fetch('/home/bills.json', { cache: 'no-cache' })
  .then(response => {
    if (!response.ok) throw new Error(`bills.json: ${response.status}`);
    return response.json();
  })
  .then(data => {
    fillFacts(data);
    setup(data);
  })
  .catch(() => {
    document.querySelector('[data-bills-error]').hidden = false;
  });
