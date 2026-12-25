// Stand-ins shared by the API tests: a Map for storage, a list for mail, a
// clock the test moves by hand. No test reaches the network.

import { makeHandler } from '../../lib/http.js';
import { memoryMailer } from '../../lib/mail.js';
import { memoryStore } from '../../lib/store.js';

globalThis.fetch = () => {
  throw new Error('a test tried to reach the network');
};

export const SITE = 'https://causeway.test';
export const OWNER_KEY = 'owner-key-for-tests';
export const CONTACT = 'owner@causeway.test';

export function world(overrides = {}) {
  const time = { now: new Date('2026-12-24T10:00:00Z') };
  const clock = () => new Date(time.now);
  const store = memoryStore(clock);
  const mailer = memoryMailer();
  const config = { siteUrl: SITE, linkSecret: 'signing-secret-for-tests', exportKey: OWNER_KEY, contactEmail: CONTACT, ...overrides.config };
  const deps = { store, mailer, clock, config, ...overrides.deps };
  const call = async (route, request = {}) => {
    const res = fakeRes();
    await makeHandler(route, deps)(fakeReq(request), res);
    return res;
  };
  return {
    store,
    mailer,
    call,
    advance(ms) {
      time.now = new Date(time.now.getTime() + ms);
    },
  };
}

export function fakeReq({ method = 'POST', body, query, ip = '203.0.113.7', headers = {}, url = '/' } = {}) {
  const all = { 'x-forwarded-for': ip, ...headers };
  if (body !== undefined && typeof body === 'object' && !all['content-type']) {
    all['content-type'] = 'application/json';
  }
  return { method, body, query, headers: all, url };
}

export function fakeRes() {
  return {
    statusCode: 0,
    headers: {},
    body: undefined,
    setHeader(name, value) {
      this.headers[name.toLowerCase()] = value;
    },
    status(code) {
      this.statusCode = code;
      return this;
    },
    json(body) {
      this.body = body;
      return this;
    },
    send(body) {
      this.body = body;
      return this;
    },
  };
}

export function linkIn(message) {
  const match = /https:\/\/\S+token=[\w.-]+/.exec(message.text);
  return match ? new URL(match[0]) : null;
}

export async function signUp(w, email, ip = '203.0.113.7') {
  return w.call('subscribe', { body: { email }, ip });
}

export async function confirmLatest(w) {
  const link = linkIn(w.mailer.sent.at(-1));
  return w.call('confirm', { method: 'POST', query: { token: link.searchParams.get('token') } });
}

export async function exportList(w) {
  const res = await w.call('subscribers', { method: 'GET', headers: { authorization: `Bearer ${OWNER_KEY}` } });
  return res.body;
}

export const HOUR = 60 * 60 * 1000;
export const DAY = 24 * HOUR;
