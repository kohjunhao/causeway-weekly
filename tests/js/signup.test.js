// Sign-up, confirmation and unsubscribe as a reader meets them.
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { confirmLatest, DAY, exportList, HOUR, linkIn, signUp, world } from './helpers.js';

test('a new address gets one confirmation email and is not on the list yet', async () => {
  const w = world();
  const res = await signUp(w, 'Reader@Example.com');

  assert.equal(res.statusCode, 200);
  assert.deepEqual(res.body, { ok: true });
  assert.equal(w.mailer.sent.length, 1);
  assert.equal(w.mailer.sent[0].to, 'reader@example.com');
  assert.match(w.mailer.sent[0].text, /Confirm within 48 hours/);
  assert.deepEqual((await exportList(w)).subscribers, []);
});

test('opening the link shows a button and does not confirm by itself', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  const link = linkIn(w.mailer.sent[0]);

  const res = await w.call('confirm', { method: 'GET', query: { token: link.searchParams.get('token') } });

  assert.equal(res.statusCode, 200);
  assert.match(res.body, /<button type="submit">Yes, send me the Sunday issue<\/button>/);
  assert.equal((await exportList(w)).count, 0);
});

test('pressing the button puts the address on the list', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');

  const res = await confirmLatest(w);

  assert.equal(res.statusCode, 200);
  assert.match(res.body, /You&#39;re on the list/);
  const list = await exportList(w);
  assert.deepEqual(list.subscribers.map((s) => s.email), ['reader@example.com']);
});

test('the confirm link does not carry the address', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  const link = linkIn(w.mailer.sent[0]);
  const payload = Buffer.from(link.searchParams.get('token').split('.')[0], 'base64url').toString();

  assert.equal(link.origin, 'https://causeway.test');
  assert.doesNotMatch(link.href, /reader|example\.com/);
  assert.doesNotMatch(payload, /reader|example\.com/);
});

test('a confirm link stops working after 48 hours', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  w.advance(48 * HOUR + 1000);

  const res = await confirmLatest(w);

  assert.equal(res.statusCode, 410);
  assert.match(res.body, /expired/);
  assert.equal((await exportList(w)).count, 0);
});

test('a confirm link still works just before 48 hours', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  w.advance(48 * HOUR - 1000);

  assert.equal((await confirmLatest(w)).statusCode, 200);
  assert.equal((await exportList(w)).count, 1);
});

test('a link changed by one character is refused', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  const token = linkIn(w.mailer.sent[0]).searchParams.get('token');
  const forged = token.slice(0, -1) + (token.endsWith('A') ? 'B' : 'A');

  const res = await w.call('confirm', { method: 'POST', query: { token: forged } });

  assert.equal(res.statusCode, 400);
  assert.equal((await exportList(w)).count, 0);
});

test('a link signed with another secret is refused', async () => {
  const other = world({ config: { linkSecret: 'a-different-secret' } });
  await signUp(other, 'reader@example.com');
  const token = linkIn(other.mailer.sent[0]).searchParams.get('token');
  const w = world();
  await signUp(w, 'reader@example.com');

  const res = await w.call('confirm', { method: 'POST', query: { token } });

  assert.equal(res.statusCode, 400);
});

test('missing, empty and nonsense tokens are refused without an error', async () => {
  const w = world();
  for (const token of [undefined, '', 'abc', 'a.b.c', '.', 'x'.repeat(5000)]) {
    assert.equal((await w.call('confirm', { method: 'POST', query: { token } })).statusCode, 400);
    assert.equal((await w.call('unsubscribe', { method: 'POST', query: { token } })).statusCode, 400);
  }
});

test('a confirm link cannot be used to unsubscribe someone, or the reverse', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  const confirmToken = linkIn(w.mailer.sent[0]).searchParams.get('token');
  await confirmLatest(w);
  const unsubscribeToken = new URL((await exportList(w)).subscribers[0].unsubscribe_url).searchParams.get('token');

  assert.equal((await w.call('unsubscribe', { method: 'POST', query: { token: confirmToken } })).statusCode, 400);
  assert.equal((await w.call('confirm', { method: 'POST', query: { token: unsubscribeToken } })).statusCode, 400);
  assert.equal((await exportList(w)).count, 1);
});

test('confirming twice is harmless', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  await confirmLatest(w);

  const again = await confirmLatest(w);

  assert.equal(again.statusCode, 200);
  assert.match(again.body, /already on the list/);
  assert.equal((await exportList(w)).count, 1);
});

test('the reply is the same for a new, a waiting and a confirmed address', async () => {
  const w = world();
  await signUp(w, 'confirmed@example.com', '198.51.100.1');
  await confirmLatest(w);
  await signUp(w, 'waiting@example.com', '198.51.100.2');
  const before = w.mailer.sent.length;

  const answers = [
    await signUp(w, 'brand-new@example.com', '198.51.100.3'),
    await signUp(w, 'waiting@example.com', '198.51.100.4'),
    await signUp(w, 'confirmed@example.com', '198.51.100.5'),
  ];

  for (const res of answers) {
    assert.equal(res.statusCode, 200);
    assert.deepEqual(res.body, { ok: true });
    assert.deepEqual(res.headers, answers[0].headers);
  }
  assert.equal(w.mailer.sent.length, before + 3, 'each case sends exactly one email');
});

test('a confirmed address that signs up again stays confirmed and is told so by email', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  await confirmLatest(w);

  await signUp(w, 'reader@example.com', '198.51.100.9');

  const note = w.mailer.sent.at(-1);
  assert.match(note.subject, /already on the/);
  assert.match(note.headers['List-Unsubscribe'], /^<https:\/\/causeway\.test\/api\/unsubscribe\?token=/);
  assert.equal((await exportList(w)).count, 1);
});

test('the form sent without JavaScript gets a page, not JSON', async () => {
  const w = world();
  const res = await w.call('subscribe', {
    body: 'email=reader%40example.com',
    headers: { 'content-type': 'application/x-www-form-urlencoded' },
  });

  assert.equal(res.statusCode, 200);
  assert.match(res.headers['content-type'], /text\/html/);
  assert.match(res.body, /Check your inbox/);
  assert.equal(w.mailer.sent[0].to, 'reader@example.com');
});

test('the unsubscribe link shows a button and one press removes the reader', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  await confirmLatest(w);
  const token = new URL((await exportList(w)).subscribers[0].unsubscribe_url).searchParams.get('token');

  const shown = await w.call('unsubscribe', { method: 'GET', query: { token } });
  assert.equal(shown.statusCode, 200);
  assert.match(shown.body, /<button type="submit">Unsubscribe<\/button>/);
  assert.equal((await exportList(w)).count, 1, 'opening the link removes nobody');

  const done = await w.call('unsubscribe', { method: 'POST', body: `token=${token}`, headers: { 'content-type': 'application/x-www-form-urlencoded' } });
  assert.equal(done.statusCode, 200);
  assert.match(done.body, /off the list/);
  assert.equal((await exportList(w)).count, 0);
});

test("a mail app's one-click unsubscribe request removes the reader", async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  await confirmLatest(w);
  const token = new URL((await exportList(w)).subscribers[0].unsubscribe_url).searchParams.get('token');

  const oneClick = { method: 'POST', query: { token }, body: 'List-Unsubscribe=One-Click', headers: { 'content-type': 'application/x-www-form-urlencoded' } };
  assert.equal((await w.call('unsubscribe', oneClick)).statusCode, 200);
  assert.equal((await exportList(w)).count, 0);
  assert.equal((await w.call('unsubscribe', oneClick)).statusCode, 200, 'a repeat is harmless');
});

test('an unsubscribe link keeps working a year later', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  await confirmLatest(w);
  const token = new URL((await exportList(w)).subscribers[0].unsubscribe_url).searchParams.get('token');
  w.advance(365 * DAY);

  assert.equal((await w.call('unsubscribe', { method: 'POST', query: { token } })).statusCode, 200);
  assert.equal((await exportList(w)).count, 0);
});

test('unsubscribing also cancels a sign-up that was never confirmed', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  await confirmLatest(w);
  const token = new URL((await exportList(w)).subscribers[0].unsubscribe_url).searchParams.get('token');
  await w.call('unsubscribe', { method: 'POST', query: { token } });
  await signUp(w, 'reader@example.com', '198.51.100.20');

  await w.call('unsubscribe', { method: 'POST', query: { token } });

  assert.equal((await confirmLatest(w)).statusCode, 410, 'the old confirm link no longer works');
  assert.equal((await exportList(w)).count, 0);
});
