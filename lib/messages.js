// The emails the site itself sends: the confirmation request, the note to
// someone who is already on the list, and a contact-form message to the owner.

import { CONFIRM_LINK_HOURS } from './limits.js';
import { esc } from './pages.js';

const SITE_NAME = 'Causeway Weekly';
export const ONE_CLICK = 'List-Unsubscribe=One-Click';

export function unsubscribeHeaders(url) {
  return { 'List-Unsubscribe': `<${url}>`, 'List-Unsubscribe-Post': ONE_CLICK };
}

function shell(inner) {
  return `<div style="font:16px/1.55 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#14201b;max-width:520px">${inner}</div>`;
}

export function confirmMessage({ to, confirmUrl, siteUrl }) {
  const text = [
    `Someone, probably you, asked to get ${SITE_NAME} at this address.`,
    '',
    `Confirm within ${CONFIRM_LINK_HOURS} hours:`,
    confirmUrl,
    '',
    "If it wasn't you, ignore this email. Without a confirmation we send nothing more and delete the address.",
    '',
    `${SITE_NAME}, ${siteUrl}`,
  ].join('\n');
  const html = shell(`<p>Someone, probably you, asked to get ${SITE_NAME} at this address.</p>
<p><a href="${esc(confirmUrl)}" style="display:inline-block;background:#0b5a3c;color:#ffffff;padding:12px 18px;border-radius:8px;text-decoration:none;font-weight:bold">Confirm my sign-up</a></p>
<p>The link works for ${CONFIRM_LINK_HOURS} hours. If it wasn't you, ignore this email. Without a confirmation we send nothing more and delete the address.</p>
<p style="color:#55615b;font-size:14px">${SITE_NAME}, <a href="${esc(siteUrl)}" style="color:#0b5a3c">${esc(siteUrl)}</a></p>`);
  return { to, subject: `Confirm your ${SITE_NAME} sign-up`, text, html };
}

export function alreadyMessage({ to, unsubscribeUrl, siteUrl }) {
  const text = [
    `Someone, probably you, signed up for ${SITE_NAME} with this address. It's already on the list, so there's nothing more to do.`,
    '',
    'To stop the Sunday email instead, unsubscribe here:',
    unsubscribeUrl,
    '',
    `${SITE_NAME}, ${siteUrl}`,
  ].join('\n');
  const html = shell(`<p>Someone, probably you, signed up for ${SITE_NAME} with this address. It's already on the list, so there's nothing more to do.</p>
<p>To stop the Sunday email instead, <a href="${esc(unsubscribeUrl)}" style="color:#0b5a3c">unsubscribe here</a>.</p>
<p style="color:#55615b;font-size:14px">${SITE_NAME}, <a href="${esc(siteUrl)}" style="color:#0b5a3c">${esc(siteUrl)}</a></p>`);
  return { to, subject: `You're already on the ${SITE_NAME} list`, text, html, headers: unsubscribeHeaders(unsubscribeUrl) };
}

export const TOPICS = { sponsor: 'Sponsor enquiry', privacy: 'Privacy request', correction: 'Correction' };

export function contactMessage({ to, topic, name, organisation, email, message }) {
  const text = [
    `${TOPICS[topic]} from the ${SITE_NAME} contact form.`,
    '',
    `Name: ${name || 'not given'}`,
    `Organisation: ${organisation || 'not given'}`,
    `Reply to: ${email}`,
    '',
    message,
  ].join('\n');
  return { to, subject: `${SITE_NAME}: ${TOPICS[topic].toLowerCase()}`, text, replyTo: email };
}
