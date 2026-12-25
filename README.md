# Causeway Weekly

A Sunday briefing for people who cross between Johor Bahru and Singapore. The home page answers one question on a phone screen: how risky is this weekend, in each direction? Below that it lists the public and school holidays and the rule changes of the next four weeks, each with its source and the date it was last checked.

Live: https://causeway-weekly.vercel.app

## Try it on your own machine

```
python3 build.py      # needs requests and pillow; fetches cameras, holidays and the ringgit rate
node dev.js           # then open http://127.0.0.1:4173
```

`dev.js` serves `public/` and runs the real sign-up code with storage kept in memory. It sends no email. Each message the site would send is printed in the terminal, so you can sign up, copy the confirm link from the terminal, confirm, open `/owner` with the key the terminal shows, and unsubscribe.

## Tests

```
node --test 'tests/js/*.test.js'              # sign-up, confirm, unsubscribe, limits, contact
python3 -m unittest discover -s tests         # risk rule, pages, email, send.py
node tests/browser/check.mjs /tmp/shots       # real browser, three screen sizes, full sign-up flow
```

No test sends email or touches live storage. The JavaScript tests use an in-memory store and mailer from `lib/store.js` and `lib/mail.js`.

## How an issue is built

`build.py` writes the whole site into `public/` and the email into `email/`. It first reads the live site's `/issues/issues.json` and stops if the live site has published an issue this checkout lacks, because issue numbers and the "issues published" figure are counted from the local archive. Pull `main` and build again. `PORTING.md` has the publishing steps. The GitHub Action in `.github/workflows/weekly.yml` runs it every Sunday at 6 pm Singapore time, commits `public/`, opens a GitHub issue whose body is the newsletter (GitHub emails that to the owner), and then runs `send.py`.

### The risk level

The level is a calendar rule. It counts known crowd-makers on each day: weekends, public holidays and school holidays on both sides. An official heavy-traffic advisory outranks the count: an entry under `advisories` in `data/facts.json` that carries a `level` lifts every day it covers to that level in both directions. The rule never measures traffic and the site never shows a queue time or a prediction of one. The points are named constants at the top of `build.py` (`WEEKEND_SCORE`, `EVE_SCORE` and so on), and the "How the risk level works" section of the home page is generated from the same constants, so the page and the code can't drift apart.

### Facts live in one file

`data/facts.json` holds school holidays, public holidays, official advisories, rule changes and standing rules. Every entry has a `source`, a `source_name` and a `checked` date, and the page prints all three. Public holidays listed there win over the Google holiday calendars, which fill in only the dates no official list covers yet. Those are marked "Not yet on an official list" on the page.

A fact with no source on a `.gov.sg` or `.gov.my` site is known only from the news. The page tags it "News report" and prints "Reported by" in place of "Source", and a test requires its text to say who said it.

To fix a fact, edit the entry, set `checked` to the day you read the source, and rebuild.

## Calendar

Each build writes `public/calendar.ics`: one all-day entry for every day of the next two weeks above Low, for the far-off High days, and for each rule change that has a date. A reader subscribes once from the home page (`webcal://` link) and their calendar app fetches each new build. An entry's id is its date, or its date and title for a rule, so a rebuild updates entries in place. It needs no settings and no account, so it works while email sign-up is closed.

## Email sign-up

`GET /api/subscribe` answers `{"ok": true, "open": true}` when storage, the mail key, the sender and the signing secret are all set, and `"open": false` otherwise. The home page asks it on load. While sign-up is closed, the form is replaced by a sentence that says so and the calendar moves to first place. `SIGNUP=off node dev.js` shows that state locally.


1. A reader types an address. `api/subscribe.js` saves it as pending and emails a signed link that works for 48 hours.
2. Opening the link shows a button. Pressing it confirms the address. Opening alone confirms nothing, so a mail scanner can't sign anyone up.
3. Every issue carries a visible unsubscribe link plus the `List-Unsubscribe` and `List-Unsubscribe-Post` headers, so mail apps can show their own unsubscribe button. One POST to that link deletes the reader's record.

The sign-up form gives the same answer whether an address is new, pending or already confirmed. Limits per connection and per address are in `lib/limits.js`, and the privacy page reads its numbers from that file.

Addresses collected before confirmation existed sit under `subs/` in storage and are never mailed. To invite them once, send `POST /api/reconfirm` with the owner key as a bearer token. Each call mails 50 confirm links and reports how many remain.

## Settings

All settings are environment variables. None has a value in the code.

| Setting | Where | What it does |
|---|---|---|
| `LINK_SIGNING_SECRET` | host | Signs confirm and unsubscribe links. Use a long random value. Changing it breaks every link already sent. |
| `BLOB_READ_WRITE_TOKEN` | host | File storage for the list. Without it the form says sign-up is off. |
| `RESEND_API_KEY` | host and Action | Mail provider key. The host sends confirm emails, the Action sends issues. |
| `FROM_EMAIL` | host and Action | Sender of every email. |
| `EXPORT_KEY` | host and Action | Owner key for the list, the counter and reconfirm. Use a long random value. Sent as a bearer header, never in a URL. Twenty wrong keys from one connection block that connection for 15 minutes. |
| `CONTACT_EMAIL` | host | Where sponsor enquiries and privacy requests go. Without it the contact form says it's off. |
| `SITE_URL` | host and Action | Only if the site moves off the default address. |
| `SPONSOR_PAYMENT_URL` | Action | Optional. See "Money". |
| `MAIL_POSTAL_ADDRESS` | Action | Optional. A postal address added to the footer of each issue. |

## Owner counter

Open `/owner` and paste `EXPORT_KEY`. The page shows confirmed readers, addresses waiting to confirm and old unconfirmed sign-ups. The same numbers come from `GET /api/stats` with the key as a bearer token.

## Money

One sponsor slot per issue, plain text, S$200. `/sponsor` explains the slot and has a contact form that emails `CONTACT_EMAIL`. The page shows only figures the site counts itself: issues published, and confirmed readers once there are any.

To run a sponsor, add an entry to `data/sponsors.json`:

```
[{"issue": "2027-01-10", "name": "Business name", "line": "Two plain lines.", "url": "https://example.com", "link_text": "See the offer"}]
```

There is no payment code. The one place a payment step could go is `SPONSOR_PAYMENT_URL` in `build.py`: set it to a hosted checkout link and the sponsor page shows a "Pay for a booked slot" button.

Natural buyers: JB money changers, clinics and dentists, car insurers (a Singapore VEP needs Singapore cover), e-hailing operators, malls and property developers selling to commuters.
