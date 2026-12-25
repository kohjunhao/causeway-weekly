// The thin layer between a Vercel request and app.js: it reads the request
// safely, picks the storage and mail to use, and writes the answer.

import { createApp, HTTP } from './app.js';
import { MAX_BODY_CHARS } from './limits.js';
import { resendMailer } from './mail.js';
import { blobStore } from './store.js';

const DEFAULT_SITE_URL = 'https://causeway-weekly.vercel.app';
const BEARER = /^Bearer\s+(.+)$/i;
const LOOKS_LIKE_JSON = /^\s*[{["]/;

class BadRequest extends Error {}

// Settings, all read from the environment. None has a value in the code.
//   SITE_URL              where the site is served, for links in emails
//   LINK_SIGNING_SECRET   signs confirm and unsubscribe links
//   BLOB_READ_WRITE_TOKEN storage for the list
//   RESEND_API_KEY        mail provider key
//   FROM_EMAIL            the sender of every email
//   EXPORT_KEY            the owner's key for the list, the counter and reconfirm
//   CONTACT_EMAIL         where sponsor enquiries and privacy requests go
export function readConfig(env = process.env) {
  return {
    siteUrl: (env.SITE_URL || DEFAULT_SITE_URL).replace(/\/+$/, ''),
    linkSecret: env.LINK_SIGNING_SECRET || '',
    exportKey: env.EXPORT_KEY || '',
    contactEmail: env.CONTACT_EMAIL || '',
    blobToken: env.BLOB_READ_WRITE_TOKEN || '',
    mailKey: env.RESEND_API_KEY || '',
    fromEmail: env.FROM_EMAIL || '',
  };
}

function liveDeps() {
  const config = readConfig();
  return {
    config,
    store: config.blobToken ? blobStore(config.blobToken) : null,
    mailer: config.mailKey && config.fromEmail ? resendMailer({ apiKey: config.mailKey, from: config.fromEmail }) : null,
  };
}

function header(req, name) {
  const value = req.headers ? req.headers[name] : undefined;
  return Array.isArray(value) ? value[0] : value || '';
}

function parseBody(raw, contentType) {
  if (raw === undefined || raw === null || raw === '') {
    return {};
  }
  if (Buffer.isBuffer(raw)) {
    raw = raw.toString('utf8');
  }
  if (typeof raw === 'string') {
    if (raw.length > MAX_BODY_CHARS) {
      throw new BadRequest('body too large');
    }
    if (contentType.includes('application/x-www-form-urlencoded')) {
      return Object.fromEntries(new URLSearchParams(raw));
    }
    try {
      raw = JSON.parse(raw);
    } catch {
      if (contentType.includes('json') || LOOKS_LIKE_JSON.test(raw)) {
        throw new BadRequest('body is not JSON');
      }
      // A format this API does not read. A mail app may send its one-click
      // unsubscribe as multipart form data, with the token in the address.
      return {};
    }
  }
  if (typeof raw !== 'object' || raw === null || Array.isArray(raw)) {
    throw new BadRequest('body is not an object');
  }
  return raw;
}

function readRequest(req) {
  const contentType = header(req, 'content-type').toLowerCase();
  let raw;
  try {
    // Vercel parses the body when this property is read and throws on
    // malformed JSON, so the read itself has to be guarded.
    raw = req.body;
  } catch {
    throw new BadRequest('body could not be parsed');
  }
  const url = new URL(req.url || '/', 'http://localhost');
  const query = req.query && typeof req.query === 'object' ? req.query : Object.fromEntries(url.searchParams);
  const forwarded = header(req, 'x-forwarded-for').split(',')[0].trim();
  const bearer = BEARER.exec(header(req, 'authorization'));
  return {
    method: (req.method || 'GET').toUpperCase(),
    body: parseBody(raw, contentType),
    query: Object.fromEntries(Object.entries(query).map(([key, value]) => [key, Array.isArray(value) ? value[0] : value])),
    ip: header(req, 'x-real-ip') || forwarded || 'unknown',
    bearer: bearer ? bearer[1].trim() : null,
    wantsHtml: contentType.includes('application/x-www-form-urlencoded'),
  };
}

function write(res, answer) {
  for (const [name, value] of Object.entries(answer.headers || {})) {
    res.setHeader(name, value);
  }
  res.status(answer.status);
  if (answer.html !== undefined) {
    res.setHeader('content-type', 'text/html; charset=utf-8');
    res.send(answer.html);
    return;
  }
  res.json(answer.json);
}

// makeHandler('subscribe') is what each file in api/ exports. Tests pass their
// own deps: makeHandler('subscribe', { store, mailer, clock, config }).
export function makeHandler(route, deps = null) {
  return async function handler(req, res) {
    let answer;
    try {
      const app = createApp(deps || liveDeps());
      answer = await app[route](readRequest(req));
    } catch (error) {
      if (error instanceof BadRequest) {
        answer = { status: HTTP.BAD_REQUEST, headers: { 'cache-control': 'no-store' }, json: { ok: false, reason: 'bad_request' } };
      } else {
        console.error(`${route} failed:`, error);
        answer = { status: HTTP.SERVER_ERROR, headers: { 'cache-control': 'no-store' }, json: { ok: false, reason: 'server_error' } };
      }
    }
    write(res, answer);
  };
}
