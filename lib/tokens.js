import { createHash, createHmac, timingSafeEqual } from 'node:crypto';

export const PURPOSE_CONFIRM = 'confirm';
export const PURPOSE_UNSUBSCRIBE = 'unsub';
const MAX_TOKEN_CHARS = 400;

// The id that names a subscriber in storage and inside links, so a link
// never carries the address itself.
export function emailId(email) {
  return createHash('sha256').update(email).digest('hex');
}

export function keyedHash(secret, value) {
  return createHmac('sha256', secret).update(value).digest('hex').slice(0, 32);
}

function signature(secret, payload) {
  return createHmac('sha256', secret).update(payload).digest('base64url');
}

// A token is "<payload>.<signature>". The payload names the purpose, the
// subscriber id and, for links that must expire, the expiry time in seconds.
export function signToken(secret, { purpose, id, expires = null }) {
  const payload = Buffer.from(JSON.stringify({ p: purpose, i: id, e: expires })).toString('base64url');
  return `${payload}.${signature(secret, payload)}`;
}

export function verifyToken(secret, token, purpose, now) {
  if (typeof token !== 'string' || token.length > MAX_TOKEN_CHARS) {
    return { ok: false, reason: 'bad' };
  }
  const [payload, given, extra] = token.split('.');
  if (!payload || !given || extra !== undefined) {
    return { ok: false, reason: 'bad' };
  }
  const expected = Buffer.from(signature(secret, payload));
  const actual = Buffer.from(given);
  if (expected.length !== actual.length || !timingSafeEqual(expected, actual)) {
    return { ok: false, reason: 'bad' };
  }
  let data;
  try {
    data = JSON.parse(Buffer.from(payload, 'base64url').toString());
  } catch {
    return { ok: false, reason: 'bad' };
  }
  if (data.p !== purpose || typeof data.i !== 'string') {
    return { ok: false, reason: 'bad' };
  }
  if (data.e !== null && now.getTime() / 1000 > data.e) {
    return { ok: false, reason: 'expired', id: data.i };
  }
  return { ok: true, id: data.i };
}

export function sameSecret(a, b) {
  const left = createHash('sha256').update(String(a)).digest();
  const right = createHash('sha256').update(String(b)).digest();
  return timingSafeEqual(left, right);
}
