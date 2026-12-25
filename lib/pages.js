// The few pages the API answers with: the confirm and unsubscribe steps and
// the replies to a form sent without JavaScript. They sit in the same frame as
// the pages build.py writes: the header, the colours and the footer links are
// copied from its page shell, so a reader who moves between the two sees
// nothing jump. tests/js/frame.test.js fails when the two headers differ.

import { CONFIRM_LINK_HOURS, SIGNUP_IP_WINDOW_MINUTES } from './limits.js';

const SITE_NAME = 'Causeway Weekly';
// The same small sign as the site pages. Without it a browser asks the host
// for /favicon.ico, which does not exist.
const ICON = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%230b5a3c'/%3E%3Crect x='3.5' y='3.5' width='25' height='25' rx='4.5' fill='none' stroke='%23fff' stroke-width='1.6'/%3E%3Cpath d='M8 20h16' stroke='%23f2c230' stroke-width='3' stroke-linecap='round'/%3E%3Cpath d='M8 13h16' stroke='%23fff' stroke-width='3' stroke-linecap='round'/%3E%3C/svg%3E";
const BRAND_MARK = '<svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="7" fill="#0b5a3c"/><rect x="3.5" y="3.5" width="25" height="25" rx="4.5" fill="none" stroke="#fff" stroke-width="1.6"/><path d="M8 20h16" stroke="#f2c230" stroke-width="3" stroke-linecap="round"/><path d="M8 13h16" stroke="#fff" stroke-width="3" stroke-linecap="round"/></svg>';
const HEADER = `<header class="top"><div class="wrap"><a class="brand" href="/">${BRAND_MARK}${SITE_NAME}</a>
<nav aria-label="Main"><a href="/#latest">Weekend</a><a href="/#holidays">Holidays</a><a href="/#rules">Rules</a><a href="/#archive">Archive</a><a href="/sponsor">Sponsor</a></nav></div></header>`;
const FOOTER = '<footer><div class="wrap"><nav aria-label="Footer"><a href="/#method">How the risk level works</a><a href="/privacy">Privacy</a><a href="/sponsor">Sponsor</a><a href="/feed.xml">RSS</a></nav></div></footer>';

export function esc(value) {
  return String(value).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

const STYLE = `
:root{--paper:#f6f4ee;--card:#ffffff;--ink:#14201b;--muted:#55615b;--line:#d8d4c7;--sign:#0b5a3c;--sign-deep:#084a31}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font:17px/1.55 ui-sans-serif,-apple-system,"Segoe UI",Inter,Roboto,Helvetica,Arial,sans-serif}
a{color:var(--sign);text-underline-offset:2px}a:hover{color:var(--sign-deep)}
:focus-visible{outline:3px solid var(--ink);outline-offset:3px;border-radius:4px}
.skip{position:absolute;left:-999px;top:8px;background:var(--ink);color:#fff;padding:10px 14px;border-radius:8px;z-index:5}.skip:focus{left:8px}
.wrap{max-width:1080px;margin:0 auto;padding:0 16px}
header.top{background:var(--card);border-bottom:1px solid var(--line)}
header.top .wrap{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0 18px;padding-top:4px;padding-bottom:4px}
.brand{font-weight:800;font-size:19px;letter-spacing:-.01em;color:var(--ink);text-decoration:none;padding:10px 0;display:inline-flex;align-items:center;gap:9px}
nav{display:flex;flex-wrap:wrap;gap:0 11px}
nav a{font-size:14.5px;font-weight:600;color:var(--muted);text-decoration:none;padding:11px 0;min-height:44px;display:inline-flex;align-items:center}
nav a:hover{color:var(--ink);text-decoration:underline}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:20px 16px;max-width:560px;margin-top:22px}
.card>:last-child{margin-bottom:0}
h1{font-size:26px;line-height:1.2;margin:0 0 12px;letter-spacing:-.01em}p{margin:0 0 14px}
button{background:var(--sign);color:#fff;border:0;border-radius:10px;padding:12px 18px;font:inherit;font-weight:800;cursor:pointer;min-height:48px}
button:hover{background:var(--sign-deep)}
footer{border-top:1px solid var(--line);margin-top:56px;padding:24px 0 44px;background:var(--card)}
@media(min-width:560px){nav{gap:0 18px}nav a{font-size:15px}.card{padding:22px}}
`;

export function page({ title, heading, paragraphs = [], action = null }) {
  const body = paragraphs.map((p) => `<p>${p}</p>`).join('');
  const form = action
    ? `<form method="post" action="${esc(action.url)}"><input type="hidden" name="token" value="${esc(action.token)}"><button type="submit">${esc(action.label)}</button></form>`
    : '';
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><meta name="referrer" content="no-referrer">
<title>${esc(title)} | ${SITE_NAME}</title><meta name="theme-color" content="#0b5a3c"><link rel="icon" href="${ICON}"><style>${STYLE}</style></head>
<body>
<a class="skip" href="#main">Skip to content</a>
${HEADER}
<main class="wrap" id="main">
<div class="card"><h1>${esc(heading)}</h1>${body}${form}</div>
</main>
${FOOTER}
</body></html>`;
}

export const PAGES = {
  signupOff: {
    title: 'Sign-up is off',
    heading: "The Sunday email isn't open yet",
    paragraphs: ['Nothing was saved. Until it opens, add the <a href="/#subscribe">calendar</a> for the risk days and rule changes, or follow the <a href="/feed.xml">RSS feed</a> for every issue.'],
  },
  badEmail: {
    title: 'Check the address',
    heading: "That email address doesn't look right",
    paragraphs: ['Go back, check it, and try again. Nothing was saved.'],
  },
  slowDown: {
    title: 'Too many tries',
    heading: 'Too many tries from this connection',
    paragraphs: [`Wait ${SIGNUP_IP_WINDOW_MINUTES} minutes, then try again.`],
  },
  tryLater: {
    title: 'Try again later',
    heading: "We couldn't send the email just now",
    paragraphs: ['Try again in a few minutes.'],
  },
  checkInbox: {
    title: 'Check your inbox',
    heading: 'Check your inbox',
    paragraphs: [
      `If that address can receive mail, a message from us is on its way. Open it and confirm within ${CONFIRM_LINK_HOURS} hours to start getting the Sunday issue.`,
      "No email after a few minutes? Check the spam folder, then sign up again.",
    ],
  },
  linkExpired: {
    title: 'Link expired',
    heading: "This link has expired or isn't valid",
    paragraphs: [`Confirmation links last ${CONFIRM_LINK_HOURS} hours. <a href="/#subscribe">Sign up again</a> to get a new one.`],
  },
  confirmed: {
    title: "You're on the list",
    heading: "You're on the list",
    paragraphs: ['The next issue arrives on Sunday evening, Singapore time. Every issue has an unsubscribe link that works in one click.'],
  },
  alreadyConfirmed: {
    title: 'Already confirmed',
    heading: "You're already on the list",
    paragraphs: ['Nothing more to do. The next issue arrives on Sunday evening, Singapore time.'],
  },
  badUnsubscribe: {
    title: "Link isn't valid",
    heading: "This unsubscribe link isn't valid",
    paragraphs: ['Use the unsubscribe link in the most recent issue you got. It works without signing in.'],
  },
  unsubscribed: {
    title: 'Unsubscribed',
    heading: "You're off the list",
    paragraphs: ["We've deleted your address. You won't get another issue. Changed your mind? <a href=\"/#subscribe\">Sign up again</a> any time."],
  },
  contactOff: {
    title: 'Contact form is off',
    heading: "The contact form isn't switched on yet",
    paragraphs: ['Nothing was sent. Try again another day.'],
  },
  contactBad: {
    title: 'Check the form',
    heading: 'Something in the form needs fixing',
    paragraphs: ['Add a working email address and a message, then send it again. Nothing was sent.'],
  },
  contactSent: {
    title: 'Message sent',
    heading: 'Message sent',
    paragraphs: ["It went straight to the owner's inbox. You'll get a reply at the address you gave."],
  },
};

export function confirmStep(token) {
  return page({
    title: 'Confirm your sign-up',
    heading: 'Get Causeway Weekly by email every Sunday evening?',
    action: { url: '/api/confirm', token, label: 'Yes, send me the Sunday issue' },
  });
}

export function unsubscribeStep(token) {
  return page({
    title: 'Unsubscribe',
    heading: 'Stop the Sunday email?',
    paragraphs: ['One tap and your address is deleted from the list.'],
    action: { url: '/api/unsubscribe', token, label: 'Unsubscribe' },
  });
}
