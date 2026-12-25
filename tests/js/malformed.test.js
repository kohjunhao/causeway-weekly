// Whatever arrives at the sign-up address, the answer is a 400, never a crash.
import { test } from 'node:test';
import assert from 'node:assert/strict';

import liveHandler from '../../api/subscribe.js';
import { fakeRes, world } from './helpers.js';

test('a truncated JSON body gets a 400', async () => {
  const res = await world().call('subscribe', { body: '{"email": "a@b.co"' });
  assert.equal(res.statusCode, 400);
  assert.deepEqual(res.body, { ok: false, reason: 'bad_request' });
});

test('the deployed handler also answers 400 to a truncated body', async () => {
  const res = fakeRes();
  await liveHandler({ method: 'POST', body: '{"email": "a@b.co"', headers: {} }, res);
  assert.equal(res.statusCode, 400);
});

test('a body the platform could not parse gets a 400', async () => {
  const res = fakeRes();
  const req = {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    get body() {
      throw new SyntaxError('Invalid JSON');
    },
  };
  const w = world();
  await (await import('../../lib/http.js')).makeHandler('subscribe', { store: w.store, mailer: w.mailer, config: {} })(req, res);
  assert.equal(res.statusCode, 400);
});

for (const [name, body] of [
  ['an array', '[1,2]'],
  ['the word null', 'null'],
  ['a body over the size limit', JSON.stringify({ email: `${'a'.repeat(20000)}@b.co` })],
]) {
  test(`${name} gets a 400`, async () => {
    const res = await world().call('subscribe', { body });
    assert.equal(res.statusCode, 400);
    assert.deepEqual(res.body, { ok: false, reason: 'bad_request' });
  });
}

for (const [name, email] of [
  ['a missing address', undefined],
  ['an object', { $ne: '' }],
  ['a list', ['a@b.co']],
  ['no @', 'not-an-address'],
  ['a space inside', 'a b@c.co'],
  ['a second address smuggled in', 'a@b.co, c@d.co'],
  ['a line break', 'a@b.co\nbcc: c@d.co'],
  ['an address longer than mail allows', `${'a'.repeat(250)}@b.co`],
]) {
  test(`an address that is ${name} gets a 400 and nothing is saved or sent`, async () => {
    const w = world();
    const res = await w.call('subscribe', { body: { email } });
    assert.equal(res.statusCode, 400);
    assert.deepEqual(res.body, { ok: false, reason: 'bad_email' });
    assert.equal(w.store.items.size, 0);
    assert.equal(w.mailer.sent.length, 0);
  });
}

test('a GET says sign-up is open when storage and mail are set up', async () => {
  const res = await world().call('subscribe', { method: 'GET' });
  assert.equal(res.statusCode, 200);
  assert.deepEqual(res.body, { ok: true, open: true });
  assert.equal(res.headers['cache-control'], 'public, max-age=300');
});

test('the page for a closed sign-up promises of the calendar only what it carries', async () => {
  const res = await world({ deps: { mailer: null } }).call('subscribe', { body: 'email=a%40b.co', headers: { 'content-type': 'application/x-www-form-urlencoded' } });
  assert.equal(res.statusCode, 503);
  assert.doesNotMatch(res.body, /Both carry every issue/);
  assert.match(res.body, /calendar<\/a> for the risk days and rule changes/);
});

test('a GET says sign-up is closed when mail is not set up, and saves nothing', async () => {
  const w = world({ deps: { mailer: null } });
  const res = await w.call('subscribe', { method: 'GET' });
  assert.equal(res.statusCode, 200);
  assert.deepEqual(res.body, { ok: true, open: false });
  assert.equal(w.store.items.size, 0);
});

test('a PUT gets a 405', async () => {
  const res = await world().call('subscribe', { method: 'PUT' });
  assert.equal(res.statusCode, 405);
});

test('sign-up says it is off when storage or mail is not set up', async () => {
  const res = await world({ deps: { store: null } }).call('subscribe', { body: { email: 'a@b.co' } });
  assert.equal(res.statusCode, 503);
  assert.deepEqual(res.body, { ok: false, reason: 'not_configured' });
});

test('a GET to the contact form says whether a message can be sent', async () => {
  const open = await world().call('contact', { method: 'GET' });
  assert.deepEqual(open.body, { ok: true, open: true });
  const closed = await world({ config: { contactEmail: '' } }).call('contact', { method: 'GET' });
  assert.equal(closed.statusCode, 200);
  assert.deepEqual(closed.body, { ok: true, open: false });
});
