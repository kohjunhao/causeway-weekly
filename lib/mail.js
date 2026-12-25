// Mail behind one call, send({ to, subject, text, html, headers, replyTo }),
// so tests record messages instead of sending them.

const RESEND_SEND = 'https://api.resend.com/emails';
const HTTP_ERROR_FLOOR = 300;

export function memoryMailer() {
  const sent = [];
  return {
    sent,
    async send(message) {
      sent.push(message);
    },
  };
}

export function resendMailer({ apiKey, from, fetchImpl = fetch }) {
  return {
    async send({ to, subject, text, html, headers, replyTo }) {
      const body = { from, to: [to], subject, text };
      if (html) {
        body.html = html;
      }
      if (headers) {
        body.headers = headers;
      }
      if (replyTo) {
        body.reply_to = replyTo;
      }
      const response = await fetchImpl(RESEND_SEND, {
        method: 'POST',
        headers: { authorization: `Bearer ${apiKey}`, 'content-type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (response.status >= HTTP_ERROR_FLOOR) {
        throw new Error(`mail provider answered ${response.status}`);
      }
    },
  };
}
