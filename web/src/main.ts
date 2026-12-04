import './style.css';

type Candidate = {
  record_id: string;
  score: string;
  tier: string;
  signals: Record<string, number>;
};
type ReviewItem = {
  document_id: string;
  filename: string;
  sender: string;
  reason: string;
  score: string | null;
  tier: string;
  candidates: Candidate[];
  rules_top_record_id: string | null;
  suggested_record_id: string | null;
};
type Trace = {
  filename: string;
  sender: string;
  status: string;
  reason: string;
  record_id: string | null;
  score: string | null;
  events: { step: string; detail: unknown }[];
};

function element<K extends keyof HTMLElementTagNameMap>(tag: K, text?: string) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
}
function block<K extends keyof HTMLElementTagNameMap>(tag: K, className: string, ...children: (Node | string)[]) {
  const node = element(tag);
  node.className = className;
  node.append(...children);
  return node;
}
function unit(id: string) {
  return block('span', 'unit', id);
}
function button(text: string, action: () => void | Promise<void>, className = 'quiet') {
  const node = element('button', text);
  node.type = 'button';
  node.className = className;
  node.addEventListener('click', () => { void Promise.resolve().then(action).catch(showError); });
  return node;
}
// In the beta the page marks cookie access: the sandbox cookie goes with every request and no
// Authorization header is sent.
const cookieAccess = document.documentElement.dataset.access === 'cookie';
async function authorizedFetch(path: string, options?: RequestInit) {
  const headers = new Headers(options?.headers);
  if (!cookieAccess) {
    const token = sessionStorage.getItem('docket-review-token');
    if (!token) throw new Error('A reviewer token is required.');
    headers.set('Authorization', 'Bearer ' + token);
  }
  const response = await fetch(path, { ...options, headers, cache: 'no-store' });
  if (response.status === 401) {
    if (!cookieAccess) sessionStorage.removeItem('docket-review-token');
    window.location.reload();
    throw new Error('Reviewer access expired.');
  }
  return response;
}
async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await authorizedFetch(path, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({ detail: response.statusText }));
    throw new Error(typeof body.detail === 'string' ? body.detail : `Request failed (${response.status})`);
  }
  return response.json() as Promise<T>;
}
const app = document.querySelector<HTMLDivElement>('#app')!;
const header = element('header');
header.className = 'top';
const title = element('h1');
title.append(link('Docket', '/'));
header.append(title, element('span', 'Document review'));
const message = element('p');
message.className = 'message';
message.setAttribute('role', 'status');
const layout = element('main');
layout.className = 'desk';
const queue = element('nav');
queue.setAttribute('aria-label', 'Review queue');
const detail = element('section');
detail.setAttribute('aria-label', 'Document');
// Everything the region shows but the sample stage. The stage sits beside it and is only
// hidden while a document is open, so the sample shown and its token outlive that document.
const view = element('div');
detail.append(view);
const NO_COOKIES = 'Your sandbox needs a cookie to stay private to this browser, and this browser blocks cookies here. Allow cookies for this site and reload to send a sample.';

function cookiesWork() {
  if (!navigator.cookieEnabled) return false;
  const probe = 'docket_cookie_check=1';
  document.cookie = probe + '; Path=/; SameSite=Strict';
  const works = document.cookie.split('; ').includes(probe);
  document.cookie = 'docket_cookie_check=; Path=/; SameSite=Strict; Max-Age=0';
  return works;
}

// "Private to this browser · deleted in N minutes · Delete now". The server counts the
// seconds left; the page counts down from them between requests.
const sandboxLine = block('p', 'sample-note sandbox-line');
const deleteNow = button('Delete now', deleteSandbox, 'quiet small');
let sandboxEnds: number | undefined;
// Sending and Delete now never overlap, in this tab or another: a delete's answer spends the
// cookie, so a first send that finished during it would leave a sandbox this browser can no
// longer reach. Without the Web Locks API only this tab is covered.
let deleting = false;
let posting = false;
// From an upload's click until its units check answers. A save in that window would be
// overwritten by the older units the upload sends, and a Delete now would see the units it
// just deleted sent on to a new sandbox. Raised before the file is read, since the units are
// read only after that.
let checkingUnits = false;
function oneAtATime<T>(work: () => Promise<T>): Promise<T> {
  return 'locks' in navigator ? navigator.locks.request('docket-sandbox', () => work()) : work();
}
// Read by uploadPanel(), which runs while this module is still being evaluated.
const PRIVACY_NOTE = 'https://privacy.claude.com/en/articles/7996866';
let syncSample = () => {};
// The sample being read after a send. The region keeps showing it, with the reading state,
// instead of opening its document, until the result is in.
let readingSample: string | undefined;
// A sample whose result just came in: its document sharpens into place.
let arriving: string | undefined;
let showStage: (shown: boolean) => void = () => {};
let syncReading = () => {};
const moving = () => !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
let recheckSamples = () => {};
let syncUpload = () => {};
let recheckUploads = () => {};
let syncUnits = () => {};
let forgetUnits = () => {};
function syncControls() {
  deleteNow.disabled = deleting || posting || checkingUnits;
  syncSample();
  syncUpload();
  syncUnits();
}
// The visitor's units as typed. They are kept in this tab's sessionStorage, never in
// localStorage: they outlast a sandbox, so "Start fresh" can send them to the new one, but not
// the tab, and "Delete now" clears them. The server numbers them UNIT-9001 onwards, in order.
type UnitInput = { address: string; tenants: string[] };
const UNITS_KEY = 'docket-units';
// The server's marker for this tab's own last save, kept only beside saved units.
const MARKER_KEY = 'docket-units-marker';
const MAX_UNITS = 10;
// Read by unitsForm(), which runs while this module is still being evaluated.
const UNITS_NOTICE = 'Your units stay in this tab until you close it or press "Delete now", so a new sandbox can reuse them. Docket deletes its own copy within an hour. When a document matches them, they are sent with its text to Anthropic\'s AI model, which doesn\'t train on them and normally deletes them within 30 days. Only add names and addresses you\'re comfortable sending.';
// The server's limits, counted the same way: in characters after NFC, not UTF-16 units.
const MAX_ADDRESS = 100;
const MAX_TENANTS = 3;
const MAX_NAME = 60;
const characters = (value: string) => [...value.normalize('NFC')].length;
const unitId = (index: number) => `UNIT-${9001 + index}`;
function tabUnits(): UnitInput[] {
  let value: unknown;
  try {
    value = JSON.parse(sessionStorage.getItem(UNITS_KEY) || '[]');
  } catch {
    return [];
  }
  if (!Array.isArray(value)) return [];
  return value.filter((item): item is UnitInput =>
    typeof item?.address === 'string' && Array.isArray(item.tenants)
    && item.tenants.every((name: unknown) => typeof name === 'string')).slice(0, MAX_UNITS);
}
// Units kept without a save that succeeded get no marker, so the next upload saves them.
function keepTabUnits(units: UnitInput[], marker?: string) {
  if (units.length) sessionStorage.setItem(UNITS_KEY, JSON.stringify(units));
  else sessionStorage.removeItem(UNITS_KEY);
  if (units.length && marker) sessionStorage.setItem(MARKER_KEY, marker);
  else sessionStorage.removeItem(MARKER_KEY);
}
// A sandbox that is gone leaves nothing on the page. Opening no document moves generation on,
// so a document still loading never draws over the empty pane.
function clearSandboxView() {
  items = [];
  queueState = 'known';
  selected = undefined;
  history.replaceState(null, '', window.location.pathname);
  void openDocument();
}
function showSandbox() {
  const minutes = sandboxEnds === undefined ? 0 : Math.ceil((sandboxEnds - Date.now()) / 60_000);
  if (sandboxEnds !== undefined && minutes <= 0) {
    // Expired: the sweep deletes it, so the page shows what is left, which is nothing.
    sandboxEnds = undefined;
    clearSandboxView();
    void refresh().catch(showError);
  }
  if (sandboxEnds === undefined) {
    sandboxLine.replaceChildren('Private to this browser · starts with your first sample');
    return;
  }
  sandboxLine.replaceChildren(
    'Private to this browser · ', `deleted in ${minutes} minute${minutes === 1 ? '' : 's'}`,
    ...(tabUnits().length ? [' · your units stay in this tab'] : []), ' · ', deleteNow);
}
async function loadSandbox() {
  const { expires_in } = await request<{ expires_in: number | null }>('/sandbox');
  sandboxEnds = expires_in === null ? undefined : Date.now() + expires_in * 1000;
  showSandbox();
}
// Deletes the browser's sandbox, whichever tab started it, empties the page and returns the
// answer to show.
async function deleteSandboxNow() {
  deleting = true;
  syncControls();
  let response: Response;
  try {
    response = await oneAtATime(() => authorizedFetch('/sandbox', { method: 'DELETE' }));
  } finally {
    deleting = false;
    syncControls();
  }
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(typeof body.detail === 'string' ? body.detail : 'Delete now failed. Try again.');
  sandboxEnds = undefined;
  clearSandboxView();
  showSandbox();
  // The page is already empty, so a refresh that fails leaves the answer in place.
  void refresh().catch(() => {});
  return typeof body.detail === 'string' ? body.detail : 'Deleted.';
}
// "Delete now" also clears the units from this tab; "Start fresh" deletes the sandbox but keeps
// them, to send to the new one.
async function deleteSandbox() {
  try {
    message.textContent = await deleteSandboxNow();
  } finally {
    forgetUnits();
    showSandbox();
  }
}
if (cookieAccess) window.setInterval(showSandbox, 15_000);

if (cookieAccess) {
  const side = block('div', 'side', samplePanel(), uploadPanel(), queue);
  layout.append(side, detail);
} else {
  layout.append(queue, detail);
}
app.append(header, message, layout);
let items: ReviewItem[] = [];
// Until the queue has answered once, an empty list would wrongly say nothing is waiting. A later
// failed refresh keeps the last answer on show.
let queueState: 'unknown' | 'known' | 'failed' = 'unknown';
let selected: ReviewItem | undefined;
let generation = 0;
let busy = false;
let previewUrl: string | undefined;

function releasePreview() {
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = undefined;
}
window.addEventListener('pagehide', releasePreview);
// A visitor's upload is previewed from this tab's own copy, under the name they chose: the
// server never serves an upload back and never learns its name.
const uploads = new Map<string, { name: string; url: string }>();
window.addEventListener('pagehide', () => uploads.forEach(upload => URL.revokeObjectURL(upload.url)));

function showError(error: unknown) {
  message.textContent = error instanceof Error ? error.message : 'Request failed';
}
// Plain-language versions of the rules' review reasons; the raw reason is shown beside them.
const HELD_BECAUSE: Record<string, string> = {
  conflicting_records: 'The clues name more than one unit outright, so a person picks.',
  insufficient_corroboration: 'The clues are not strong enough to file without a person.',
  no_candidate_chosen: 'No unit was found, so a person looks at it.',
  category_unreadable: 'The model could not label the document, so a person looks at it.',
  input_too_large: 'Part of the document is too long to match safely, so a person looks at it.',
};
const CLUE_NAMES: Record<string, string> = {
  explicit_id: 'Unit number',
  address: 'Address',
  tenant_name: 'Tenant',
  building: 'Building code',
  filename_id: 'Unit number in file name',
};
const TIER_WORDS: Record<string, string> = {
  strong: 'strong evidence',
  medium: 'some evidence',
  none: 'weak evidence, below the medium line',
};
// Plain-language versions of failure reasons a visitor can cause in the beta.
const FAILED_BECAUSE: Record<string, string> = {
  budget_exceeded: "Live answers stopped before this document finished. Today's budget ran out, or live answers were turned off.",
};
// Plain-language versions of why the contained parser refused an upload.
const REJECTED_BECAUSE: Record<string, string> = {
  parse_limit: 'Docket could not read this PDF. The file is damaged, or it would take too much work to read. Try saving it as a new PDF and uploading that one.',
  too_many_pages: 'Docket reads PDFs of up to 20 pages. Upload the pages that matter as a shorter PDF.',
  encrypted: 'This PDF is password-protected. Print it to a new PDF and upload that one.',
};
// Below this many characters a page, the PDF likely has no text layer.
const SCAN_CHARACTERS_PER_PAGE = 200;
const SCAN_HINT = 'Little text per page: this may be a scan. Docket has no OCR, so it reads only the text a PDF carries.';
const short = (value: string | number) => Number(value).toFixed(3).replace(/0+$/, '').replace(/\.$/, '');

// The shortlist step records the conflict even when another hold reason wins (input too large,
// unreadable category). Older traces lack that step's flag, so the hold reason stands in.
function hasConflict(trace: Trace, heldReason: string) {
  const shortlist = trace.events.filter(event => event.step === 'shortlist').pop()?.detail;
  if (shortlist && typeof shortlist === 'object' && 'conflict' in shortlist) {
    return (shortlist as { conflict: unknown }).conflict === true;
  }
  return heldReason === 'conflicting_records';
}
function documentId() {
  const id = window.location.hash.slice(1);
  return /^[0-9a-f-]{36}$/i.test(id) ? id : undefined;
}
function renderQueue() {
  queue.replaceChildren(element('h2', 'Review queue'));
  const count = element('p', queueState === 'failed'
    ? 'The queue could not be loaded.'
    : `${items.length} awaiting review · oldest first`);
  count.className = 'count';
  queue.append(count);
  queue.append(button('Refresh queue', () => { recheckSamples(); recheckUploads(); return refresh(); }, 'quiet small'));
  // In the beta the sample stage fills the Document region, so the queue says when it is empty.
  if (cookieAccess && queueState === 'known' && !items.length) {
    queue.append(block('div', 'queue-empty', element('h3', 'Nothing waiting'),
      element('p', 'Documents held for review appear here.')));
  }
  for (const item of items) {
    const link = element('a');
    link.href = `#${item.document_id}`;
    link.className = 'queue-item';
    if (item.document_id === documentId()) link.setAttribute('aria-current', 'page');
    const name = uploads.get(item.document_id)?.name || item.filename;
    link.append(element('strong', name || 'Untitled document'), element('span', item.sender || 'Unknown sender'));
    queue.append(link);
  }
}
async function act(action: 'approve' | 'dismiss', value: string) {
  if (!selected || busy) return;
  const item = selected;
  busy = true;
  view.querySelectorAll('button, select, textarea').forEach(node => (node as HTMLButtonElement).disabled = true);
  message.textContent = 'Saving decision…';
  try {
    await request(`/review/${item.document_id}/${action}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(action === 'approve' ? { record_id: value } : { reason: value }),
    });
    for (let attempt = 0; attempt < 120; attempt++) {
      const trace = await request<Trace>(`/documents/${item.document_id}`);
      if (!['received', 'processing', 'needs_review'].includes(trace.status)) {
        message.textContent = `Document ${trace.status}.`;
        await refresh();
        return;
      }
      await new Promise(resolve => setTimeout(resolve, 500));
    }
    message.textContent = 'Decision accepted; filing is still in progress. Refresh to check its status.';
  } finally {
    busy = false;
    await openDocument();
  }
}
function outcome(trace: Trace, conflict: boolean) {
  if (trace.status === 'needs_review') {
    const held = block('div', 'outcome held',
      element('strong', 'Waiting for a person'),
      element('p', HELD_BECAUSE[trace.reason] || 'Docket could not file it on its own, so a person decides.'));
    if (conflict && trace.reason !== 'conflicting_records') held.append(element('p', HELD_BECAUSE.conflicting_records));
    held.append(block('p', 'code', `Hold reason: ${trace.reason}`));
    return held;
  }
  if (trace.status === 'filed') {
    return block('div', 'outcome filed',
      element('strong', 'Filed'),
      element('p', trace.reason === 'review_approved' ? 'Approved by a reviewer.' : 'Filed by the rules: the clues agreed and the score reached the filing line.'));
  }
  if (trace.status === 'received' || trace.status === 'processing') {
    const reading = block('div', 'outcome', element('p', 'Docket is reading this document.'));
    if (trace.reason) reading.append(block('p', 'code', `Reason: ${trace.reason}`));
    return reading;
  }
  if (trace.status === 'rejected' && REJECTED_BECAUSE[trace.reason]) {
    return block('div', 'outcome',
      element('strong', 'Not read'),
      element('p', REJECTED_BECAUSE[trace.reason]),
      block('p', 'code', `Reason: ${trace.reason}`));
  }
  const plain = trace.status === 'failed' ? FAILED_BECAUSE[trace.reason] : undefined;
  if (plain) {
    return block('div', 'outcome',
      element('strong', 'Not finished'),
      element('p', plain),
      block('p', 'code', `Reason: ${trace.reason}`));
  }
  return block('div', 'outcome',
    element('strong', trace.status === 'dismissed' ? 'Dismissed' : 'Reason'),
    element('p', trace.reason || 'Processing'));
}
function pickCard(heading: string, note: string, id: string | null, empty: string, action: string) {
  const card = element('article');
  card.append(element('h3', heading), block('p', 'pick', id ? unit(id) : empty));
  if (id) card.append(block('p', 'note', note));
  const approve = button(action, () => act('approve', id!));
  approve.disabled = busy || !id;
  card.append(approve);
  return card;
}
// What the contained parser read from an upload; samples record no page count.
function readFromUpload(trace: Trace) {
  const read = trace.events.filter(event => event.step === 'extract').pop()?.detail as { pages?: unknown; characters?: unknown } | undefined;
  return read && typeof read.pages === 'number' && typeof read.characters === 'number'
    ? { pages: read.pages, characters: read.characters }
    : undefined;
}
function pdfFrame(url: string, title: string) {
  const preview = element('iframe');
  preview.title = title;
  preview.src = url;
  const fileLink = element('a', 'Open PDF');
  fileLink.href = url;
  fileLink.target = '_blank';
  fileLink.rel = 'noopener';
  return [preview, fileLink] as const;
}
function renderDocument(item: ReviewItem | undefined, trace: Trace, pdfUrl?: string, name?: string) {
  showStage(false);
  view.replaceChildren();
  const head = block('div', 'doc-head', element('h2', name || item?.filename || trace.filename || 'Document'));
  const state = element('p', `Status: ${trace.status}`);
  state.dataset.testid = 'document-status';
  state.className = 'status' + (trace.status === 'needs_review' ? ' held' : trace.status === 'filed' ? ' filed' : '');
  head.append(state);
  const facts = block('div', 'facts');
  facts.append(element('p', `Sender: ${item?.sender || trace.sender || 'Unknown sender'}`));
  if (trace.record_id) facts.append(block('p', '', 'Record: ', unit(trace.record_id)));
  const read = readFromUpload(trace);
  if (read) {
    facts.append(element('p', `Read ${read.pages} page${read.pages === 1 ? '' : 's'} and ${read.characters.toLocaleString('en-US')} characters`));
    if (read.characters < SCAN_CHARACTERS_PER_PAGE * Math.max(read.pages, 1)) facts.append(block('p', 'scan-hint', SCAN_HINT));
  }
  head.append(facts);
  view.append(head);

  const paper = block('div', 'paper');
  if (pdfUrl) {
    paper.append(...pdfFrame(pdfUrl, 'PDF preview'));
  } else {
    paper.append(block('p', 'no-preview', 'PDF preview unavailable.'));
  }
  const conflict = trace.status === 'needs_review' && hasConflict(trace, item?.reason ?? trace.reason);
  const evidence = block('div', 'evidence', outcome(trace, conflict));
  view.append(block('div', 'sheet', paper, evidence));

  if (item && trace.status === 'needs_review') {
    evidence.append(element('h3', 'Candidates'));
    if (conflict && item.candidates.length) {
      evidence.append(block('p', 'list-note',
        'Every score here is set to 0 because the clues name more than one unit outright. The clues found are listed under each unit.'));
    }
    const candidates = element('ul');
    candidates.className = 'candidates';
    for (const candidate of item.candidates) {
      const row = element('li');
      const tags: string[] = [];
      if (candidate.record_id === item.rules_top_record_id) tags.push("Rules' top pick");
      if (candidate.record_id === item.suggested_record_id) tags.push('Model suggestion');
      row.append(
        unit(candidate.record_id),
        block('span', 'score', conflict
          ? 'Score 0, set by the conflict'
          : Number(candidate.score) === 0
            ? 'Score 0'
            : `Score ${short(candidate.score)} · ${TIER_WORDS[candidate.tier] || candidate.tier}`),
      );
      if (tags.length) row.append(block('span', 'tags', tags.join(' · ')));
      const found = Object.entries(candidate.signals).filter(([, value]) => value > 0);
      row.append(block('p', 'clues', found.length
        ? found.map(([signal, value]) => `${CLUE_NAMES[signal] || signal} ${value.toFixed(2)}`).join(' · ')
        : 'No clues'));
      candidates.append(row);
    }
    if (!item.candidates.length) candidates.append(block('li', 'none', 'No candidate units were found.'));
    evidence.append(candidates);

    const choices = element('div');
    choices.className = 'choices';
    choices.append(
      pickCard('Rules top candidate', conflict
        ? 'The rules list this unit first. Compare the candidates with the document.'
        : 'The rules list this unit first.',
        item.rules_top_record_id, 'No candidate', 'Approve rules top'),
      pickCard('Suggested', 'Suggested by the model. Nothing is filed unless you approve it.',
        item.suggested_record_id, 'No record suggested', 'Approve suggested'),
    );
    evidence.append(choices);

    const actions = block('div', 'actions');
    const pickLabel = element('label', 'Pick another candidate');
    const pick = element('select');
    pick.append(new Option('Choose a record', ''));
    item.candidates.forEach(candidate => pick.append(new Option(candidate.record_id, candidate.record_id)));
    pickLabel.append(pick);
    const approvePick = button('Approve selected', () => act('approve', pick.value));
    approvePick.disabled = true;
    pick.addEventListener('change', () => { approvePick.disabled = busy || !pick.value; });
    const dismissLabel = element('label', 'Dismiss reason');
    const reason = element('textarea');
    reason.rows = 2;
    dismissLabel.append(reason);
    const dismiss = button('Dismiss', () => act('dismiss', reason.value.trim()));
    dismiss.disabled = true;
    reason.addEventListener('input', () => { dismiss.disabled = busy || !reason.value.trim(); });
    actions.append(block('div', 'action', pickLabel, approvePick), block('div', 'action', dismissLabel, dismiss));
    evidence.append(actions);
  }
  const tracePanel = element('details');
  tracePanel.className = 'trace';
  tracePanel.append(element('summary', 'Document trace'), element('pre', JSON.stringify(trace, null, 2)));
  view.append(tracePanel);
}
async function openDocument() {
  const token = ++generation;
  const id = documentId();
  const arrive = id !== undefined && id === arriving && moving();
  arriving = undefined;
  renderQueue();
  if (!id || id === readingSample) {
    releasePreview();
    detail.classList.toggle('flat', !items.length);
    view.classList.remove('arrived');
    // Seen in the beta only when there is no sample stage; the queue says whether it is empty.
    const empty = cookieAccess
      ? ['No document open', 'Documents you send appear in the queue.']
      : ['Nothing waiting', 'Every held document has been settled. New ones appear in the queue; refresh to check.'];
    view.replaceChildren(block('div', 'pending',
      element('h2', items.length ? 'Select a document' : empty[0]!),
      element('p', items.length
        ? 'Open the oldest document in the queue, check the evidence, and choose where it belongs.'
        : empty[1]!)));
    showStage(true);
    return;
  }
  const item = items.find(item => item.document_id === id) || (selected?.document_id === id ? selected : undefined);
  const trace = await request<Trace>(`/documents/${id}`);
  if (token !== generation) return;
  const upload = uploads.get(id);
  if (upload) {
    releasePreview();
    selected = item;
    detail.classList.remove('flat');
    // A refused upload is not previewed, as the server previews no rejected sample.
    renderDocument(item, trace, trace.status === 'rejected' ? undefined : upload.url, upload.name);
    view.classList.toggle('arrived', arrive);
    return;
  }
  const response = await authorizedFetch(`/documents/${id}/file`);
  const blob = response.ok ? await response.blob() : undefined;
  if (token !== generation) return;
  releasePreview();
  if (blob) previewUrl = URL.createObjectURL(blob);
  selected = item;
  detail.classList.remove('flat');
  renderDocument(item, trace, previewUrl);
  view.classList.toggle('arrived', arrive);
}
// The region is drawn whatever the queue answers, so a failed queue never hides the sample.
async function refresh() {
  try {
    items = (await request<{ items: ReviewItem[] }>('/review')).items;
    queueState = 'known';
  } catch (error) {
    if (queueState !== 'known') queueState = 'failed';
    throw error;
  } finally {
    await openDocument();
  }
}
type SampleOptions = { state: 'ready' | 'off' | 'paused' | 'catching_up'; case_types: { value: string; label: string }[] };
const SAMPLE_STATES: Record<string, string> = {
  off: 'Live answers are turned off right now.',
  paused: 'Live answers are paused for today. Try again tomorrow.',
  catching_up: 'Docket is catching up. Try again in a few minutes.',
};
const OUTCOME_WORDS: Record<string, string> = {
  filed: 'The sample was filed by the rules.',
  needs_review: 'The sample is waiting for review in the queue.',
  rejected: 'The sample was rejected.',
};


// The beta's only way in for a document: the server makes a synthetic PDF of the chosen case
// type and shows it first, on a stage in the Document region. Sending hands back the preview's
// token, so what is filed is the file shown; the visitor never names a seed or a file.
function samplePanel() {
  const panel = block('section', 'sample');
  panel.setAttribute('aria-labelledby', 'sample-title');
  const title = element('h2', 'Try a sample');
  title.id = 'sample-title';
  const note = block('p', 'sample-note',
    'Docket makes a synthetic PDF of the kind you pick. Look it over, then send it to run it with live model answers.');
  const label = element('label', 'Kind of document');
  const kinds = element('select');
  kinds.disabled = true;
  label.append(kinds);
  const paper = block('div', 'paper sample-preview');
  paper.hidden = true;
  const send = element('button', 'Send this one');
  send.type = 'button';
  send.disabled = true;
  const another = element('button', 'Show another');
  another.type = 'button';
  another.className = 'quiet';
  another.disabled = true;
  const buttons = block('div', 'sample-buttons', send, another);
  const reading = block('p', 'reading-note', 'Reading…');
  const stageTitle = element('h2', 'Sample');
  const hint = block('p', 'stage-hint');
  const stage = block('div', 'stage', block('div', 'stage-head', stageTitle, hint), buttons, paper);
  stage.hidden = true;
  const state = block('p', 'sample-state');
  state.setAttribute('role', 'status');
  // While a document is open the stage is hidden; this brings it back.
  const back = element('button', 'Show the sample');
  back.type = 'button';
  back.className = 'quiet small';
  back.hidden = true;
  // Offered only when the sandbox is in its last minutes and refuses new samples.
  const fresh = element('button', 'Start fresh');
  fresh.type = 'button';
  fresh.className = 'quiet small';
  fresh.hidden = true;
  panel.append(title, note, label, state, back, fresh, sandboxLine);

  let ready = false;
  let listed = false;
  let inFlight = false;
  let token: string | undefined;
  let shownUrl: string | undefined;
  let showing = 0;
  // A preview writes nothing, so picking and "Show another" stay open while sending is off,
  // paused or catching up. They wait only while a send is out, so the file shown stays the
  // one being read.
  syncSample = () => {
    kinds.disabled = another.disabled = !listed || inFlight || deleting || posting;
    send.disabled = !ready || kinds.disabled || !token;
    fresh.disabled = inFlight || deleting || posting;
  };
  const settle = (canSend: boolean, text: string, offerFresh = false) => {
    ready = canSend;
    send.textContent = 'Send this one';
    state.textContent = text;
    fresh.hidden = !offerFresh;
    syncSample();
  };
  // Without the cookie, every sample would start a sandbox this browser could never open
  // again, so nothing is sent.
  if (!cookiesWork()) {
    label.hidden = buttons.hidden = sandboxLine.hidden = true;
    settle(false, NO_COOKIES);
    return panel;
  }
  detail.append(stage);
  let staged = false;
  const syncStage = () => {
    const visible = staged && listed;
    stage.hidden = !visible;
    view.hidden = visible;
    if (visible) detail.classList.remove('flat');
    back.hidden = staged || !listed;
    stage.classList.toggle('reading', readingSample !== undefined);
    stage.classList.toggle('scanning', readingSample !== undefined && moving());
    hint.textContent = readingSample === undefined ? 'Look it over, then send it.' : 'Docket is reading it.';
  };
  showStage = shown => { staged = shown; syncStage(); };
  syncReading = syncStage;
  // Draws the region even when no document is open, since nothing else may have drawn it yet.
  const openStage = () => {
    if (documentId()) history.pushState(null, '', window.location.pathname + window.location.search);
    void openDocument().catch(showError);
  };
  back.addEventListener('click', openStage);
  // A later pick wins over a preview still loading, so the file shown always matches the
  // token kept, and both match the kind selected.
  const showSample = async () => {
    const mine = ++showing;
    const kind = kinds.selectedOptions[0]?.label ?? '';
    token = undefined;
    syncSample();
    const response = await authorizedFetch(`/beta/samples/preview?case_type=${encodeURIComponent(kinds.value)}`);
    const blob = response.ok ? await response.blob() : undefined;
    if (mine !== showing) return;
    if (!blob) {
      const body = await response.json().catch(() => ({}));
      state.textContent = typeof body.detail === 'string' ? body.detail : 'The sample could not be shown. Try again.';
      return;
    }
    if (shownUrl) URL.revokeObjectURL(shownUrl);
    shownUrl = URL.createObjectURL(blob);
    const [frame, open] = pdfFrame(shownUrl, 'Sample preview');
    paper.replaceChildren(block('div', 'scan', frame, reading), open);
    stageTitle.textContent = kind ? `Sample · ${kind}` : 'Sample';
    paper.hidden = false;
    token = response.headers.get('X-Sample-Token') || undefined;
    syncSample();
  };
  const show = () => { void showSample().catch(() => { state.textContent = 'The sample could not be shown. Try again.'; }); };
  window.addEventListener('pagehide', () => { if (shownUrl) URL.revokeObjectURL(shownUrl); });
  kinds.addEventListener('change', () => { state.textContent = ''; openStage(); show(); });
  another.addEventListener('click', () => { if (!another.disabled) { state.textContent = ''; show(); } });

  void loadSandbox().catch(() => {});
  const loadOptions = () => request<SampleOptions>('/beta/samples').then(options => {
    if (!listed) {
      kinds.replaceChildren(...options.case_types.map(item => new Option(item.label, item.value)));
      listed = true;
      syncStage();
      show();
    }
    settle(options.state === 'ready', SAMPLE_STATES[options.state] || '');
  });
  void loadOptions().catch(() => {
    // With no list there is nothing to pick or send, so only the status line remains.
    label.hidden = buttons.hidden = true;
    settle(false, 'Samples could not be loaded. Reload the page to try again.');
  });
  // A refusal says to try again in a few minutes, so the page asks again by itself, and on
  // Refresh queue. The server still refuses a send until it is ready.
  recheckSamples = () => {
    if (listed && !ready && !inFlight) void loadOptions().catch(() => {});
  };
  window.setInterval(recheckSamples, 30_000);

  // A sent preview is spent: sending it again would only return the same document. A refused
  // token is replaced too. Any other refusal keeps the preview, to send once allowed.
  const run = (work: () => Promise<SampleResult>) => {
    ready = false;
    inFlight = true;
    fresh.hidden = true;
    void work()
      .then(result => {
        inFlight = false;
        settle(result.canSend, result.text, result.startFresh);
        if (result.spent) show();
      })
      .catch(() => { inFlight = false; settle(true, 'The sample could not be sent. Try again.'); });
  };
  send.addEventListener('click', () => {
    if (!ready || deleting || !token) return;
    const sent = token;
    run(() => sendSample(sent, send, kinds, state));
  });
  fresh.addEventListener('click', () => {
    if (inFlight || deleting || posting || !token) return;
    const sent = token;
    run(async () => {
      await deleteSandboxNow();
      return sendSample(sent, send, kinds, state);
    });
  });
  return panel;
}
type SampleResult = { canSend: boolean; text: string; startFresh?: boolean; spent?: boolean };
async function sendSample(token: string, send: HTMLButtonElement, kinds: HTMLSelectElement, state: HTMLElement): Promise<SampleResult> {
  send.disabled = kinds.disabled = true;
  send.textContent = 'Sending…';
  state.textContent = '';
  posting = true;
  syncControls();
  let response: Response;
  try {
    response = await oneAtATime(() => authorizedFetch('/beta/samples', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token }),
    }));
  } finally {
    posting = false;
    syncControls();
  }
  const body = await response.json().catch(() => ({}));
  const detail = typeof body.detail === 'string' ? body.detail : '';
  if (response.status === 503) return { canSend: false, text: detail || SAMPLE_STATES.paused };
  if (response.status === 409 && body.code === 'sandbox_ending') return { canSend: true, text: detail, startFresh: true };
  if (response.status === 409 && body.code === 'sandbox_ended') {
    // The answer spent the cookie, so nothing from that sandbox stays on the page.
    sandboxEnds = undefined;
    clearSandboxView();
    showSandbox();
    void refresh().catch(() => {});
    return { canSend: true, text: detail };
  }
  // The page sends only tokens it was given, so a refused one has most likely expired.
  if (response.status === 422) return { canSend: true, text: 'That sample expired. Here is a new one to look over.', spent: true };
  if (!response.ok) return { canSend: true, text: detail || 'The sample could not be sent. Try again.' };
  const id = String(body.document_id);
  state.textContent = 'Sample sent. Docket is reading it…';
  readingSample = id;
  syncReading();
  // The first sample starts the sandbox.
  void loadSandbox().catch(() => {});
  window.location.hash = id;
  let settled = false;
  // From here the sample exists, so no error below may suggest sending it again.
  try {
    for (let attempt = 0; attempt < 240; attempt++) {
      await new Promise(resolve => setTimeout(resolve, 500));
      const trace = await request<Trace>(`/documents/${id}`);
      if (['received', 'processing'].includes(trace.status)) continue;
      // Cleared so the document opens; the stage keeps its reading look until it is replaced.
      readingSample = undefined;
      arriving = id;
      await refreshAfterSample(id);
      settled = true;
      const failed = trace.status === 'failed' ? FAILED_BECAUSE[trace.reason] : undefined;
      return { canSend: true, text: OUTCOME_WORDS[trace.status] || failed || `The sample ended ${trace.status}.`, spent: true };
    }
    return { canSend: true, text: 'The sample is still being read. Refresh the queue to check on it.', spent: true };
  } catch {
    return { canSend: true, text: 'The sample was sent. Refresh the queue to see it.', spent: true };
  } finally {
    readingSample = undefined;
    syncReading();
    // With no result the region would go on showing the sample as being read, so it shows the
    // document as the server has it, or keeps the stage if the server has none.
    if (!settled && documentId() === id) void openDocument().catch(() => {});
  }
}
type UploadState = 'ready' | 'off' | 'answers_off' | 'paused' | 'catching_up';
// The server refuses past this too; checking here first spares sending a file it would refuse.
const MAX_UPLOAD_BYTES = 3 * 1024 * 1024;
const TOO_LARGE = 'That file is over 3 MB, the most Docket reads.';
const NOT_PDF = 'That file is not a PDF.';
const UPLOAD_WORDS: Record<string, string> = {
  needs_review: 'Read. You have no units of your own yet, so it is waiting for review in the queue.',
  failed: 'Docket could not finish reading it. Try again in a few minutes.',
};
const UPLOAD_WORDS_WITH_UNITS: Record<string, string> = {
  needs_review: 'Read and matched against your units. It is waiting for review in the queue.',
  filed: 'Read and filed by the rules under one of your units.',
};

function startsLikePdf(bytes: Uint8Array) {
  return [...'%PDF-'].every((char, index) => bytes[index] === char.charCodeAt(0));
}
function link(text: string, href: string, external = false) {
  const node = element('a', text);
  node.href = href;
  if (external) {
    node.target = '_blank';
    node.rel = 'noopener noreferrer';
  }
  return node;
}

// A visitor's own PDF. It goes up as the raw body with no name, and the preview shows this
// tab's copy re-wrapped as application/pdf, so a file that is really HTML or SVG never renders.
// The panel is hidden while the uploads switch is off; when sending is paused or the sweep
// is catching up, it shows the reason and sends nothing.
function uploadPanel() {
  const panel = block('section', 'sample upload');
  panel.setAttribute('aria-labelledby', 'upload-title');
  panel.hidden = true;
  const title = element('h2', 'Try your own PDF');
  title.id = 'upload-title';
  const note = block('p', 'sample-note',
    'Docket reads a text PDF of up to 20 pages and 3 MB, then shows what it read and why it was held. It has no OCR.');
  const label = element('label', 'PDF file');
  const file = element('input');
  file.type = 'file';
  file.accept = 'application/pdf,.pdf';
  label.append(file);
  const send = element('button', 'Upload and read');
  send.type = 'button';
  send.disabled = true;
  const privacy = block('p', 'sample-note privacy',
    "Docket deletes your file within an hour. Its text, and the units you add, may be sent to Anthropic's AI model, which doesn't train on them and normally deletes them within 30 days (",
    link('how Anthropic handles it', PRIVACY_NOTE, true), '). ',
    link('What Docket keeps', '/#privacy'), '. Please use a non-sensitive or redacted document.');
  // Built fresh on every load and never stored, so a reload asks again.
  const consent = element('input');
  consent.type = 'checkbox';
  consent.autocomplete = 'off';
  const agree = block('label', 'consent-check', consent, "This is a document I'm okay sharing");
  const warning = block('div', 'upload-consent',
    block('p', 'consent-lead', "This is your data. Only upload a document you're okay sharing."), privacy, agree);
  const state = block('p', 'upload-state');
  state.setAttribute('role', 'status');
  const fresh = element('button', 'Start fresh');
  fresh.type = 'button';
  fresh.className = 'quiet small';
  fresh.hidden = true;
  // Offered once units are saved after an upload: the same file, read again against them.
  const again = element('button', 'Read again with your units');
  again.type = 'button';
  again.className = 'quiet small';
  again.hidden = true;
  panel.append(title, warning, note, label, send, state, fresh, again);
  // Without the cookie an upload would start a sandbox this browser could never open; the
  // sample panel already says why.
  if (!cookiesWork()) return panel;

  let ready = false;
  let inFlight = false;
  let lastFile: File | undefined;
  syncUpload = () => {
    file.disabled = !ready || inFlight || deleting || posting;
    send.disabled = file.disabled || !file.files?.length || !consent.checked;
    fresh.disabled = inFlight || deleting || posting || !consent.checked;
    again.disabled = !ready || inFlight || deleting || posting || !consent.checked;
  };
  const settle = (canSend: boolean, text: string, offerFresh = false) => {
    ready = canSend;
    send.textContent = 'Upload and read';
    state.textContent = text;
    fresh.hidden = !offerFresh;
    syncUpload();
  };
  panel.append(unitsForm(() => { again.hidden = lastFile === undefined; }));
  const loadState = () => request<{ state: UploadState }>('/sandbox/documents').then(({ state: current }) => {
    panel.hidden = current === 'off';
    // Live answers off stops uploads too, since one with candidates calls the model.
    if (!inFlight) settle(current === 'ready', SAMPLE_STATES[current === 'answers_off' ? 'off' : current] ?? '');
  });
  void loadState().catch(() => { panel.hidden = true; });
  // Whenever sending is off, a refused send's 503 included: each is temporary, and
  // nothing else would turn sending back on before a reload.
  recheckUploads = () => {
    if (!ready && !inFlight) void loadState().catch(() => {});
  };
  window.setInterval(recheckUploads, 30_000);
  file.addEventListener('change', () => { state.textContent = ''; fresh.hidden = true; syncUpload(); });
  consent.addEventListener('change', syncUpload);

  // sendTabUnits lowers checkingUnits once its check answers; an upload that ends before then
  // lowers it here.
  const run = (work: () => Promise<SampleResult>) => {
    inFlight = checkingUnits = true;
    fresh.hidden = again.hidden = true;
    syncControls();
    const done = () => { inFlight = checkingUnits = false; syncControls(); };
    void work()
      .then(result => { done(); settle(result.canSend, result.text, result.startFresh); })
      .catch(() => { done(); settle(true, 'The file could not be sent. Try again.'); });
  };
  const upload = (chosen: File) => {
    lastFile = chosen;
    return sendUpload(chosen, send, state);
  };
  send.addEventListener('click', () => {
    const chosen = file.files?.[0];
    if (!ready || deleting || !consent.checked || !chosen) return;
    run(() => upload(chosen));
  });
  again.addEventListener('click', () => {
    if (!ready || deleting || !consent.checked || !lastFile) return;
    const chosen = lastFile;
    run(() => upload(chosen));
  });
  fresh.addEventListener('click', () => {
    const chosen = file.files?.[0] ?? lastFile;
    if (inFlight || deleting || posting || !consent.checked || !chosen) return;
    run(async () => {
      // The units stay in the tab and go to the new sandbox before the file does.
      await deleteSandboxNow();
      return upload(chosen);
    });
  });
  return panel;
}
// Sends the units to the visitor's sandbox, starting one if there is none. Returns nothing once
// they are saved, or what to tell the visitor.
async function saveUnits(units: UnitInput[]): Promise<SampleResult | undefined> {
  posting = true;
  syncControls();
  let response: Response;
  try {
    response = await oneAtATime(() => authorizedFetch('/sandbox/units', {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ units }),
    }));
  } finally {
    posting = false;
    syncControls();
  }
  const body = await response.json().catch(() => ({}));
  const detail = typeof body.detail === 'string' ? body.detail : '';
  if (response.ok) {
    keepTabUnits(units, typeof body.marker === 'string' ? body.marker : undefined);
    void loadSandbox().catch(() => {});
    return undefined;
  }
  if (response.status === 503) return { canSend: false, text: detail || SAMPLE_STATES.catching_up };
  // A sandbox that is ending, or has taken all the saves it may, cannot take these units; a
  // new one can.
  if ((response.status === 409 && body.code === 'sandbox_ending') || (response.status === 429 && body.code === 'units_capped')) {
    return { canSend: true, text: detail, startFresh: true };
  }
  if (response.status === 409 && body.code === 'sandbox_ended') {
    sandboxEnds = undefined;
    clearSandboxView();
    showSandbox();
    void refresh().catch(() => {});
    return { canSend: true, text: detail };
  }
  return { canSend: true, text: detail || 'Your units could not be saved. Try again.' };
}
// An upload is matched against the units its sandbox holds when it arrives. Unless those are
// this tab's own last save, the tab's go first: a new sandbox holds none, and another tab of
// the same browser may have saved its own since.
async function sendTabUnits(): Promise<SampleResult | undefined> {
  const units = tabUnits();
  let marker: string | null;
  try {
    if (!units.length) return undefined;
    ({ marker } = await request<{ marker: string | null }>('/sandbox/units'));
  } finally {
    checkingUnits = false;
    syncControls();
  }
  return marker !== null && marker === sessionStorage.getItem(MARKER_KEY) ? undefined : saveUnits(units);
}
// The units form beside the upload button. Everything typed is shown with textContent, so a
// unit that looks like markup stays text.
function unitsForm(onSaved: () => void) {
  const section = block('section', 'units');
  section.setAttribute('aria-labelledby', 'units-title');
  const title = element('h3', 'Your units');
  title.id = 'units-title';
  const note = block('p', 'sample-note',
    'Add up to 10 of your own units, each with an address and up to 3 tenant names. Uploads are matched against them.');
  const notice = block('p', 'sample-note privacy', UNITS_NOTICE);
  const rows = element('div');
  const add = element('button', 'Add a unit');
  add.type = 'button';
  add.className = 'quiet small';
  const save = element('button', 'Save units');
  save.type = 'button';
  save.className = 'small';
  const fresh = element('button', 'Start fresh');
  fresh.type = 'button';
  fresh.className = 'quiet small';
  fresh.hidden = true;
  const state = block('p', 'units-state');
  state.setAttribute('role', 'status');
  const saved = element('ul');
  saved.className = 'units-saved';
  saved.setAttribute('aria-label', 'Saved units');
  section.append(title, note, notice, rows, block('div', 'units-row', add, save, fresh), state, saved);

  let saving = false;
  const inputs = () => [...rows.querySelectorAll('input')];
  syncUnits = () => {
    const busy = saving || deleting || posting || checkingUnits;
    inputs().forEach(input => { input.disabled = busy; });
    rows.querySelectorAll('button').forEach(node => { node.disabled = busy; });
    add.disabled = busy || rows.children.length >= MAX_UNITS;
    save.disabled = fresh.disabled = busy;
  };
  const field = (text: string, value: string) => {
    const label = element('label', text);
    const input = element('input');
    input.type = 'text';
    input.value = value;
    input.autocomplete = 'off';
    label.append(input);
    return label;
  };
  const renumber = () => {
    [...rows.children].forEach((row, index) => { row.querySelector('legend')!.textContent = unitId(index); });
    syncUnits();
  };
  const addRow = (value: UnitInput = { address: '', tenants: [] }) => {
    const row = element('fieldset');
    const remove = button('Remove', () => { row.remove(); if (!rows.children.length) addRow(); renumber(); }, 'quiet small');
    row.append(element('legend'), field('Address', value.address),
      ...Array.from({ length: MAX_TENANTS }, (_, index) => field(`Tenant ${index + 1}`, value.tenants[index] ?? '')),
      remove);
    rows.append(row);
    renumber();
  };
  const showSaved = () => {
    saved.replaceChildren(...tabUnits().map((item, index) => element('li',
      [unitId(index), item.address, ...(item.tenants.length ? [item.tenants.join(', ')] : [])].join(' · '))));
  };
  const typed = (): UnitInput[] | string => {
    const units = [...rows.children].map(row => {
      const [address = '', ...tenants] = [...row.querySelectorAll('input')].map(input => input.value.trim());
      return { address, tenants: tenants.filter(Boolean) };
    }).filter(item => item.address || item.tenants.length);
    if (!units.length) return 'Add at least one unit with an address.';
    if (units.some(item => !item.address)) return 'Each unit needs an address.';
    if (units.some(item => characters(item.address) > MAX_ADDRESS)) return `An address can be at most ${MAX_ADDRESS} characters.`;
    if (units.some(item => item.tenants.some(name => characters(name) > MAX_NAME))) return `A tenant name can be at most ${MAX_NAME} characters.`;
    return units;
  };
  const send = async (units: UnitInput[], fromScratch: boolean) => {
    saving = true;
    fresh.hidden = true;
    syncUnits();
    try {
      if (fromScratch) await deleteSandboxNow();
      const refused = await saveUnits(units);
      // A sandbox in its last minutes refuses them, but they stay in the tab for the next one.
      // saveUnits keeps them, with their marker, once saved.
      if (refused?.startFresh) keepTabUnits(units);
      showSaved();
      showSandbox();
      if (refused) {
        state.textContent = refused.text;
        fresh.hidden = !refused.startFresh;
        return;
      }
      state.textContent = `Saved ${units.length} unit${units.length === 1 ? '' : 's'}. Uploads are matched against them.`;
      onSaved();
    } catch {
      state.textContent = 'Your units could not be saved. Try again.';
    } finally {
      saving = false;
      syncUnits();
    }
  };
  add.addEventListener('click', () => { if (rows.children.length < MAX_UNITS) addRow(); });
  save.addEventListener('click', () => {
    const units = typed();
    if (typeof units === 'string') {
      state.textContent = units;
      return;
    }
    void send(units, false);
  });
  fresh.addEventListener('click', () => {
    const units = typed();
    if (typeof units !== 'string') void send(units, true);
  });
  forgetUnits = () => {
    keepTabUnits([]);
    rows.replaceChildren();
    addRow();
    showSaved();
    state.textContent = '';
    fresh.hidden = true;
  };
  const kept = tabUnits();
  (kept.length ? kept : [undefined]).forEach(item => addRow(item));
  showSaved();
  return section;
}
async function sendUpload(file: File, send: HTMLButtonElement, state: HTMLElement): Promise<SampleResult> {
  if (file.size > MAX_UPLOAD_BYTES) return { canSend: true, text: TOO_LARGE };
  const bytes = new Uint8Array(await file.arrayBuffer());
  if (!startsLikePdf(bytes)) return { canSend: true, text: NOT_PDF };
  send.textContent = 'Uploading…';
  state.textContent = '';
  const refused = await sendTabUnits();
  if (refused) return refused;
  posting = true;
  syncControls();
  let response: Response;
  try {
    response = await oneAtATime(() => authorizedFetch('/sandbox/documents', {
      method: 'POST', headers: { 'Content-Type': 'application/pdf' }, body: bytes,
    }));
  } finally {
    posting = false;
    syncControls();
  }
  const body = await response.json().catch(() => ({}));
  const detail = typeof body.detail === 'string' ? body.detail : '';
  if (response.status === 503) return { canSend: false, text: detail || SAMPLE_STATES.catching_up };
  if (response.status === 409 && body.code === 'sandbox_ending') return { canSend: true, text: detail, startFresh: true };
  if (response.status === 409 && body.code === 'sandbox_ended') {
    sandboxEnds = undefined;
    clearSandboxView();
    showSandbox();
    void refresh().catch(() => {});
    return { canSend: true, text: detail };
  }
  if (!response.ok) return { canSend: true, text: detail || 'The file could not be sent. Try again.' };
  const id = String(body.document_id);
  uploads.set(id, { name: file.name, url: URL.createObjectURL(new Blob([bytes], { type: 'application/pdf' })) });
  state.textContent = 'Uploaded. Docket is reading it…';
  void loadSandbox().catch(() => {});
  window.location.hash = id;
  try {
    for (let attempt = 0; attempt < 240; attempt++) {
      await new Promise(resolve => setTimeout(resolve, 500));
      const trace = await request<Trace>(`/documents/${id}`);
      if (['received', 'processing'].includes(trace.status)) continue;
      await refreshAfterSample(id);
      const rejected = trace.status === 'rejected' ? REJECTED_BECAUSE[trace.reason] : undefined;
      const words = tabUnits().length ? UPLOAD_WORDS_WITH_UNITS[trace.status] : undefined;
      return { canSend: true, text: rejected || words || UPLOAD_WORDS[trace.status] || `The upload ended ${trace.status}.` };
    }
    return { canSend: true, text: 'The upload is still being read. Refresh the queue to check on it.' };
  } catch {
    return { canSend: true, text: 'The file was sent. Refresh the queue to see it.' };
  }
}
// The visitor may have moved on to review another document while the sample was read, so only
// the queue is redrawn then, which keeps a half-written dismiss reason or a picked candidate.
// The pane is redrawn when it shows the sample or no document, since "Nothing waiting" may
// no longer be true.
async function refreshAfterSample(id: string) {
  items = (await request<{ items: ReviewItem[] }>('/review')).items;
  const open = documentId();
  if (open === id || open === undefined) await openDocument();
  else renderQueue();
}
window.addEventListener('hashchange', () => { void openDocument().catch(showError); });
void refresh().catch(showError);
