// The few pages the API answers with: the confirm and unsubscribe steps and
// the replies to a form sent without JavaScript. The colours match build.py.

import { CONFIRM_LINK_HOURS, SIGNUP_IP_WINDOW_MINUTES } from './limits.js';

const SITE_NAME = 'Causeway Weekly';
// The same small sign as the site pages. Without it a browser asks the host
// for /favicon.ico, which does not exist.
const ICON = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%230b5a3c'/%3E%3Crect x='3.5' y='3.5' width='25' height='25' rx='4.5' fill='none' stroke='%23fff' stroke-width='1.6'/%3E%3Cpath d='M8 20h16' stroke='%23f2c230' stroke-width='3' stroke-linecap='round'/%3E%3Cpath d='M8 13h16' stroke='%23fff' stroke-width='3' stroke-linecap='round'/%3E%3C/svg%3E";

export function esc(value) {
  return String(value).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

const STYLE = `
*{box-sizing:border-box}body{margin:0;background:#f6f4ee;color:#14201b;font:17px/1.55 ui-sans-serif,-apple-system,"Segoe UI",Roboto,Helvetica,Arial,sans-serif}
main{max-width:560px;margin:0 auto;padding:28px 18px 48px}
.brand{display:inline-block;font-weight:800;color:#14201b;text-decoration:none;font-size:18px;margin-bottom:28px;border-bottom:4px solid #f2c230;padding-bottom:2px}
.card{background:#fff;border:1px solid #d8d4c7;border-radius:14px;padding:24px 22px}
h1{font-size:26px;line-height:1.2;margin:0 0 12px;letter-spacing:-.01em}p{margin:0 0 14px}
button,.btn{display:inline-block;background:#0b5a3c;color:#fff;border:0;border-radius:10px;padding:13px 20px;font:inherit;font-weight:700;cursor:pointer;text-decoration:none;min-height:48px}
a{color:#0b5a3c}:focus-visible{outline:3px solid #14201b;outline-offset:3px}
.small{font-size:14.5px;color:#55615b}
`;

export function page({ title, heading, paragraphs = [], action = null }) {
  const body = paragraphs.map((p) => `<p>${p}</p>`).join('');
  const form = action
    ? `<form method="post" action="${esc(action.url)}"><input type="hidden" name="token" value="${esc(action.token)}"><button type="submit">${esc(action.label)}</button></form>`
    : '';
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex"><meta name="referrer" content="no-referrer">
<title>${esc(title)} | ${SITE_NAME}</title><link rel="icon" href="${ICON}"><style>${STYLE}</style></head>
<body><main><a class="brand" href="/">${SITE_NAME}</a>
<div class="card"><h1>${esc(heading)}</h1>${body}${form}</div>
<p class="small" style="margin-top:18px"><a href="/">Back to this weekend's risk</a> · <a href="/privacy">What we store</a></p>
</main></body></html>`;
}

export const PAGES = {
  signupOff: {
    title: 'Sign-up is off',
    heading: "Email sign-up isn't switched on yet",
    paragraphs: ['Use the <a href="/feed.xml">RSS feed</a> for now. Nothing was saved.'],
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
    heading: 'One tap to confirm',
    paragraphs: ['Confirm that you want Causeway Weekly by email every Sunday evening.'],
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
