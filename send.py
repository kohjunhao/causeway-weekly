#!/usr/bin/env python3
"""Send the latest issue to confirmed subscribers through Resend.

Needs RESEND_API_KEY, EXPORT_KEY and FROM_EMAIL in the environment. The weekly
workflow skips this step until those secrets exist. build.py writes the email
to email/ first; this script adds each reader's own unsubscribe link, in the
footer and in the List-Unsubscribe header, and posts one request per reader.
"""
import hashlib
import html
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).parent
EMAIL_DIR = ROOT / "email"
SITE_URL = (os.environ.get("SITE_URL") or "https://causeway-weekly.vercel.app").rstrip("/")
RESEND_SEND = "https://api.resend.com/emails"
# The provider allows 10 requests a second; this stays at half of that.
SECONDS_BETWEEN_SENDS = 0.2
KEY_HASH_LENGTH = 32
TIMEOUT = 30
HTTP_ERROR_FLOOR = 300
UNSUBSCRIBE_PLACEHOLDER = "{{UNSUBSCRIBE_URL}}"
# RFC 8058: with this header a mail app can unsubscribe the reader with one
# POST to the List-Unsubscribe address, no page and no login.
ONE_CLICK = "List-Unsubscribe=One-Click"
ERROR_NAME = re.compile(r"[a-z_]{1,60}")


class MissingUnsubscribe(Exception):
    """An email would go out without a working unsubscribe link."""


def build_messages(subscribers, sender, subject, html_body, text_body, postal_address=""):
    """One message per reader, each with that reader's unsubscribe link.

    Refuses to build anything if the issue has no place for the link or a
    reader has no link, because an email that cannot be stopped must not go.
    """
    if UNSUBSCRIBE_PLACEHOLDER not in html_body or UNSUBSCRIBE_PLACEHOLDER not in text_body:
        raise MissingUnsubscribe("the issue has no unsubscribe link placeholder")
    if postal_address:
        html_body += f'<p style="color:#55615b;font-size:13px;max-width:600px;margin:8px auto 0">{html.escape(postal_address)}</p>'
        text_body += f"\n{postal_address}"
    messages = []
    for sub in subscribers:
        link = sub.get("unsubscribe_url", "")
        if not link.startswith("https://"):
            raise MissingUnsubscribe("a subscriber has no unsubscribe link")
        messages.append({
            "from": sender,
            "to": [sub["email"]],
            "subject": subject,
            "html": html_body.replace(UNSUBSCRIBE_PLACEHOLDER, link),
            "text": text_body.replace(UNSUBSCRIBE_PLACEHOLDER, link),
            "headers": {"List-Unsubscribe": f"<{link}>", "List-Unsubscribe-Post": ONE_CLICK},
        })
    return messages


def fetch_subscribers(export_key, http_get=requests.get):
    r = http_get(f"{SITE_URL}/api/subscribers", headers={"Authorization": f"Bearer {export_key}"}, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json()["subscribers"]


def error_name(resp):
    """The provider's short error code, such as validation_error.

    The full reply can quote a reader's address, and this script's output
    lands in the workflow log of a public repository, so only the code is
    passed on. Example: {"name": "validation_error", "message": "..."}.
    """
    try:
        name = resp.json().get("name", "")
    except (ValueError, AttributeError):
        return "no error code"
    return name if isinstance(name, str) and ERROR_NAME.fullmatch(name) else "no error code"


def reader_key(issue_date, address):
    """The same for one reader and one issue however the list changes.

    The provider drops a repeated key for 24 hours, so a workflow run again
    mails nobody twice. The address is hashed because the key is logged by
    the provider. Example: issue-2026-12-27/3f1c...
    """
    digest = hashlib.sha256(address.strip().lower().encode()).hexdigest()[:KEY_HASH_LENGTH]
    return f"issue-{issue_date}/{digest}"


def send_each(messages, api_key, issue_date, http_post=requests.post, pause=lambda: time.sleep(SECONDS_BETWEEN_SENDS)):
    """Post one request per reader. Returns how many were accepted."""
    sent = 0
    for number, message in enumerate(messages, start=1):
        headers = {"Authorization": f"Bearer {api_key}", "Idempotency-Key": reader_key(issue_date, message["to"][0])}
        resp = http_post(RESEND_SEND, headers=headers, json=message, timeout=TIMEOUT)
        if resp.status_code >= HTTP_ERROR_FLOOR:
            raise RuntimeError(f"mail provider answered {resp.status_code} ({error_name(resp)}) for reader {number} of {len(messages)}")
        sent += 1
        pause()
    return sent


def main():
    api_key = os.environ["RESEND_API_KEY"]
    export_key = os.environ["EXPORT_KEY"]
    sender = os.environ["FROM_EMAIL"]
    meta = json.loads((EMAIL_DIR / "latest.json").read_text())
    html_body = (EMAIL_DIR / "latest.html").read_text()
    text_body = (EMAIL_DIR / "latest.txt").read_text()
    subscribers = fetch_subscribers(export_key)
    if not subscribers:
        print("no confirmed subscribers yet")
        return
    messages = build_messages(subscribers, sender, meta["subject"], html_body, text_body, os.environ.get("MAIL_POSTAL_ADDRESS", ""))
    try:
        sent = send_each(messages, api_key, meta["date"])
    except RuntimeError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
    print(f"sent to {sent} confirmed subscribers")


if __name__ == "__main__":
    main()
