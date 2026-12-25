// The pages the API answers with must sit in the same frame as the pages
// build.py writes, so a reader who goes from the sign-up form to the confirm
// page sees the same header in the same place.

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

import { confirmStep, page, PAGES } from '../../lib/pages.js';

const BUILD = readFileSync(new URL('../../build.py', import.meta.url), 'utf8');

function between(text, start, end) {
  const from = text.indexOf(start);
  assert.notEqual(from, -1, `${start} is missing`);
  return text.slice(from, text.indexOf(end, from) + end.length);
}

test('the confirm page carries the same main menu as the site pages', () => {
  const menu = between(confirmStep('token'), '<nav aria-label="Main">', '</nav>');
  assert.ok(BUILD.includes(menu), 'the menu in lib/pages.js differs from the one in build.py');
});

test('the name in the header is drawn with the same sign and the same rules as on the site', () => {
  const html = page(PAGES.checkInbox);
  assert.ok(BUILD.includes(between(html, '<svg width="26"', '</svg>')));
  for (const rule of ['header.top .wrap{', '.brand{', '.wrap{', 'nav a{']) {
    const css = between(html, rule, '}');
    assert.ok(BUILD.includes(css), `the style for ${rule} differs from build.py`);
  }
});

test('every reply page has one heading and a way back through the header', () => {
  for (const spec of Object.values(PAGES)) {
    const html = page(spec);
    assert.equal(html.match(/<h1>/g).length, 1);
    assert.match(html, /<a class="brand" href="\/">/);
    assert.match(html, /<a href="\/privacy">Privacy<\/a>/);
  }
});
