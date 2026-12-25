---
name: verify
description: Check that Causeway Weekly works end to end before claiming a change is done. Runs the unit tests, builds the site, and drives the real pages and the sign-up flow in a headless browser.
---

# Verify Causeway Weekly

Run these from the repo root, one at a time. The Mac runs many sessions, so don't run them in parallel.

1. `node --test 'tests/js/*.test.js'` checks sign-up, confirm, unsubscribe, rate limits and the contact form against in-memory storage and mail.
2. `python3 -m unittest discover -s tests` checks the risk rule, the built pages, the email and `send.py`. It builds into a temp folder and uses no network.
3. `python3 build.py` rebuilds `public/` from live data (cameras, holiday calendars, ringgit rate). It needs the network. It stops with "StaleCheckout" when the live site has issues this checkout lacks. Pull `main` first, and never work around it.
4. `node tests/browser/check.mjs <folder>` starts `dev.js` on 127.0.0.1:4391 and one headless Chrome, checks every page at 360x740, 390x844 and 1280x800 (sideways scroll, overlap, contrast, console errors, requests to other sites), then signs up by keyboard, confirms from the printed email, reads the owner counter and unsubscribes. It stops both processes itself and saves screenshots in `<folder>/shots`.

Traps:

- The browser check reads `public/`, so run step 3 first after changing `build.py`.
- No command here sends email or touches live storage. `dev.js` prints emails to its terminal.
- `@vercel/blob` isn't installed locally. The live storage adapter in `lib/store.js` runs only on the host.
- Never run the GitHub workflow to test. It commits, opens an issue and mails the list.
