// Rate limits, the owner's key, the weekly clean-up, the contact form, and
// a check that storage holds only what the privacy page lists.
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { CONTACT, confirmLatest, DAY, exportList, HOUR, OWNER_KEY, signUp, world } from './helpers.js';

const MINUTE = 60 * 1000;
const owner = { authorization: `Bearer ${OWNER_KEY}` };

test('the sixth sign-up from one connection inside ten minutes is refused', async () => {
  const w = world();
  for (let i = 0; i < 5; i += 1) {
    assert.equal((await signUp(w, `reader${i}@example.com`)).statusCode, 200);
  }

  const res = await signUp(w, 'reader6@example.com');

  assert.equal(res.statusCode, 429);
  assert.deepEqual(res.body, { ok: false, reason: 'slow_down' });
  assert.ok(Number(res.headers['retry-after']) > 0 && Number(res.headers['retry-after']) <= 600);
  assert.equal(w.mailer.sent.length, 5);
});

test('another connection is not held back, and the limit lifts after ten minutes', async () => {
  const w = world();
  for (let i = 0; i < 6; i += 1) {
    await signUp(w, `reader${i}@example.com`);
  }

  assert.equal((await signUp(w, 'other@example.com', '198.51.100.44')).statusCode, 200);
  w.advance(10 * MINUTE + 1000);
  assert.equal((await signUp(w, 'later@example.com')).statusCode, 200);
});

test('the refusal is the same whether or not the address is on the list', async () => {
  const w = world();
  await signUp(w, 'member@example.com', '198.51.100.1');
  await confirmLatest(w);
  for (let i = 0; i < 5; i += 1) {
    await signUp(w, `filler${i}@example.com`);
  }

  const member = await signUp(w, 'member@example.com');
  const stranger = await signUp(w, 'stranger@example.com');

  assert.equal(member.statusCode, 429);
  assert.deepEqual(member.body, stranger.body);
});

test('one address gets at most three emails a day however many connections ask', async () => {
  const w = world();
  for (let i = 0; i < 8; i += 1) {
    const res = await signUp(w, 'target@example.com', `198.51.100.${i}`);
    assert.equal(res.statusCode, 200);
    assert.deepEqual(res.body, { ok: true });
  }
  assert.equal(w.mailer.sent.length, 3);

  w.advance(24 * HOUR + 1000);
  await signUp(w, 'target@example.com', '198.51.100.99');
  assert.equal(w.mailer.sent.length, 4);
});

test('the list, the counter and reconfirm refuse a missing or wrong key', async () => {
  const w = world();
  await signUp(w, 'reader@example.com');
  await confirmLatest(w);

  for (const [route, method] of [['subscribers', 'GET'], ['stats', 'GET'], ['reconfirm', 'POST']]) {
    for (const headers of [{}, { authorization: 'Bearer wrong' }, { authorization: OWNER_KEY }]) {
      const res = await w.call(route, { method, headers });
      assert.equal(res.statusCode, 403, `${route} with ${JSON.stringify(headers)}`);
      assert.equal(JSON.stringify(res.body).includes('reader@example.com'), false);
    }
    const inUrl = await w.call(route, { method, query: { key: OWNER_KEY } });
    assert.equal(inUrl.statusCode, 403, 'a key in the web address is not accepted');
  }
});

test('the list stays shut when no owner key is set at all', async () => {
  const w = world({ config: { exportKey: '' } });
  const res = await w.call('subscribers', { method: 'GET', headers: { authorization: 'Bearer ' } });
  assert.equal(res.statusCode, 503);
});

test('the counter counts confirmed readers only', async () => {
  const w = world();
  await signUp(w, 'one@example.com', '198.51.100.1');
  await confirmLatest(w);
  await signUp(w, 'two@example.com', '198.51.100.2');
  await confirmLatest(w);
  await signUp(w, 'never-confirmed@example.com', '198.51.100.3');
  await w.store.put('subs/old.json', { email: 'old@example.com', ts: '2026-10-05T00:00:00Z' });

  const res = await w.call('stats', { method: 'GET', headers: owner });

  assert.equal(res.statusCode, 200);
  assert.equal(res.body.confirmed, 2);
  assert.equal(res.body.waiting_to_confirm, 1);
  assert.equal(res.body.legacy_unconfirmed, 1);
  assert.equal(res.body.counted_at, '2026-12-24T10:00:00.000Z');
  assert.equal(JSON.stringify(res.body).includes('@'), false, 'the counter shows numbers, never addresses');
});

test('the weekly clean-up deletes sign-ups never confirmed after seven days', async () => {
  const w = world();
  await signUp(w, 'forgot@example.com', '198.51.100.1');
  await signUp(w, 'stays@example.com', '198.51.100.2');
  await confirmLatest(w);
  w.advance(7 * DAY + HOUR);

  const list = await exportList(w);

  assert.deepEqual(list.subscribers.map((s) => s.email), ['stays@example.com']);
  assert.equal(list.removed.pending, 1);
  assert.deepEqual([...w.store.items.keys()].filter((key) => !key.startsWith('confirmed/')), []);
});

test('storage holds only what the privacy page lists, and no connection address', async () => {
  const w = world();
  await signUp(w, 'one@example.com', '203.0.113.50');
  await confirmLatest(w);
  await signUp(w, 'two@example.com', '203.0.113.51');
  await w.call('contact', { body: { email: 'buyer@example.com', message: 'Hello', name: 'Buyer' }, ip: '203.0.113.52' });

  const allowed = {
    'confirmed/': ['confirmed_at', 'email', 'requested_at'],
    'pending/': ['email', 'requested_at'],
    'rate/': ['count', 'start'],
  };
  for (const [key, item] of w.store.items) {
    const prefix = Object.keys(allowed).find((p) => key.startsWith(p));
    assert.ok(prefix, `unexpected record ${key}`);
    assert.deepEqual(Object.keys(JSON.parse(item.json)).sort(), allowed[prefix], key);
    assert.doesNotMatch(key + item.json, /203\.0\.113\./, 'no connection address is stored');
    assert.doesNotMatch(key + item.json, /buyer@example\.com|Hello/, 'contact messages are not stored');
  }
});

test('a contact message goes to the configured inbox with the sender as reply-to', async () => {
  const w = world();
  const res = await w.call('contact', {
    body: { topic: 'sponsor', name: 'Mei', organisation: 'JB Money Changer', email: 'mei@example.com', message: 'Is 10 January free?' },
  });

  assert.equal(res.statusCode, 200);
  assert.deepEqual(res.body, { ok: true });
  assert.equal(w.mailer.sent.length, 1);
  assert.equal(w.mailer.sent[0].to, CONTACT);
  assert.equal(w.mailer.sent[0].replyTo, 'mei@example.com');
  assert.match(w.mailer.sent[0].text, /JB Money Changer/);
  assert.match(w.mailer.sent[0].text, /Is 10 January free\?/);
});

test('the contact form is off until an inbox is set, and says so', async () => {
  const w = world({ config: { contactEmail: '' } });
  const res = await w.call('contact', { body: { email: 'mei@example.com', message: 'Hi' } });
  assert.equal(res.statusCode, 503);
  assert.equal(w.mailer.sent.length, 0);
});

test('a contact form with no message or a bad address sends nothing', async () => {
  const w = world();
  assert.equal((await w.call('contact', { body: { email: 'mei@example.com', message: '   ' } })).statusCode, 400);
  assert.equal((await w.call('contact', { body: { email: 'mei@example.com\nbcc: x@y.co', message: 'Hi' } })).statusCode, 400);
  assert.equal((await w.call('contact', { body: '{"email":' })).statusCode, 400);
  assert.equal(w.mailer.sent.length, 0);
});

test('the fourth contact message from one connection inside an hour is refused', async () => {
  const w = world();
  for (let i = 0; i < 3; i += 1) {
    assert.equal((await w.call('contact', { body: { email: 'mei@example.com', message: `Note ${i}` } })).statusCode, 200);
  }
  assert.equal((await w.call('contact', { body: { email: 'mei@example.com', message: 'Again' } })).statusCode, 429);
  assert.equal(w.mailer.sent.length, 3);
});

test('reconfirm asks old unconfirmed sign-ups to confirm and mails nobody twice', async () => {
  const w = world();
  await w.store.put('subs/a.json', { email: 'old-reader@example.com', ts: '2026-10-05T00:00:00Z' });
  await w.store.put('subs/b.json', { email: 'not an address', ts: '2026-10-06T00:00:00Z' });

  const first = await w.call('reconfirm', { method: 'POST', headers: owner });
  const second = await w.call('reconfirm', { method: 'POST', headers: owner });

  assert.deepEqual(first.body, { ok: true, asked: 1, remaining: 0 });
  assert.deepEqual(second.body, { ok: true, asked: 0, remaining: 0 });
  assert.deepEqual(w.mailer.sent.map((m) => m.to), ['old-reader@example.com']);
  assert.equal((await exportList(w)).count, 0, 'nobody is on the list until they confirm');
  assert.equal((await confirmLatest(w)).statusCode, 200);
  assert.equal((await exportList(w)).count, 1);
});
