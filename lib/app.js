// Everything the API does, written against the storage and mail interfaces in
// store.js and mail.js. A request is { method, body, query, ip, bearer,
// wantsHtml } and an answer is { status, headers, json } or { status, headers,
// html }, so the same code runs on Vercel and in tests.

import * as limits from './limits.js';
import { alreadyMessage, confirmMessage, contactMessage, TOPICS } from './messages.js';
import { confirmStep, page, PAGES, unsubscribeStep } from './pages.js';
import { emailId, keyedHash, PURPOSE_CONFIRM, PURPOSE_UNSUBSCRIBE, sameSecret, signToken, verifyToken } from './tokens.js';

export const HTTP = {
  OK: 200,
  BAD_REQUEST: 400,
  FORBIDDEN: 403,
  METHOD_NOT_ALLOWED: 405,
  GONE: 410,
  TOO_MANY_REQUESTS: 429,
  SERVER_ERROR: 500,
  NOT_CONFIGURED: 503,
};

const MINUTE_MS = 60 * 1000;
const HOUR_MS = 60 * MINUTE_MS;
const DAY_MS = 24 * HOUR_MS;
const EMAIL = /^[^\s@<>"',;]+@[^\s@<>"',;]+\.[a-z0-9-]{2,}$/i;
const CONTROL_CHARS = /[\u0000-\u001f\u007f]/g;
// Control, format and separator characters. \s misses several of them, such
// as a null byte, a zero-width space or a right-to-left override, and none
// belongs in an address that goes into a To or Reply-To header.
const UNPRINTABLE = /[\p{C}\p{Z}]/u;
const NO_STORE = { 'cache-control': 'no-store', 'referrer-policy': 'no-referrer', 'x-robots-tag': 'noindex' };

// Whether a form is open names nobody and changes only when the owner changes
// a setting, so browsers and the host's cache may reuse the answer.
const STATUS_CACHE_SECONDS = 5 * 60;
const STATUS_CACHE = { 'cache-control': `public, max-age=${STATUS_CACHE_SECONDS}` };

export const KEYS = {
  confirmed: (id) => `confirmed/${id}.json`,
  pending: (id) => `pending/${id}.json`,
  // Sign-ups saved before confirmation existed: { email, ts }.
  legacyPrefix: 'subs/',
  confirmedPrefix: 'confirmed/',
  pendingPrefix: 'pending/',
  ratePrefix: 'rate/',
};

export function cleanEmail(value) {
  if (typeof value !== 'string') {
    return null;
  }
  const email = value.trim().toLowerCase();
  if (email.length > limits.MAX_EMAIL_CHARS || UNPRINTABLE.test(email) || !EMAIL.test(email)) {
    return null;
  }
  return email;
}

function cleanLine(value, max) {
  if (typeof value !== 'string') {
    return '';
  }
  return value.replace(CONTROL_CHARS, ' ').trim().slice(0, max);
}

function json(status, body, headers = {}) {
  return { status, headers: { ...NO_STORE, ...headers }, json: body };
}

function html(status, markup, headers = {}) {
  return { status, headers: { ...NO_STORE, ...headers }, html: markup };
}

// A form sent without JavaScript gets a page back, a fetch call gets JSON.
function answer(req, status, reason, spec, headers = {}) {
  if (req.wantsHtml) {
    return html(status, page(spec), headers);
  }
  return json(status, reason ? { ok: false, reason } : { ok: true }, headers);
}

export function createApp({ store, mailer, clock = () => new Date(), config }) {
  const secret = config.linkSecret;
  const signupReady = Boolean(store && mailer && secret);

  function unsubscribeUrl(id) {
    return `${config.siteUrl}/api/unsubscribe?token=${signToken(secret, { purpose: PURPOSE_UNSUBSCRIBE, id })}`;
  }

  function confirmUrl(id) {
    const expires = Math.floor(clock().getTime() / 1000) + limits.CONFIRM_LINK_HOURS * 3600;
    return `${config.siteUrl}/api/confirm?token=${signToken(secret, { purpose: PURPOSE_CONFIRM, id, expires })}`;
  }

  // Counts one more use of `key` inside its window and says whether it is
  // still under `max`. Read then write is not atomic, so a burst can slip a
  // few extra through; that is fine for a limit whose job is to stop floods.
  async function allow(key, windowMs, max) {
    const now = clock().getTime();
    let record = await store.get(key);
    if (!record || now - record.start >= windowMs) {
      record = { start: now, count: 0 };
    }
    if (record.count >= max) {
      return { allowed: false, retryAfter: Math.max(1, Math.ceil((record.start + windowMs - now) / 1000)) };
    }
    record.count += 1;
    await store.put(key, record);
    return { allowed: true };
  }

  function rateKey(kind, value) {
    return `${KEYS.ratePrefix}${kind}/${keyedHash(secret, value)}.json`;
  }

  function hasOwnerKey(req) {
    return Boolean(config.exportKey) && typeof req.bearer === 'string' && sameSecret(req.bearer, config.exportKey);
  }

  // Reads a counter without adding to it.
  async function overLimit(key, windowMs, max) {
    const now = clock().getTime();
    const record = await store.get(key);
    if (!record || now - record.start >= windowMs || record.count < max) {
      return null;
    }
    return Math.max(1, Math.ceil((record.start + windowMs - now) / 1000));
  }

  // Wrong keys are counted per connection, and a connection over the limit is
  // refused before its key is even compared, so guessing cannot go on.
  async function ownerGate(req, method) {
    if (!store || !config.exportKey || !secret) {
      return json(HTTP.NOT_CONFIGURED, { ok: false, reason: 'not_configured' });
    }
    if (req.method !== method) {
      return json(HTTP.METHOD_NOT_ALLOWED, { ok: false, reason: 'wrong_method' }, { allow: method });
    }
    const failures = rateKey('ip', `owner:${req.ip}`);
    const windowMs = limits.OWNER_FAIL_WINDOW_MINUTES * MINUTE_MS;
    const retryAfter = await overLimit(failures, windowMs, limits.OWNER_FAIL_MAX);
    if (retryAfter) {
      return json(HTTP.TOO_MANY_REQUESTS, { ok: false, reason: 'slow_down' }, { 'retry-after': String(retryAfter) });
    }
    if (!hasOwnerKey(req)) {
      await allow(failures, windowMs, limits.OWNER_FAIL_MAX);
      return json(HTTP.FORBIDDEN, { ok: false, reason: 'bad_key' });
    }
    return null;
  }

  async function cleanUp() {
    const now = clock().getTime();
    const removed = { pending: 0, rate: 0 };
    for (const item of await store.list(KEYS.pendingPrefix)) {
      if (now - item.savedAt.getTime() > limits.PENDING_KEEP_DAYS * DAY_MS) {
        await store.del(item.key);
        removed.pending += 1;
      }
    }
    for (const item of await store.list(KEYS.ratePrefix)) {
      if (now - item.savedAt.getTime() > limits.RATE_KEEP_DAYS * DAY_MS) {
        await store.del(item.key);
        removed.rate += 1;
      }
    }
    return removed;
  }

  return {
    async subscribe(req) {
      // The page asks this before it shows the form, so nobody types an
      // address into a form that can save nothing.
      if (req.method === 'GET') {
        return json(HTTP.OK, { ok: true, open: signupReady }, STATUS_CACHE);
      }
      if (req.method !== 'POST') {
        return json(HTTP.METHOD_NOT_ALLOWED, { ok: false, reason: 'post_only' }, { allow: 'GET, POST' });
      }
      if (!signupReady) {
        return answer(req, HTTP.NOT_CONFIGURED, 'not_configured', PAGES.signupOff);
      }
      const email = cleanEmail(req.body.email);
      if (!email) {
        return answer(req, HTTP.BAD_REQUEST, 'bad_email', PAGES.badEmail);
      }
      const byIp = await allow(rateKey('ip', `signup:${req.ip}`), limits.SIGNUP_IP_WINDOW_MINUTES * MINUTE_MS, limits.SIGNUP_IP_MAX);
      const byDay = byIp.allowed
        ? await allow(`${KEYS.ratePrefix}day/${clock().toISOString().slice(0, 10)}.json`, DAY_MS, limits.SIGNUP_DAILY_MAX)
        : byIp;
      if (!byDay.allowed) {
        return answer(req, HTTP.TOO_MANY_REQUESTS, 'slow_down', PAGES.slowDown, { 'retry-after': String(byDay.retryAfter) });
      }

      // From here a new address, a waiting one and a confirmed one take the
      // same steps (one read, one write, at most one email) and get the same
      // answer, so neither the reply nor its timing says who is on the list.
      const id = emailId(email);
      const confirmed = await store.get(KEYS.confirmed(id));
      if (confirmed) {
        await store.put(KEYS.confirmed(id), confirmed);
      } else {
        await store.put(KEYS.pending(id), { email, requested_at: clock().toISOString() });
      }
      const mayMail = await allow(rateKey('mail', id), limits.MAIL_PER_ADDRESS_WINDOW_HOURS * HOUR_MS, limits.MAIL_PER_ADDRESS_MAX);
      if (mayMail.allowed) {
        const message = confirmed
          ? alreadyMessage({ to: email, unsubscribeUrl: unsubscribeUrl(id), siteUrl: config.siteUrl })
          : confirmMessage({ to: email, confirmUrl: confirmUrl(id), siteUrl: config.siteUrl });
        try {
          await mailer.send(message);
        } catch (error) {
          console.error('sign-up mail failed:', error.message);
          // A send that failed used none of the address's allowance, so the
          // reader can try again as soon as the mail provider is back.
          await store.del(rateKey('mail', id));
          return answer(req, HTTP.NOT_CONFIGURED, 'try_later', PAGES.tryLater);
        }
      }
      return answer(req, HTTP.OK, null, PAGES.checkInbox);
    },

    async confirm(req) {
      if (!signupReady) {
        return html(HTTP.NOT_CONFIGURED, page(PAGES.signupOff));
      }
      const token = req.query.token || req.body.token;
      const check = verifyToken(secret, token, PURPOSE_CONFIRM, clock());
      if (!check.ok) {
        return html(check.reason === 'expired' ? HTTP.GONE : HTTP.BAD_REQUEST, page(PAGES.linkExpired));
      }
      // Opening the link only shows a button. Mail scanners open links, and a
      // scanner must not be able to confirm for the reader.
      if (req.method === 'GET' || req.method === 'HEAD') {
        return html(HTTP.OK, confirmStep(token));
      }
      if (req.method !== 'POST') {
        return html(HTTP.METHOD_NOT_ALLOWED, page(PAGES.linkExpired), { allow: 'GET, POST' });
      }
      const pending = await store.get(KEYS.pending(check.id));
      if (!pending) {
        const already = await store.get(KEYS.confirmed(check.id));
        return already ? html(HTTP.OK, page(PAGES.alreadyConfirmed)) : html(HTTP.GONE, page(PAGES.linkExpired));
      }
      await store.put(KEYS.confirmed(check.id), {
        email: pending.email,
        requested_at: pending.requested_at,
        confirmed_at: clock().toISOString(),
      });
      await store.del(KEYS.pending(check.id));
      return html(HTTP.OK, page(PAGES.confirmed));
    },

    async unsubscribe(req) {
      if (!store || !secret) {
        return html(HTTP.NOT_CONFIGURED, page(PAGES.signupOff));
      }
      const token = req.query.token || req.body.token;
      const check = verifyToken(secret, token, PURPOSE_UNSUBSCRIBE, clock());
      if (!check.ok) {
        return html(HTTP.BAD_REQUEST, page(PAGES.badUnsubscribe));
      }
      if (req.method === 'GET' || req.method === 'HEAD') {
        return html(HTTP.OK, unsubscribeStep(token));
      }
      if (req.method !== 'POST') {
        return html(HTTP.METHOD_NOT_ALLOWED, page(PAGES.badUnsubscribe), { allow: 'GET, POST' });
      }
      // A mail app's one-click request and the button on the page both land
      // here, and doing it twice is harmless.
      await store.del(KEYS.confirmed(check.id));
      await store.del(KEYS.pending(check.id));
      await store.del(`${KEYS.legacyPrefix}${check.id}.json`);
      return html(HTTP.OK, page(PAGES.unsubscribed));
    },

    // The weekly send reads the list here. It also runs the clean-up, so
    // stale records go once a week without a second scheduled job.
    async subscribers(req) {
      const refused = await ownerGate(req, 'GET');
      if (refused) {
        return refused;
      }
      const removed = await cleanUp();
      const subscribers = [];
      for (const item of await store.list(KEYS.confirmedPrefix)) {
        const record = await store.get(item.key);
        if (record && cleanEmail(record.email)) {
          subscribers.push({ email: record.email, unsubscribe_url: unsubscribeUrl(emailId(record.email)) });
        }
      }
      return json(HTTP.OK, { ok: true, count: subscribers.length, subscribers, removed });
    },

    async stats(req) {
      const refused = await ownerGate(req, 'GET');
      if (refused) {
        return refused;
      }
      const now = clock().getTime();
      const pending = (await store.list(KEYS.pendingPrefix)).filter((item) => now - item.savedAt.getTime() <= limits.PENDING_KEEP_DAYS * DAY_MS);
      return json(HTTP.OK, {
        ok: true,
        confirmed: (await store.list(KEYS.confirmedPrefix)).length,
        waiting_to_confirm: pending.length,
        legacy_unconfirmed: (await store.list(KEYS.legacyPrefix)).length,
        counted_at: clock().toISOString(),
      });
    },

    // Moves sign-ups saved before confirmation existed into the waiting list
    // and asks each one to confirm. The owner runs it by hand, once.
    async reconfirm(req) {
      const refused = await ownerGate(req, 'POST');
      if (refused) {
        return refused;
      }
      if (!mailer) {
        return json(HTTP.NOT_CONFIGURED, { ok: false, reason: 'not_configured' });
      }
      const legacy = await store.list(KEYS.legacyPrefix);
      let asked = 0;
      for (const item of legacy.slice(0, limits.RECONFIRM_BATCH)) {
        const record = await store.get(item.key);
        const email = record ? cleanEmail(record.email) : null;
        if (email && !(await store.get(KEYS.confirmed(emailId(email))))) {
          const id = emailId(email);
          await store.put(KEYS.pending(id), { email, requested_at: clock().toISOString() });
          await mailer.send(confirmMessage({ to: email, confirmUrl: confirmUrl(id), siteUrl: config.siteUrl }));
          asked += 1;
        }
        await store.del(item.key);
      }
      return json(HTTP.OK, { ok: true, asked, remaining: Math.max(0, legacy.length - limits.RECONFIRM_BATCH) });
    },

    async contact(req) {
      const contactReady = Boolean(store && mailer && secret && config.contactEmail);
      // Asked by the page before it shows the form, as for sign-up.
      if (req.method === 'GET') {
        return json(HTTP.OK, { ok: true, open: contactReady }, STATUS_CACHE);
      }
      if (req.method !== 'POST') {
        return json(HTTP.METHOD_NOT_ALLOWED, { ok: false, reason: 'post_only' }, { allow: 'GET, POST' });
      }
      if (!contactReady) {
        return answer(req, HTTP.NOT_CONFIGURED, 'not_configured', PAGES.contactOff);
      }
      const email = cleanEmail(req.body.email);
      const message = typeof req.body.message === 'string' ? req.body.message.trim().slice(0, limits.MAX_MESSAGE_CHARS) : '';
      if (!email || !message) {
        return answer(req, HTTP.BAD_REQUEST, 'bad_form', PAGES.contactBad);
      }
      const byIp = await allow(rateKey('ip', `contact:${req.ip}`), limits.CONTACT_IP_WINDOW_MINUTES * MINUTE_MS, limits.CONTACT_IP_MAX);
      if (!byIp.allowed) {
        return answer(req, HTTP.TOO_MANY_REQUESTS, 'slow_down', PAGES.slowDown, { 'retry-after': String(byIp.retryAfter) });
      }
      const topic = Object.hasOwn(TOPICS, req.body.topic) ? req.body.topic : 'sponsor';
      try {
        await mailer.send(contactMessage({
          to: config.contactEmail,
          topic,
          name: cleanLine(req.body.name, limits.MAX_NAME_CHARS),
          organisation: cleanLine(req.body.organisation, limits.MAX_NAME_CHARS),
          email,
          message,
        }));
      } catch (error) {
        console.error('contact mail failed:', error.message);
        return answer(req, HTTP.NOT_CONFIGURED, 'try_later', PAGES.tryLater);
      }
      return answer(req, HTTP.OK, null, PAGES.contactSent);
    },
  };
}
