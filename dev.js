// A local stand-in for the host, for trying the site by hand:
//   node dev.js            then open http://127.0.0.1:4173
// It serves public/ the way the host does (clean URLs) and runs the real API
// code against storage kept in memory. No email leaves this machine: each
// message the site would send is printed in this terminal, links included.
// Everything is forgotten when you stop it.

import { createServer } from 'node:http';
import { readFile } from 'node:fs/promises';
import { extname, join, normalize, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { makeHandler } from './lib/http.js';
import { MAX_BODY_CHARS } from './lib/limits.js';
import { memoryStore } from './lib/store.js';

const HOST = '127.0.0.1';
const PORT = Number(process.env.PORT || 4173);
const PUBLIC = resolve(fileURLToPath(new URL('./public', import.meta.url)));
const ROUTES = ['subscribe', 'confirm', 'unsubscribe', 'subscribers', 'stats', 'reconfirm', 'contact'];
const DEV_OWNER_KEY = 'dev-owner-key';
const NOT_FOUND = 404;
const TYPES = {
  '.html': 'text/html; charset=utf-8',
  '.xml': 'application/xml; charset=utf-8',
  '.txt': 'text/plain; charset=utf-8',
  '.md': 'text/markdown; charset=utf-8',
  '.json': 'application/json',
  '.jpg': 'image/jpeg',
  '.png': 'image/png',
  '.ics': 'text/calendar; charset=utf-8',
};

const site = `http://${HOST}:${PORT}`;
const printingMailer = {
  async send(message) {
    console.log(`\n--- email to ${message.to} ---\nSubject: ${message.subject}`);
    for (const [name, value] of Object.entries(message.headers || {})) {
      console.log(`${name}: ${value}`);
    }
    console.log(`\n${message.text}\n--- end ---\n`);
  },
};
const deps = {
  store: memoryStore(() => new Date()),
  // SIGNUP=off node dev.js shows the site as it is before a mail provider is set up.
  mailer: process.env.SIGNUP === 'off' ? null : printingMailer,
  clock: () => new Date(),
  config: { siteUrl: site, linkSecret: 'dev-only-signing-secret', exportKey: DEV_OWNER_KEY, contactEmail: process.env.SIGNUP === 'off' ? '' : 'owner@dev.invalid' },
};
const handlers = Object.fromEntries(ROUTES.map((route) => [route, makeHandler(route, deps)]));

function readBody(req) {
  return new Promise((done) => {
    let text = '';
    req.on('data', (chunk) => {
      if (text.length <= MAX_BODY_CHARS) {
        text += chunk;
      }
    });
    req.on('end', () => done(text));
  });
}

// The handlers are written for the host's response object, which has
// status(), json() and send() on top of Node's own.
function hostResponse(res) {
  return {
    setHeader: (name, value) => res.setHeader(name, value),
    status(code) {
      res.statusCode = code;
      return this;
    },
    json: (body) => {
      res.setHeader('content-type', 'application/json');
      res.end(JSON.stringify(body));
    },
    send: (body) => res.end(body),
  };
}

async function serveFile(pathname, res) {
  const clean = normalize(decodeURIComponent(pathname)).replace(/^(\.\.[/\\])+/, '');
  const base = join(PUBLIC, clean);
  if (!base.startsWith(PUBLIC)) {
    res.writeHead(NOT_FOUND).end('Not found');
    return;
  }
  const tries = clean.endsWith('/') ? [join(base, 'index.html')] : [base, `${base}.html`];
  for (const file of tries) {
    try {
      const data = await readFile(file);
      res.writeHead(200, { 'content-type': TYPES[extname(file)] || 'application/octet-stream' }).end(data);
      return;
    } catch {
      // try the next spelling of the path
    }
  }
  res.writeHead(NOT_FOUND, { 'content-type': 'text/plain; charset=utf-8' }).end('Not found');
}

const server = createServer(async (req, res) => {
  const url = new URL(req.url, site);
  const route = /^\/api\/(\w+)$/.exec(url.pathname);
  if (route && handlers[route[1]]) {
    req.body = await readBody(req);
    await handlers[route[1]](req, hostResponse(res));
    return;
  }
  await serveFile(url.pathname, res);
});

server.listen(PORT, HOST, () => {
  console.log(`Causeway Weekly dev site: ${site}`);
  console.log(`Owner counter: ${site}/owner with the key ${DEV_OWNER_KEY}`);
  console.log('Emails are printed here, never sent.');
});
