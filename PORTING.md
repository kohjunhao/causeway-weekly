# Porting this build to the live site

Written 25 Dec 2026 from plain reads of https://causeway-weekly.vercel.app and the public repository github.com/kohjunhao/causeway-weekly. Nothing was fetched or merged with git.

## What to do

Port the code, data and tests onto a fresh clone of `main`. Leave `public/` exactly as `main` has it. Never copy `public/` from this folder, because it would delete seven published issues and restart the numbering at 7.

The port takes about 30 minutes of your time, plus 15 minutes on the hosting dashboard for the new settings. It costs nothing.

## What this folder is missing

This folder starts from commit `4f53a45` (9 Nov 2026, 00:34 Singapore time). `main` is at `ee03c4c` (20 Dec 2026), seven commits later. All seven are the weekly bot's "Issue" commits, and the file list of each one shows changes under `public/` only.

| Missing | Detail |
|---|---|
| Code | None. `build.py`, `send.py`, `api/`, `package.json` and the workflow on `main` are the versions this folder started from. |
| Data | None. `data/facts.json` on `main` is the version this folder started from. |
| Issues | Seven, numbers 7 to 13. See the next table. |
| Site files | `public/index.html`, `feed.xml`, `latest.md`, `latest-title.txt` and `issues/issues.json` as rewritten by each of those seven builds. |

| Issue | Page | Commit | Camera photos |
|---|---|---|---|
| 7 | `/issues/2026-11-09` | `da853a2` | 6 |
| 8 | `/issues/2026-11-15` | `ef72bd7` | 6 |
| 9 | `/issues/2026-11-22` | `16f0447` | 6 |
| 10 | `/issues/2026-11-29` | `23679dd` | 6 |
| 11 | `/issues/2026-12-06` | `1d63805` | 6 |
| 12 | `/issues/2026-12-13` | `d6eb579` | 6 |
| 13 | `/issues/2026-12-20` | `ee03c4c` | 1 (`cam-2704.jpg`) |

This folder also holds a test build dated 24 Dec 2026 that calls itself "Issue 7". The real issue 7 is dated 9 Nov. That test build must never be published.

## What goes wrong if `public/` is copied across

| Thing | In this folder | On the live site |
|---|---|---|
| Entries in `issues/issues.json` | 7 | 13 |
| Number the next build takes | 8 | 14 |
| "Issues published" on the sponsor page | 7 | would be 14 after the next build |
| Pages for issues 7 to 13 | absent | present |
| Items in `feed.xml` and `sitemap.xml` | issues 1 to 6 and the test build | issues 1 to 13 |

`build.py` gives a new issue the number "entries in `issues.json` plus one", and counts "issues published" from the same file. Both are right only when the checkout holds every published issue.

## How numbers and old pages survive

1. **Old pages are plain files that no build rewrites.** Issues 1 to 13 live in `public/issues/` on `main`. The port leaves that folder alone. The only edit `build.py` makes to an old page is to repoint its "Book the next issue" link from a public GitHub form to `/sponsor`.
2. **A stale checkout can no longer build.** `build.py` now reads `/issues/issues.json` from the live site before anything else. If the live site lists an issue the checkout lacks, the build stops with the missing dates and writes nothing. Run in this folder today it stops and names all seven. If the live site can't be read, the build prints a warning and carries on, so an outage doesn't cancel a Sunday.
3. **A test checks the archive on every run.** `tests/test_archive.py` fails if the numbers in `issues.json` have a gap or a repeat, if the list is out of date order, or if a listed issue has no page.
4. **Web addresses don't change.** Issue pages keep the address `/issues/<date>`, and the feed keeps the same link and guid for each old issue, so feed readers don't show them again.

## Steps

Work in a new clone so that no stale copy is involved. Stop at any step whose check fails.

1. Set the new settings on the host before any code arrives: `LINK_SIGNING_SECRET` (a long random value) and `CONTACT_EMAIL`. The host also needs `RESEND_API_KEY` and `FROM_EMAIL`, because the site now sends the confirmation email itself. Make sure `EXPORT_KEY` is a long random value. Until all of these are set the sign-up form answers "not switched on" and saves nothing, which is safe.
2. Clone `main` into a new folder and make a branch.
3. Copy everything from this folder except `public/`, `email/`, `.git` and `node_modules`:
   `rsync -a --exclude .git --exclude public --exclude email --exclude node_modules ~/code/causeway-next/ ./`
4. Check that the archive is untouched: `git status --short public` prints nothing, and `python3 -c "import json;print(len(json.load(open('public/issues/issues.json'))))"` prints 13.
5. Run both test suites: `node --test 'tests/js/*.test.js'` and `python3 -m unittest discover -s tests`.
6. Do a dry build: `python3 build.py`. It must print "built issue 14". Look at `public/index.html` and `public/issues/issues.json`, then throw the output away with `git checkout -- public && git clean -fdq public`.
7. Push the branch and open the host's preview of it. Sign up with your own address, confirm, open `/owner`, unsubscribe.
8. Merge to `main`. The host deploys the new sign-up code at once. The new pages (`/privacy`, `/sponsor`, `/owner`) appear with the next build.
9. Publish issue 14 in one of two ways. Merging on a Sunday before 6 pm Singapore time lets the scheduled run do it, and keeps one issue a week. Running the workflow by hand publishes issue 14 at once, dated that day, and the Sunday run then publishes issue 15.
10. Check the result: the first entry of the live `/issues/issues.json` is "Issue 14" and the file has 14 entries, `/issues/2026-11-09` still opens, and the sponsor page says 14 issues published.

## What changes for people already on the list

The old sign-up saved an address the moment it was typed, under `subs/`, and the old `send.py` mailed every one of them. After the port those addresses get no email until they confirm. `/owner` shows how many there are as "old sign-ups never asked to confirm". Sending them the one-time request is your call: `POST /api/reconfirm` with the owner key mails 50 at a time.

## The weekly workflow

Read side by side, the workflow in this folder and the live one have the same schedule, permissions, steps and commands. The only difference is three added lines that pass the optional repository variables `SITE_URL`, `SPONSOR_PAYMENT_URL` and `MAIL_POSTAL_ADDRESS`. Unset variables arrive empty and both scripts fall back to their defaults.

What the same steps now do differently comes from the scripts: `build.py` checks the live archive first, asks the site for the reader count, and writes the email to `email/`, which git ignores; `send.py` reads the list with the key in a header and mails confirmed readers only.

## Undoing it

Revert the merge commit on `main`. The host redeploys the old code, which reads `subs/` only. Records the new code wrote under `pending/`, `confirmed/` and `rate/` stay in storage unused. Issues published in the meantime keep their pages and numbers, because they're separate commits.
