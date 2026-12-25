# Publishing this build

This folder, `~/code/causeway-ready`, is the version to publish. It holds the live site's full history up to issue 13 (`main` at `ee03c4c`, 20 Dec 2026) with the new code on top, on a branch named `new-build`. `public/` is exactly what `main` has.

Allow 15 minutes for the host settings and 15 minutes for the rest. The folder has no git remote, so nothing can be pushed until you add one in step 2.

## Rules that keep the archive safe

- Never copy `public/` from `~/code/causeway-next`. It lacks issues 7 to 13 and holds a test build dated 24 Dec 2026 that wrongly calls itself "Issue 7".
- Never commit a trial build. The next number comes from counting `public/issues/issues.json`, so a committed trial becomes a published issue. After `python3 build.py`, run `git checkout -- public && git clean -fdq public`.
- `build.py` stops when the live site has an issue this folder lacks. Bring in `main` and build again. Never work around it.
- A build changes one thing in old issue pages: the "Book the next issue" link moves from a public GitHub form to `/sponsor`.

## Steps

1. **Add the settings on the host (Vercel, project environment variables).** Until they're set, the sign-up form saves nothing.

   - `LINK_SIGNING_SECRET`: new, a long random value.
   - `CONTACT_EMAIL`: new, where sponsor and privacy messages go.
   - `RESEND_API_KEY` and `FROM_EMAIL`: the host now sends the confirmation email itself.
   - `EXPORT_KEY`: a long random value, the same on the host and in GitHub.
   - `BLOB_READ_WRITE_TOKEN`: check that it's there.

   In GitHub, under Settings, Secrets and variables, Actions, check that `RESEND_API_KEY`, `EXPORT_KEY` and `FROM_EMAIL` exist.

2. **Connect the folder and pick up anything new on `main`.**

   ```
   git remote add origin https://github.com/kohjunhao/causeway-weekly.git
   git fetch origin
   git merge origin/main
   ```

   If the Sunday run has published another issue, the merge brings it in and the next number moves up by one.

3. **Run the tests.** `node --test 'tests/js/*.test.js'` and `python3 -m unittest discover -s tests`.

4. **Push the branch and try the host's preview.** `git push -u origin new-build`. The preview needs the settings from step 1 switched on for Preview too. It shows the old home page, because pages change only at a build. Links in emails point to the live address, so replace the host name in the confirm link with the preview's before you open it. The preview uses live storage if it has the live `BLOB_READ_WRITE_TOKEN`, so unsubscribe your test address afterwards.

5. **Merge to `main` on a Sunday, shortly before 6 pm Singapore time.** The host deploys the new sign-up code at once, while the old home page stays up until the next build. That old page tells people "Done. The next issue lands on Sunday evening" when they still have to press the link in their email, so keep the gap short. The scheduled run then publishes the next issue and the new pages (`/sponsor`, `/privacy`, `/owner`). GitHub often starts it hours late.

   To close the gap on another day, run the "weekly issue" workflow by hand right after merging. It publishes that day and mails confirmed readers, and the Sunday run then publishes one more issue.

6. **Check the live site.** The first entry of `/issues/issues.json` is one higher than before (Issue 14 if `main` hadn't moved), `/issues/2026-11-09` opens, `/sponsor` shows the same number of issues published, and `/owner` accepts `EXPORT_KEY`.

## People already on the list

The old site saved an address the moment it was typed. Those addresses get no email until they confirm. `/owner` counts them as "old sign-ups never asked to confirm". Sending them the one-time request is your call: `POST /api/reconfirm` with the owner key mails 50 at a time.

## Undoing it

Revert the merge commit on `main`. The host redeploys the old code, which reads the old list only. Records from the new code stay in storage unused, and issues published in the meantime keep their pages and numbers.
