// Ways a stranger could misuse the sign-up, unsubscribe and owner addresses.
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { KEYS } from '../../lib/app.js';
import { memoryMailer } from '../../lib/mail.js';
import { confirmLatest, exportList, OWNER_KEY, signUp, world } from './helpers.js';

const MINUTE = 60 * 1000;
const owner = { authorization: `Bearer ${OWNER_KEY}` };

async function unsubscribeToken(w) {
  return new URL((await exportList(w)).subscribers[0].unsubscribe_url).searchParams.get('token');
}

for (const [name, email] of [
  ['a null character', 'rea\u0000der@example.com'],
  ['a delete character', 'reader@exam\u007fple.com'],
  ['a zero-width space', 'reader\u200b@example.com'],
  ['a right-to-left override', 'reader@example\u202e.com'],
]) {
  test(`an address holding ${name} gets a 400 and nothing is saved or sent`, async () => {
    const w = world();
    const res = await w.call('subscribe', { body: { email } });
    assert.equal(res.statusCode, 400);
    assert.deepEqual(res.body, { ok: false, reason: 'bad_email' });
    assert.equal(w.store.items.size, 0);
    assert.equal(w.mailer.sent.length, 0);
  });
}

test('a contact form cannot put a control character in the reply address', async () => {
  const w = world();
  const res = await w.call('contact', { body: { email: 'buyer\u0000@example.com', message: 'Hello' } });
  assert.equal(res.statusCode, 400);
  assert.equal(w.mailer.sent.length, 0);
});

// RFC 8058 lets a mail app send the one-click body as multipart/form-data.
for (const [name, headers, body] of [
  ['multipart form data', { 'content-type': 'multipart/form-data; boundary=x' }, '--x\r\nContent-Disposition: form-data; name="List-Unsubscribe"\r\n\r\nOne-Click\r\n--x--\r\n'],
  ['no content type at all', {}, 'List-Unsubscribe=One-Click'],
]) {
  test(`a one-click unsubscribe sent as ${name} removes the reader`, async () => {
    const w = world();
    await signUp(w, 'reader@example.com');
    await confirmLatest(w);
    const token = await unsubscribeToken(w);

    const res = await w.call('unsubscribe', { method: 'POST', query: { token }, headers, body });

    assert.equal(res.statusCode, 200);
    assert.equal((await exportList(w)).count, 0);
  });
}

test('wrong owner keys from one connection are cut off, even when the right key follows', async () => {
  const w = world();
  await signUp(w, 'reader@example.com', '198.51.100.1');
  await confirmLatest(w);
  const guess = (key, ip = '203.0.113.99') => w.call('subscribers', { method: 'GET', ip, headers: { authorization: `Bearer ${key}` } });

  for (let i = 0; i < 20; i += 1) {
    assert.equal((await guess(`guess-${i}`)).statusCode, 403);
  }
  const blocked = await guess(OWNER_KEY);

  assert.equal(blocked.statusCode, 429);
  assert.ok(Number(blocked.headers['retry-after']) > 0);
  assert.equal(JSON.stringify(blocked.body).includes('reader@example.com'), false);
  assert.equal((await guess(OWNER_KEY, '198.51.100.77')).statusCode, 200, 'the owner on another connection is not locked out');
  w.advance(15 * MINUTE + 1000);
  assert.equal((await guess(OWNER_KEY)).statusCode, 200, 'the block lifts');
});

test('the right owner key is never counted as a wrong guess', async () => {
  const w = world();
  for (let i = 0; i < 30; i += 1) {
    assert.equal((await w.call('stats', { method: 'GET', headers: owner })).statusCode, 200);
  }
});

test('a failed sign-up email is not logged with the address', async () => {
  const logged = [];
  const original = console.error;
  console.error = (...parts) => logged.push(parts.map(String).join(' '));
  try {
    const mailer = { send: async () => { throw new Error('mail provider answered 422'); } };
    const w = world({ deps: { mailer } });
    const res = await signUp(w, 'private-reader@example.com');
    assert.equal(res.statusCode, 503);
    assert.deepEqual(res.body, { ok: false, reason: 'try_later' });
  } finally {
    console.error = original;
  }
  assert.equal(logged.join('\n').includes('private-reader@example.com'), false);
});

test('a reader can sign up once the mail provider is back, however often it failed', async () => {
  const original = console.error;
  console.error = () => {};
  try {
    const mailer = memoryMailer();
    const working = mailer.send.bind(mailer);
    let down = true;
    mailer.send = async (message) => {
      if (down) {
        throw new Error('mail provider answered 500');
      }
      return working(message);
    };
    const w = world({ deps: { mailer } });
    for (let i = 0; i < 5; i += 1) {
      assert.equal((await signUp(w, 'patient-reader@example.com', `198.51.100.${i}`)).statusCode, 503);
    }
    down = false;
    assert.equal((await signUp(w, 'patient-reader@example.com', '198.51.100.99')).statusCode, 200);
    assert.equal(mailer.sent.length, 1);
  } finally {
    console.error = original;
  }
});

test('unsubscribing also removes the address saved by the first version of the site', async () => {
  const w = world();
  await signUp(w, 'early-reader@example.com');
  await confirmLatest(w);
  const id = [...w.store.items.keys()].find((key) => key.startsWith(KEYS.confirmedPrefix)).slice(KEYS.confirmedPrefix.length).replace(/\.json$/, '');
  await w.store.put(`${KEYS.legacyPrefix}${id}.json`, { email: 'early-reader@example.com' });
  const token = await unsubscribeToken(w);
  await w.call('unsubscribe', { method: 'POST', query: { token } });
  assert.equal(await w.store.get(`${KEYS.legacyPrefix}${id}.json`), null);
});
