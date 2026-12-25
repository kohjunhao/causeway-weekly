// End-to-end check in a real browser:
//   node tests/browser/check.mjs [folder for screenshots]
// It starts dev.js and one headless Chrome, both on 127.0.0.1, and stops both
// at the end. It looks at every page at three screen sizes, then signs up,
// confirms, counts and unsubscribes with the keyboard and the printed email.
// Build the site first (python3 build.py), because it reads public/.
import { spawn } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const REPO = fileURLToPath(new URL('../..', import.meta.url));
const OUT = resolve(process.argv[2] || mkdtempSync(join(tmpdir(), 'causeway-check-')));
const LATEST = JSON.parse(readFileSync(join(REPO, 'public', 'issues', 'issues.json'), 'utf8'))[0].date;
mkdirSync(join(OUT, 'shots'), { recursive: true });
const SITE_PORT = 4391;
const CDP_PORT = 9391;
const SITE = `http://127.0.0.1:${SITE_PORT}`;
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const SIZES = [['360x740', 360, 740, true], ['390x844', 390, 844, true], ['1280x800', 1280, 800, false]];
const PAGES = [['home', '/'], ['issue', `/issues/${LATEST}`], ['sponsor', '/sponsor'], ['privacy', '/privacy'], ['owner', '/owner']];

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const problems = [];
const notes = [];
const fail = (m) => { problems.push(m); console.log('FAIL', m); };
const ok = (m) => { notes.push(m); console.log('ok  ', m); };

let serverLog = '';
const server = spawn('node', ['dev.js'], { cwd: REPO, env: { ...process.env, PORT: String(SITE_PORT) } });
server.stdout.on('data', (d) => { serverLog += d; });
server.stderr.on('data', (d) => { serverLog += d; });
const profile = mkdtempSync(join(tmpdir(), 'causeway-chrome-'));
const chrome = spawn(CHROME, ['--headless=new', `--remote-debugging-port=${CDP_PORT}`, `--user-data-dir=${profile}`, '--no-first-run', '--disable-gpu', '--hide-scrollbars', 'about:blank'], { stdio: 'ignore' });

async function until(fn, label, ms = 15000) {
  const end = Date.now() + ms;
  for (;;) {
    try { const v = await fn(); if (v) { return v; } } catch { /* retry */ }
    if (Date.now() > end) { throw new Error(`timed out: ${label}`); }
    await sleep(150);
  }
}

let ws, nextId = 0;
const waiting = new Map();
const events = [];
function send(method, params = {}) {
  const id = ++nextId;
  ws.send(JSON.stringify({ id, method, params }));
  return new Promise((res, rej) => waiting.set(id, { res, rej, method }));
}
async function evaluate(expression) {
  const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  if (r.exceptionDetails) { throw new Error(`eval failed: ${r.exceptionDetails.text} ${JSON.stringify(r.exceptionDetails.exception?.description)}`); }
  return r.result.value;
}
let consoleErrors = [];
async function go(path) {
  consoleErrors = [];
  const loaded = new Promise((r) => { events.push(['Page.loadEventFired', r]); });
  await send('Page.navigate', { url: path.startsWith('http') ? path : SITE + path });
  await loaded;
  await sleep(250);
}
async function shot(name, full) {
  const params = { format: 'png' };
  if (full) {
    const m = await send('Page.getLayoutMetrics');
    params.captureBeyondViewport = true;
    params.clip = { x: 0, y: 0, width: m.cssContentSize.width, height: m.cssContentSize.height, scale: 1 };
  }
  const r = await send('Page.captureScreenshot', params);
  const file = join(OUT, 'shots', `${name}.png`);
  writeFileSync(file, Buffer.from(r.data, 'base64'));
  return file;
}
async function key(name, code, keyCode, modifiers = 0) {
  await send('Input.dispatchKeyEvent', { type: 'rawKeyDown', key: name, code, windowsVirtualKeyCode: keyCode, modifiers });
  if (name === 'Enter') { await send('Input.dispatchKeyEvent', { type: 'char', key: name, code, windowsVirtualKeyCode: keyCode, text: '\r' }); }
  await send('Input.dispatchKeyEvent', { type: 'keyUp', key: name, code, windowsVirtualKeyCode: keyCode, modifiers });
}
const tab = () => key('Tab', 'Tab', 9);

const LAYOUT = `(() => {
  const w = window.innerWidth, out = { sideways: document.documentElement.scrollWidth - w, wide: [], overlaps: [], small: [], contrast: [] };
  const vis = (e) => { const s = getComputedStyle(e); const r = e.getBoundingClientRect(); return s.visibility !== 'hidden' && s.display !== 'none' && r.width > 0 && r.height > 0 && !e.closest('[hidden]'); };
  const name = (e) => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (e.className && typeof e.className === 'string' ? '.' + e.className.split(' ').join('.') : '') + ' "' + (e.textContent || '').trim().slice(0, 30) + '"';
  for (const e of document.querySelectorAll('body *')) {
    if (!vis(e) || e.closest('.skip')) { continue; }
    const r = e.getBoundingClientRect();
    if (r.right > w + 1 || r.left < -1) { out.wide.push(name(e) + ' ' + Math.round(r.left) + '..' + Math.round(r.right)); }
  }
  // tap targets and overlap among things you can press
  const press = [...document.querySelectorAll('a,button,input,textarea,select')].filter((e) => vis(e) && !e.closest('.skip') && e.type !== 'hidden');
  const rects = press.map((e) => [e, e.getBoundingClientRect()]);
  for (let i = 0; i < rects.length; i++) {
    const [a, ra] = rects[i];
    if (matchMedia('(max-width: 700px)').matches && (a.matches('button,.btn,input,textarea,nav a')) && ra.height < 44) { out.small.push(name(a) + ' h=' + Math.round(ra.height)); }
    for (let j = i + 1; j < rects.length; j++) {
      const [b, rb] = rects[j];
      if (a.contains(b) || b.contains(a)) { continue; }
      // A link that wraps has one box per line, so compare line by line.
      const hit = [...a.getClientRects()].some((p) => [...b.getClientRects()].some((q) => Math.min(p.right, q.right) - Math.max(p.left, q.left) > 1 && Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top) > 1));
      if (hit) { out.overlaps.push(name(a) + ' over ' + name(b)); }
    }
  }
  // text that runs outside its own box
  for (const e of document.querySelectorAll('h1,h2,h3,p,li,td,th,span,a,b,label,button,figcaption,small')) {
    if (vis(e) && e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display !== 'inline') { out.wide.push('clipped: ' + name(e)); }
  }
  // contrast of every piece of visible text against what is painted behind it
  const parse = (c) => { const m = c.match(/[\\d.]+/g).map(Number); return { r: m[0], g: m[1], b: m[2], a: m.length > 3 ? m[3] : 1 }; };
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); }; return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b); };
  const over = (top, under) => ({ r: top.r * top.a + under.r * (1 - top.a), g: top.g * top.a + under.g * (1 - top.a), b: top.b * top.a + under.b * (1 - top.a), a: 1 });
  const behind = (e) => { const layers = []; for (let n = e; n; n = n.parentElement) { const c = parse(getComputedStyle(n).backgroundColor); if (c.a > 0) { layers.push(c); if (c.a === 1) { break; } } } let base = { r: 255, g: 255, b: 255, a: 1 }; for (const c of layers.reverse()) { base = over(c, base); } return base; };
  let worst = 99;
  const seen = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let t = walker.nextNode(); t; t = walker.nextNode()) {
    const e = t.parentElement;
    if (!t.textContent.trim() || seen.has(e) || !vis(e) || e.closest('script,style,.skip')) { continue; }
    seen.add(e);
    const s = getComputedStyle(e), bg = behind(e), fg = over(parse(s.color), bg);
    const l1 = lum(fg), l2 = lum(bg), ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    const size = parseFloat(s.fontSize), big = size >= 24 || (size >= 18.66 && parseInt(s.fontWeight, 10) >= 700);
    worst = Math.min(worst, ratio);
    if (ratio < (big ? 3 : 4.5)) { out.contrast.push(name(e) + ' ' + ratio.toFixed(2)); }
  }
  out.worst = Number(worst.toFixed(2));
  out.fonts = [...new Set([...document.querySelectorAll('body *')].filter(vis).map((e) => getComputedStyle(e).fontStyle))];
  return out;
})()`;

const FOCUS = `(() => { const e = document.activeElement; if (!e || e === document.body) { return null; } const s = getComputedStyle(e); const r = e.getBoundingClientRect();
  return { tag: e.tagName.toLowerCase(), id: e.id, text: (e.textContent || e.value || '').trim().slice(0, 40), outline: s.outlineStyle + ' ' + s.outlineWidth, inView: r.left >= 0 && r.right <= innerWidth + 1 && r.width > 0 }; })()`;

try {
  await until(async () => (await fetch(SITE + '/')).ok, 'dev server');
  const target = await until(async () => (await fetch(`http://127.0.0.1:${CDP_PORT}/json/new?about:blank`, { method: 'PUT' })).json(), 'chrome');
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id) { const w = waiting.get(msg.id); waiting.delete(msg.id); if (msg.error) { w.rej(new Error(`${w.method}: ${msg.error.message}`)); } else { w.res(msg.result); } return; }
    if (msg.method === 'Runtime.exceptionThrown') { consoleErrors.push('exception: ' + (msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text)); }
    if (msg.method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(msg.params.type)) { consoleErrors.push(`console.${msg.params.type}: ` + msg.params.args.map((a) => a.value || a.description).join(' ')); }
    if (msg.method === 'Log.entryAdded' && ['error', 'warning'].includes(msg.params.entry.level)) { consoleErrors.push(`log.${msg.params.entry.level}: ${msg.params.entry.text} ${msg.params.entry.url || ''}`); }
    if (msg.method === 'Network.requestWillBeSent' && !msg.params.request.url.startsWith(SITE) && !msg.params.request.url.startsWith('data:') && !msg.params.request.url.startsWith('about:')) { consoleErrors.push('request to another site: ' + msg.params.request.url); }
    for (let i = events.length - 1; i >= 0; i--) { if (events[i][0] === msg.method) { events.splice(i, 1)[0][1](msg.params); } }
  };
  for (const d of ['Page', 'Runtime', 'Log', 'Network']) { await send(`${d}.enable`); }

  // 1. every page at every size
  for (const [label, width, height, mobile] of SIZES) {
    await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: mobile ? 2 : 1, mobile });
    for (const [name, path] of PAGES) {
      await go(path);
      // Photos load only when scrolled near, so walk the page before judging it.
      const broken = await evaluate(`(async () => { for (let y = 0; y < document.documentElement.scrollHeight; y += innerHeight) { scrollTo({ top: y, behavior: 'instant' }); await new Promise((r) => setTimeout(r, 60)); } await Promise.all([...document.images].map((i) => i.complete ? null : new Promise((r) => { i.onload = i.onerror = r; }))); scrollTo({ top: 0, behavior: 'instant' }); return [...document.images].filter((i) => !i.naturalWidth).map((i) => i.src); })()`);
      const r = await evaluate(LAYOUT);
      const bad = [];
      if (broken.length) { bad.push('photos that did not load: ' + broken.join(' ')); }
      if (r.sideways > 0) { bad.push(`scrolls sideways by ${r.sideways}px`); }
      if (r.wide.length) { bad.push('outside the screen: ' + r.wide.slice(0, 6).join(' | ')); }
      if (r.overlaps.length) { bad.push('overlap: ' + r.overlaps.slice(0, 6).join(' | ')); }
      if (r.small.length) { bad.push('small tap target: ' + r.small.slice(0, 6).join(' | ')); }
      if (r.contrast.length) { bad.push('low contrast: ' + r.contrast.slice(0, 6).join(' | ')); }
      if (r.fonts.some((f) => f !== 'normal')) { bad.push('italic text found'); }
      if (consoleErrors.length) { bad.push('console: ' + consoleErrors.join(' | ')); }
      if (bad.length) { fail(`${name} ${label}: ${bad.join('; ')}`); } else { ok(`${name} ${label}: no sideways scroll, overlap or console errors; lowest text contrast ${r.worst}:1`); }
      if (name === 'home') { await shot(`home-${label}-first-screen`, false); }
      await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile });
      await shot(`${name}-${label}`, true);
      await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: mobile ? 2 : 1, mobile });
    }
  }

  // 2. the first phone screen answers the question
  await send('Emulation.setDeviceMetricsOverride', { width: 360, height: 740, deviceScaleFactor: 2, mobile: true });
  await go('/');
  const fold = await evaluate(`(() => { const b = (s) => { const e = document.querySelector(s); return e ? Math.round(e.getBoundingClientRect().bottom) : null; }; return { dirs: b('.board .dirs'), h: innerHeight }; })()`);
  if (fold.dirs !== null && fold.dirs <= fold.h) { ok(`360x740: both directions' risk is on the first screen (ends at ${fold.dirs}px of ${fold.h}px)`); } else { fail(`360x740: the risk answer ends at ${fold.dirs}px, below the first screen (${fold.h}px)`); }

  // 2b. every archive row is one link as wide as the row and tall enough to tap
  const rows = await evaluate(`[...document.querySelectorAll('ul.archive li')].map((li) => { const a = li.querySelector('a'); const l = li.getBoundingClientRect(), r = a.getBoundingClientRect(); return { links: li.querySelectorAll('a').length, short: Math.round(r.height) < 44, narrow: r.width < l.width, lost: Math.round(l.height - r.height) > 1 }; })`);
  const badRows = rows.filter((r) => r.links !== 1 || r.short || r.narrow || r.lost);
  if (rows.length && !badRows.length) { ok(`archive: each of the ${rows.length} rows is one link that fills the row`); } else { fail(`archive: ${badRows.length} of ${rows.length} rows are not one full-row link`); }

  // 3. keyboard only: sign up from the home page
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await go('/');
  await tab();
  const first = await evaluate(FOCUS);
  if (first && first.text.startsWith('Skip to') && first.inView && !first.outline.startsWith('none')) { ok('keyboard: first Tab shows the skip link with a focus ring'); } else { fail('keyboard: first Tab gave ' + JSON.stringify(first)); }
  await shot('keyboard-skip-link-390x844', false);
  let reached = false, unringed = [];
  for (let i = 0; i < 80 && !reached; i++) {
    await tab();
    const f = await evaluate(FOCUS);
    if (f && f.outline.startsWith('none')) { unringed.push(f.tag + ' ' + f.text); }
    reached = Boolean(f && f.id === 'email');
  }
  if (!reached) { fail('keyboard: Tab never reached the email field'); }
  if (unringed.length) { fail('keyboard: no focus ring on ' + unringed.join(' | ')); } else { ok('keyboard: every stop up to the email field shows a focus ring'); }
  await send('Input.insertText', { text: 'commuter@example.com' });
  await shot('keyboard-email-focus-390x844', false);
  const BELOW = `Math.round(document.getElementById('fortnight').getBoundingClientRect().top + scrollY)`;
  const belowBefore = await evaluate(BELOW);
  await key('Enter', 'Enter', 13);
  const said = await until(() => evaluate(`(() => { const t = document.getElementById('submsg').textContent; return t && t !== 'Sending...' ? t : null; })()`), 'sign-up reply');
  if (said.startsWith('Check your inbox')) { ok('sign-up by keyboard: page says "' + said + '"'); } else { fail('sign-up said: ' + said); }
  const pushed = (await evaluate(BELOW)) - belowBefore;
  if (pushed === 0) { ok('the sign-up reply moves nothing below the form'); } else { fail(`the sign-up reply pushes the page down by ${pushed}px`); }
  await evaluate(`document.getElementById('subscribe').scrollIntoView({ behavior: 'instant' })`);
  await shot('signup-sent-390x844', false);

  // 4. confirm from the printed email, count it, unsubscribe
  const confirmLink = (await until(() => /http:\/\/127\.0\.0\.1:\d+\/api\/confirm\?token=[\w.-]+/.exec(serverLog), 'confirm email'))[0];
  if (/List-Unsubscribe/.test(serverLog.split('--- end ---')[0])) { fail('the confirm email should not carry list headers before the reader is on the list'); }
  const count = async () => (await (await fetch(SITE + '/api/stats', { headers: { authorization: 'Bearer dev-owner-key' } })).json());
  const before = await count();
  await go(confirmLink);
  const afterGet = await count();
  if (before.confirmed === 0 && afterGet.confirmed === 0 && afterGet.waiting_to_confirm === 1) { ok('opening the confirm link alone confirms nothing (a mail scanner cannot sign anyone up)'); } else { fail('counts around confirm GET: ' + JSON.stringify([before, afterGet])); }
  await shot('confirm-step-390x844', false);
  const loaded = new Promise((r) => { events.push(['Page.loadEventFired', r]); });
  await evaluate(`document.querySelector('form button').click()`);
  await loaded;
  await sleep(200);
  const heading = await evaluate(`document.querySelector('h1').textContent`);
  const afterPost = await count();
  if (afterPost.confirmed === 1 && afterPost.waiting_to_confirm === 0) { ok(`pressing the button confirms: page says "${heading}", counter shows 1 confirmed`); } else { fail('after confirm: ' + JSON.stringify(afterPost) + ' ' + heading); }
  const r2 = await evaluate(LAYOUT);
  if (r2.sideways > 0 || r2.contrast.length || consoleErrors.length) { fail('confirmed page: ' + JSON.stringify([r2.sideways, r2.contrast, consoleErrors])); }
  await shot('confirmed-390x844', false);

  // owner counter page
  await go('/owner');
  await evaluate(`document.getElementById('key').focus()`);
  await send('Input.insertText', { text: 'dev-owner-key' });
  const FOOT = `Math.round(document.querySelector('footer').getBoundingClientRect().top + scrollY)`;
  const footBefore = await evaluate(FOOT);
  await key('Enter', 'Enter', 13);
  const counted = await until(() => evaluate(`(() => { const f = document.querySelector('#ownerout .figure'); return f.querySelector('b').textContent ? f.innerText : null; })()`), 'owner counter');
  if (/^1\s*\n?\s*confirmed readers/.test(counted)) { ok('owner page shows 1 confirmed reader after typing the key'); } else { fail('owner page said: ' + counted); }
  const footMoved = (await evaluate(FOOT)) - footBefore;
  if (footMoved === 0) { ok('the count fills in without moving the page'); } else { fail(`the count moves the footer by ${footMoved}px`); }
  if (consoleErrors.length) { fail('owner page console: ' + consoleErrors.join(' | ')); }
  await shot('owner-counted-390x844', false);
  await go('/owner');
  await evaluate(`document.getElementById('key').focus()`);
  await send('Input.insertText', { text: 'wrong' });
  await key('Enter', 'Enter', 13);
  const refused = await until(() => evaluate(`document.getElementById('ownerout').textContent.includes('refused') ? document.getElementById('ownerout').textContent : null`), 'owner refusal');
  ok('owner page with a wrong key says: ' + refused.trim());

  // the list export carries an unsubscribe link; one-click POST removes the reader
  const list = await (await fetch(SITE + '/api/subscribers', { headers: { authorization: 'Bearer dev-owner-key' } })).json();
  const unsub = list.subscribers[0].unsubscribe_url;
  await go(unsub);
  const stillThere = await count();
  await shot('unsubscribe-step-390x844', false);
  const oneClick = await fetch(unsub, { method: 'POST', headers: { 'content-type': 'application/x-www-form-urlencoded' }, body: 'List-Unsubscribe=One-Click' });
  const gone = await count();
  if (stillThere.confirmed === 1 && oneClick.status === 200 && gone.confirmed === 0) { ok('one-click unsubscribe: a single POST to the link from the list removes the reader (counter back to 0)'); } else { fail('unsubscribe: ' + JSON.stringify([stillThere, oneClick.status, gone])); }
  await go(unsub);
  const loaded2 = new Promise((r) => { events.push(['Page.loadEventFired', r]); });
  await evaluate(`document.querySelector('form button').click()`);
  await loaded2;
  await sleep(200);
  ok('unsubscribe page after the button says: ' + await evaluate(`document.querySelector('h1').textContent`));
  await shot('unsubscribed-390x844', false);

  // 5. sponsor enquiry by form, and the same forms without scripts
  await go('/sponsor');
  await evaluate(`(() => { document.getElementById('c-name').value = 'Test Sponsor'; document.getElementById('c-org').value = 'Test Co'; document.getElementById('c-email').value = 'sponsor@example.com'; document.getElementById('c-message').value = 'Sunday 10 January, two lines about our shuttle.'; document.querySelector('#contactform button').click(); })()`);
  const sent = await until(() => evaluate(`(() => { const t = document.getElementById('contactmsg').textContent; return t && t !== 'Sending...' ? t : null; })()`), 'contact reply');
  const mailed = /--- email to owner@dev\.invalid ---[\s\S]*Test Sponsor[\s\S]*shuttle/.test(serverLog);
  if (sent.startsWith('Sent.') && mailed) { ok('sponsor form: page says "' + sent + '" and the enquiry went to the configured owner address only'); } else { fail('sponsor form: ' + sent + ' mailed=' + mailed); }
  await evaluate(`document.getElementById('enquire').scrollIntoView({ behavior: 'instant' })`);
  await shot('sponsor-sent-390x844', false);
  const plain = await fetch(SITE + '/api/subscribe', { method: 'POST', headers: { 'content-type': 'application/x-www-form-urlencoded' }, body: 'email=nojs%40example.com' });
  const plainHtml = await plain.text();
  if (plain.status === 200 && plainHtml.includes('<h1>') && /Check your inbox/.test(plainHtml)) { ok('without scripts the sign-up form still gets a page that says to check your inbox'); } else { fail('no-script sign-up: ' + plain.status); }
  const broken = await fetch(SITE + '/api/subscribe', { method: 'POST', headers: { 'content-type': 'application/json' }, body: '{"email": ' });
  if (broken.status === 400) { ok('malformed sign-up body over real HTTP: 400, server still up'); } else { fail('malformed body gave ' + broken.status); }

  // 6. an old issue's Sponsor link still lands on that section of the home page
  const oldest = JSON.parse(readFileSync(join(REPO, 'public', 'issues', 'issues.json'), 'utf8')).at(-1).date;
  await go(`/issues/${oldest}`);
  await shot('oldest-issue-390x844', true);
  await evaluate(`document.querySelector('nav a[href="/#sponsor"]').click()`);
  const landed = await until(() => evaluate(`(() => { const e = document.getElementById('sponsor'); if (location.pathname !== '/' || !e) { return null; } const r = e.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; })()`), 'old Sponsor link to land').catch(() => false);
  if (landed) { ok(`the Sponsor link on the oldest issue (${oldest}) lands on the sponsor section`); } else { fail(`the Sponsor link on ${oldest} doesn't bring the sponsor section into view`); }

  // 7. the share picture
  await send('Emulation.setDeviceMetricsOverride', { width: 1200, height: 630, deviceScaleFactor: 1, mobile: false });
  await go(`/issues/${LATEST}/share.png`);
  await shot('share-card', false);
} catch (error) {
  fail('check script stopped: ' + error.stack);
} finally {
  try { ws?.close(); } catch { /* already closed */ }
  chrome.kill();
  server.kill();
  await sleep(500);
  rmSync(profile, { recursive: true, force: true });
  console.log(`\nchrome pid ${chrome.pid} killed=${chrome.killed}, server pid ${server.pid} killed=${server.killed}`);
  console.log(`${notes.length} checks passed, ${problems.length} failed. Screenshots: ${join(OUT, 'shots')}`);
  process.exit(problems.length ? 1 : 0);
}
