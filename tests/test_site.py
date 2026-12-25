"""The site a reader sees, built from made-up live data into a temp folder.

Nothing here touches the network or the real public/ folder.
"""
import datetime as dt
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build  # noqa: E402

D = dt.date


def live(readers=None, today=D(2026, 12, 24)):
    with mock.patch.object(build, "TODAY", today):
        sg, my, sources = {}, {}, {}
        # What the Google calendars would say, including a Johor entry for
        # 1 Jan that the federal list does not give Johor.
        my[D(2027, 1, 1)] = "New Year's Day"
        sources[("my", D(2027, 1, 1))] = build.google_source("malaysia")
        my[D(2027, 1, 14)] = "A day only the Google calendar lists"
        sources[("my", D(2027, 1, 14))] = build.google_source("malaysia")
        build.apply_fact_holidays(sg, my, sources)
    return {
        "stamp": "2026-12-24T18:00:00+08:00",
        "cams": [{"id": "2701", "name": "Woodlands Causeway, towards Johor", "file": "cam-2701.jpg", "height": 540}],
        "holidays": (sg, my, sources),
        "fx": {"rate": 3.17, "date": "2026-12-23", "week_ago": 3.16, "low": 3.15, "high": 3.2},
        "readers": readers,
    }


class Built(unittest.TestCase):
    """One build per class, shared by its tests.

    The tests only read the built folder. A test that writes into it needs a
    class, and so a build, of its own.
    """

    today = D(2026, 12, 24)
    readers = None
    old_issue = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.out = Path(tmp.name) / "public"
        (cls.out / "issues").mkdir(parents=True)
        if cls.old_issue:
            (cls.out / "issues" / "2026-11-02.html").write_text(cls.old_issue)
        for name, value in (("PUBLIC", cls.out), ("ISSUES", cls.out / "issues"), ("EMAIL_OUT", Path(tmp.name) / "email"), ("TODAY", cls.today)):
            patcher = mock.patch.object(build, name, value)
            patcher.start()
            cls.addClassCleanup(patcher.stop)
        build.build_site(live(cls.readers, cls.today))
        cls.home = (cls.out / "index.html").read_text()
        cls.issue = (cls.out / "issues" / f"{cls.today.isoformat()}.html").read_text()
        cls.sponsor = (cls.out / "sponsor.html").read_text()
        cls.privacy = (cls.out / "privacy.html").read_text()
        cls.email_html = (Path(tmp.name) / "email" / "latest.html").read_text()
        cls.email_text = (Path(tmp.name) / "email" / "latest.txt").read_text()
        cls.email_meta = json.loads((Path(tmp.name) / "email" / "latest.json").read_text())

    def every_page(self):
        return {p.name: p.read_text() for p in self.out.rglob("*") if p.suffix in {".html", ".md", ".xml", ".txt"}}


class Calendar(Built):
    """The calendar file a reader subscribes to in place of the email."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.raw = (cls.out / "calendar.ics").read_bytes()
        unfolded = cls.raw.decode().replace("\r\n ", "")
        cls.events = [dict(line.split(":", 1) for line in block.strip().split("\r\n") if ":" in line)
                      for block in unfolded.split("BEGIN:VEVENT")[1:]]

    def event_on(self, day, prefix):
        return [e for e in self.events if e["DTSTART;VALUE=DATE"] == day and e["SUMMARY"].startswith(prefix)]

    def test_every_line_ends_in_crlf_and_fits_in_75_bytes(self):
        self.assertTrue(self.raw.startswith(b"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n"))
        self.assertTrue(self.raw.endswith(b"END:VCALENDAR\r\n"))
        self.assertNotRegex(self.raw.replace(b"\r\n", b""), rb"[\r\n]")
        for line in self.raw.split(b"\r\n"):
            self.assertLessEqual(len(line), 75, line)

    def test_a_high_day_is_an_all_day_entry_with_its_reasons(self):
        (event,) = self.event_on("20261226", "Causeway")
        self.assertEqual(event["SUMMARY"], "Causeway: High jam risk both ways")
        self.assertEqual(event["DTEND;VALUE=DATE"], "20261227")
        self.assertIn("ICA expects heavy traffic", event["DESCRIPTION"])
        self.assertIn("Saturday\\, first day of the weekend", event["DESCRIPTION"])

    def test_a_low_day_gets_no_entry(self):
        low = [f for f in build.forecast(*live()["holidays"][:2])[0] if f["to_jb"] == build.LOW and f["to_sg"] == build.LOW]
        self.assertTrue(low)
        for f in low:
            self.assertEqual(self.event_on(f["date"].strftime("%Y%m%d"), "Causeway:"), [])

    def test_every_far_off_high_day_has_an_entry_however_many_there_are(self):
        sg, my, _ = live()["holidays"]
        ranges, advisories = build.school_ranges(), build.advisory_ranges()
        far = [self.today + dt.timedelta(days=i) for i in range(build.WINDOW_DAYS + 1, build.LOOKAHEAD_DAYS + 1)]
        high = [d for d in far if build.HIGH in (lambda f: (f["to_jb"], f["to_sg"]))(build.risk_day(d, sg, my, ranges, advisories))]
        self.assertGreater(len(high), build.BEYOND_MAX)
        for d in high:
            self.assertEqual(len(self.event_on(d.strftime("%Y%m%d"), "Causeway:")), 1, d)

    def test_the_card_says_how_to_add_the_calendar_on_android(self):
        box = self.home[self.home.index('id="bycalendar"'):self.home.index('id="fortnight"')]
        self.assertIn("On Android the button often does nothing", box)
        self.assertIn('id="copycal" data-url="https://causeway-weekly.vercel.app/calendar.ics"', box)
        self.assertIn("every High day of the next four months", box)

    def test_the_form_is_held_until_the_host_answers(self):
        self.assertIn("hold(true);", build.GATE_SCRIPT)
        self.assertIn(".then(function(){hold(false)})", build.GATE_SCRIPT)

    def test_a_host_that_never_answers_gives_the_fields_back_after_a_few_seconds(self):
        stub = """
const fields = [{ disabled: false }, { disabled: false }];
const open = { hidden: false, querySelectorAll: () => fields };
const timers = [];
globalThis.window = { fetch: true };
globalThis.document = { getElementById: () => open };
globalThis.fetch = () => new Promise(() => {});
globalThis.setTimeout = (run, ms) => { timers.push([run, ms]); };
const gate = eval(process.argv[1]);
gate({ classList: { add() {} } }, '/api/subscribe', 'signup-open', 'signup-closed');
const held = fields.every((f) => f.disabled);
timers.forEach(([run]) => run());
console.log(JSON.stringify({ held, waits: timers.map(([, ms]) => ms), free: fields.every((f) => !f.disabled) }));
"""
        import subprocess
        out = subprocess.run(["node", "-e", stub, build.GATE_SCRIPT], capture_output=True, text=True, timeout=20)
        self.assertEqual(json.loads(out.stdout or "{}"), {"held": True, "waits": [build.GATE_WAIT_MS], "free": True}, out.stderr)
        self.assertLessEqual(build.GATE_WAIT_MS, 5000)

    def test_a_dated_rule_change_is_an_entry_with_its_source(self):
        (event,) = self.event_on("20270101", "Rule change: Singapore VEP rises")
        self.assertIn("https://www.lta.gov.sg/", event["DESCRIPTION"])

    def test_a_rule_known_only_from_the_news_says_so(self):
        (event,) = self.event_on("20270104", "Rule change: Singapore cars with unpaid JPJ summonses")
        self.assertIn("Reported by Bernama", event["DESCRIPTION"])

    def test_each_entry_has_its_own_id_that_stays_the_same_between_builds(self):
        ids = [e["UID"] for e in self.events]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("risk-2026-12-26@causeway-weekly.vercel.app", ids)

    def test_the_home_page_offers_the_calendar_beside_the_email_form(self):
        box = self.home[self.home.index('id="subscribe"'):self.home.index('id="fortnight"')]
        self.assertIn('href="webcal://causeway-weekly.vercel.app/calendar.ics"', box)
        self.assertIn('href="/calendar.ics"', box)

    def test_a_closed_sign_up_has_words_ready_that_point_to_the_calendar_and_the_feed(self):
        box = self.home[self.home.index('id="subscribe"'):self.home.index('id="fortnight"')]
        closed = box[box.index('id="signup-closed"'):]
        closed = closed[:closed.index("</p>")]
        self.assertIn("hidden", closed[:40])
        self.assertIn("isn't open yet", closed)
        self.assertIn('href="/feed.xml"', closed)
        self.assertIn("fetch(u)", box)
        self.assertIn("'/api/subscribe','signup-open','signup-closed'", box)

    def test_a_closed_enquiry_form_has_words_ready_on_the_sponsor_page(self):
        box = self.sponsor[self.sponsor.index('id="enquire"'):]
        self.assertRegex(box, r'<p class="closed" id="contact-closed" hidden>The enquiry form isn\'t open yet')
        self.assertIn("'/api/contact','contact-open','contact-closed'", box)


class HomePage(Built):
    def test_the_top_answers_for_the_christmas_long_weekend(self):
        self.assertIn("This long weekend<span>Fri 25 to Sun 27 Dec</span>", self.home)
        board = self.home[self.home.index('class="board"'):self.home.index("</section>")]
        self.assertRegex(board, r"Singapore to Johor Bahru</span><span class=\"risk risk-high\">High</span><span class=\"when\">on Fri 25 Dec, Sat 26 Dec and Sun 27 Dec")
        self.assertRegex(board, r"Johor Bahru to Singapore</span><span class=\"risk risk-high\">High</span><span class=\"when\">on Fri 25 Dec, Sat 26 Dec and Sun 27 Dec")
        self.assertIn("Christmas Day in Singapore and Johor", board)

    def test_the_board_names_the_lowest_risk_days_of_the_fortnight(self):
        board = self.home[self.home.index('class="board"'):self.home.index("</section>")]
        self.assertIn('<p class="quiet"><b>Lowest risk in the next two weeks:</b> Tue 5 to Thu 7 Jan, Low both ways.</p>', board)

    def test_quiet_days_are_grouped_into_runs_and_need_both_directions_low(self):
        def day(n, jb, sg):
            return {"date": D(2027, 3, n), "to_jb": jb, "to_sg": sg}
        L, M, H = build.LOW, build.MEDIUM, build.HIGH
        days = [day(1, L, L), day(2, L, L), day(3, H, L), day(4, L, L), day(5, M, M)]
        self.assertEqual(build.quiet_days_line(days), "Mon 1 to Tue 2 Mar and Thu 4 Mar, Low both ways.")
        self.assertEqual(build.quiet_days_line([day(5, M, L), day(6, H, M)]), "Fri 5 Mar, Medium at most.")
        self.assertEqual(build.quiet_days_line([day(6, H, M), day(7, M, H)]), "No day is below High in both directions.")

    def test_the_risk_level_is_explained_as_a_calendar_rule_next_to_the_answer(self):
        board = self.home[self.home.index('class="board"'):self.home.index("</section>")]
        self.assertIn("plus any official traffic advisory. It isn't a queue time.", board)
        self.assertIn('href="/#method"', board)
        self.assertIn('<h2 id="method">How the risk level works</h2>', self.home)
        self.assertIn("3 points or more is High, 2 is Medium, anything less is Low", self.home)

    def test_an_official_advisory_is_shown_with_its_source_and_date(self):
        self.assertIn("ICA expects continuous heavy traffic at Woodlands and Tuas", self.home)
        self.assertIn(">ICA advisory, 18 Dec 2026</a>, checked 25 Dec 2026", self.home)

    def test_each_public_holiday_shows_where_it_applies_its_source_and_the_check_date(self):
        section = self.home[self.home.index('id="holidays"'):self.home.index('id="rules"')]
        self.assertIn('<span class="what">Christmas Day in Singapore and Johor</span>', section)
        self.assertIn("New Year&#x27;s Day in Singapore. A normal working day in Johor.", section)
        for item in re.findall(r"<li>.*?</li>", section, re.S):
            self.assertRegex(item, r'Source: <a href="https://', item)
            self.assertRegex(item, r"checked \d{1,2} \w{3} \d{4}", item)

    def test_a_holiday_found_only_on_the_google_calendar_is_marked_unofficial(self):
        section = self.home[self.home.index('id="holidays"'):self.home.index('id="rules"')]
        item = next(i for i in re.findall(r"<li>.*?</li>", section, re.S) if "A day only the Google calendar lists" in i)
        self.assertIn("Not yet on an official list", item)
        self.assertIn("Google holiday calendar (unofficial)", item)

    def test_school_holidays_on_both_sides_are_listed_with_sources(self):
        section = self.home[self.home.index('id="holidays"'):self.home.index('id="rules"')]
        self.assertIn("Singapore year-end school holidays</span><span class=\"what\">until Sun 3 Jan.", section)
        self.assertIn("Johor year-end school break (Group B)</span><span class=\"what\">until Sun 3 Jan.", section)
        self.assertRegex(section, r"MOE school terms for 2026</a> and <a [^>]+>MOE school terms for 2027</a>, checked 25 Dec 2026")
        self.assertRegex(section, r"KPM academic calendar 2026</a> and <a [^>]+>KPM academic calendar 2027</a>, checked 25 Dec 2026")

    def test_every_rule_change_in_the_next_four_weeks_is_shown_with_source_and_date(self):
        section = self.home[self.home.index('id="rules"'):self.home.index('id="subscribe"')]
        due = [r for r in build.FACTS["rule_changes"] if self.today <= D.fromisoformat(r["date"]) <= self.today + dt.timedelta(days=28)]
        self.assertGreaterEqual(len(due), 4)
        for r in due:
            self.assertIn(build.esc(r["title"]), section)
            self.assertIn(f'href="{r["source"]}"', section)
        self.assertEqual(section.count('class="rule"'), len(due))
        self.assertEqual(len(re.findall(r"checked \d{1,2} Dec 2026", section)), len(due))
        self.assertNotIn("RTS Link", section, "February is outside the four weeks")

    def test_a_deadline_is_tagged_until_and_a_start_is_tagged_from(self):
        section = self.home[self.home.index('id="rules"'):self.home.index('id="subscribe"')]
        self.assertIn('<span class="when">Until Thursday 31 December 2026</span><b>Last day for the cheaper ERP2 unit for foreign cars</b>', section)
        self.assertIn('<span class="when">From Friday 1 January 2027</span><b>Singapore VEP rises to S$50 a day, free days end</b>', section)

    def test_only_a_rule_known_from_the_news_carries_a_tag(self):
        section = self.home[self.home.index('id="rules"'):self.home.index('id="subscribe"')]
        self.assertEqual(re.findall(r'<span class="tag">([^<]+)</span>', section), ["News report"])

    def test_sign_up_promises_a_confirmation_and_one_click_unsubscribe(self):
        box = self.home[self.home.index('id="subscribe"'):self.home.index('id="fortnight"')]
        self.assertIn("add you only after you confirm it, within 48 hours", box)
        self.assertIn("one-click unsubscribe link", box)
        self.assertIn('<label for="email">Email address</label>', box)
        self.assertIn('method="post" action="/api/subscribe"', box)
        for name, text in self.every_page().items():
            if name != "2026-11-02.html":
                self.assertNotRegex(text, r"(?i)reply(ing)? [\"“]?stop", name)

    def test_a_day_inside_an_official_advisory_is_never_shown_below_the_advisory(self):
        # ICA's advisory of 18 Dec covers 24 Dec to 4 Jan. Monday 4 Jan is an
        # ordinary working day by the calendar, so the rule alone says Low.
        row = re.search(r"<li[^>]*><span class=\"d\">Mon 4 Jan</span>.*?</li>", self.home, re.S).group(0)
        self.assertEqual(row.count('class="risk risk-high">High<'), 2)
        self.assertIn("ICA expects heavy traffic", row)
        self.assertNotIn("An ordinary working day", row)
        after = re.search(r"<li[^>]*><span class=\"d\">Tue 5 Jan</span>.*?</li>", self.home, re.S).group(0)
        self.assertEqual(after.count('class="risk risk-low">Low<'), 2)

    def test_the_method_says_what_the_advisory_does_and_claims_no_backing_it_lacks(self):
        method = self.home[self.home.index('<h2 id="method">'):self.home.index("</footer>")]
        self.assertIn("A day inside an official heavy-traffic advisory", method)
        self.assertNotIn("ICA describes the same pattern", method)
        self.assertIn("our own assumption", method)

    def test_a_fact_known_only_from_the_news_reads_as_reported(self):
        jpj = re.search(r'<div class="rule">(?:(?!<div class="rule">).)*?JPJ summonses.*?</div>', self.home, re.S).group(0)
        self.assertIn('<span class="tag">News report</span>', jpj)
        self.assertIn("Reported by: <a href=\"https://www.bernama.com/", jpj)
        self.assertNotIn("Source:", jpj)
        self.assertRegex(jpj, r"JPJ&#x27;s director-general said")
        vep = re.search(r'<div class="rule">(?:(?!<div class="rule">).)*?Singapore VEP rises.*?</div>', self.home, re.S).group(0)
        self.assertIn("Source: <a href=\"https://www.lta.gov.sg/", vep)
        self.assertNotIn("News report", vep)

    def test_search_and_share_tags_describe_this_weekend(self):
        self.assertIn("<title>Causeway jam risk this weekend, 25 to 27 Dec | Causeway Weekly</title>", self.home)
        self.assertIn('<link rel="canonical" href="https://causeway-weekly.vercel.app/">', self.home)
        self.assertIn('<meta property="og:image" content="https://causeway-weekly.vercel.app/issues/2026-12-24/share.png">', self.home)
        description = re.search(r'<meta name="description" content="([^"]+)"', self.home).group(1)
        self.assertIn("To JB: High on Fri 25 Dec, Sat 26 Dec and Sun 27 Dec. To Singapore: High on Fri 25 Dec, Sat 26 Dec and Sun 27 Dec.", description)
        self.assertIn("<title>Causeway jam risk, 25 to 27 Dec 2026 | Causeway Weekly</title>", self.issue)
        self.assertIn('"@type": "Article"', self.issue)
        self.assertTrue((self.out / "issues" / "2026-12-24" / "share.png").stat().st_size > 5000)

    def test_whatsapp_and_telegram_links_carry_the_answer_and_the_issue_link(self):
        from urllib.parse import parse_qs, urlparse
        whatsapp = re.search(r'href="(https://wa\.me/\?text=[^"]+)"', self.home).group(1)
        text = parse_qs(urlparse(whatsapp).query)["text"][0]
        self.assertIn("To JB: High on Fri 25 Dec, Sat 26 Dec and Sun 27 Dec.", text)
        self.assertTrue(text.endswith("https://causeway-weekly.vercel.app/issues/2026-12-24"))
        telegram = re.search(r'href="(https://t\.me/share/url\?[^"]+)"', self.home).group(1).replace("&amp;", "&")
        query = parse_qs(urlparse(telegram).query)
        self.assertEqual(query["url"], ["https://causeway-weekly.vercel.app/issues/2026-12-24"])
        self.assertIn("To Singapore: High on Fri 25 Dec, Sat 26 Dec and Sun 27 Dec.", query["text"][0])

    def test_no_page_shows_a_personal_address_or_a_public_github_issue_link(self):
        for name, text in self.every_page().items():
            self.assertNotIn("mailto:", text, name)
            self.assertNotRegex(text, r"[\w.+-]+@(gmail|outlook|hotmail|yahoo)\.", name)
            self.assertNotIn("/issues/new", text, name)

    def test_a_failed_send_is_not_described_as_sign_up_being_switched_off(self):
        self.assertIn("j.reason==='try_later'?'We could not send the email just now. Try again in a few minutes.'", self.home)

    def test_the_owner_page_explains_a_blocked_connection(self):
        minutes = build.js_limits()["OWNER_FAIL_WINDOW_MINUTES"]
        self.assertIn(f"Too many wrong keys from this connection. Wait {minutes} minutes, then try again.", (self.out / "owner.html").read_text())

    def test_each_archive_row_is_one_link_that_holds_the_title_and_the_summary(self):
        archive = self.home[self.home.index('<ul class="archive">'):self.home.index('<h2 id="method">')]
        rows = re.findall(r"<li>(.*?)</li>", archive, re.S)
        self.assertEqual(len(rows), 1)
        for row in rows:
            self.assertRegex(row, r'^<a href="/issues/\d{4}-\d{2}-\d{2}"><b>Issue \d+, [^<]+</b><span>[^<]+</span></a>$')

    def test_the_owner_page_shows_its_three_figures_before_the_count_arrives(self):
        owner = (self.out / "owner.html").read_text()
        for label in ("confirmed readers", "waiting to confirm", "old sign-ups never asked to confirm"):
            self.assertRegex(owner, rf'<div class="figure"><b class="blank" data-figure="\w+"></b><span>{label}</span></div>')

    def test_sitemap_and_robots_cover_the_new_pages(self):
        sitemap = (self.out / "sitemap.xml").read_text()
        for path in ("/", "/sponsor", "/privacy", "/issues/2026-12-24"):
            self.assertIn(f"<loc>https://causeway-weekly.vercel.app{path}</loc>", sitemap)
        self.assertNotIn("owner", sitemap)
        self.assertIn("Disallow: /owner", (self.out / "robots.txt").read_text())
        self.assertIn('<meta name="robots" content="noindex">', (self.out / "owner.html").read_text())


class NextSundayIssue(Built):
    today = D(2026, 12, 27)

    def test_the_new_year_weekend_starts_on_thursday_evening(self):
        self.assertIn("This long weekend<span>Thu 31 Dec to Sun 3 Jan</span>", self.home)
        self.assertIn("eve of New Year&#x27;s Day in Singapore", self.home)
        self.assertIn("<title>Causeway jam risk this weekend, 31 Dec to 3 Jan | Causeway Weekly</title>", self.home)

    def test_thaipusam_in_johor_is_inside_the_four_weeks(self):
        section = self.home[self.home.index('id="holidays"'):self.home.index('id="rules"')]
        self.assertIn('<span class="when">Fri 22 Jan</span><span class="what">Thaipusam in Johor</span>', section)
        self.assertNotIn("Christmas Day", section)


class OldIssues(Built):
    old_issue = '<p><a href="https://github.com/kohjunhao/causeway-weekly/issues/new?title=Sponsor%20an%20issue">Book the next issue</a></p>'

    def test_an_archived_issue_now_points_sponsors_at_the_sponsor_page(self):
        self.assertEqual((self.out / "issues" / "2026-11-02.html").read_text(), '<p><a href="/sponsor">Book the next issue</a></p>')

    def test_the_home_page_keeps_every_section_old_issues_link_to(self):
        archive = Path(build.__file__).parent / "public" / "issues"
        linked = {a for p in archive.glob("*.html") for a in re.findall(r'href="/#([\w-]+)"', p.read_text())}
        self.assertIn("sponsor", linked)
        missing = {a for a in linked if f'id="{a}"' not in self.home}
        self.assertEqual(missing, set())


class Email(Built):
    def test_the_email_marks_a_news_only_rule_as_reported(self):
        self.assertRegex(self.email_html, r"JPJ summonses.*?reported by <a href=\"https://www\.bernama\.com/")
        self.assertRegex(self.email_text, r"JPJ summonses.*\(reported by Bernama")

    def test_the_email_names_the_lowest_risk_days(self):
        line = "Lowest risk in the next two weeks: Tue 5 to Thu 7 Jan, Low both ways."
        self.assertIn(line, self.email_text)
        self.assertIn(line.replace("Lowest risk in the next two weeks:", "<b>Lowest risk in the next two weeks:</b>"), self.email_html)

    def test_the_email_has_a_visible_unsubscribe_link_for_send_py_to_fill(self):
        self.assertEqual(self.email_html.count('href="{{UNSUBSCRIBE_URL}}"'), 1)
        self.assertIn("Unsubscribe in one click: {{UNSUBSCRIBE_URL}}", self.email_text)
        self.assertIn("You get this email because you confirmed this address", self.email_html)

    def test_the_email_leads_with_the_weekend_answer(self):
        self.assertEqual(self.email_meta, {"date": "2026-12-24", "subject": "Causeway 25 to 27 Dec: to JB High (Fri, Sat, Sun), to SG High (Fri, Sat, Sun)"})
        self.assertIn("<b>To JB:</b> High on Fri 25 Dec, Sat 26 Dec and Sun 27 Dec.", self.email_html)
        self.assertNotIn("<script", self.email_html)
        self.assertNotIn("<img", self.email_html, "no pixel and no remote image")

    def test_send_py_accepts_the_email_build_py_wrote(self):
        import send
        readers = [{"email": "one@example.com", "unsubscribe_url": "https://causeway.test/api/unsubscribe?token=AAA.111"}]
        message = send.build_messages(readers, "news@causeway.test", self.email_meta["subject"], self.email_html, self.email_text)[0]
        self.assertIn('href="https://causeway.test/api/unsubscribe?token=AAA.111"', message["html"])
        self.assertEqual(message["headers"]["List-Unsubscribe"], "<https://causeway.test/api/unsubscribe?token=AAA.111>")


class SponsorPage(Built):
    def test_with_no_reader_count_the_page_claims_no_readers(self):
        self.assertNotIn("confirmed email readers", self.sponsor)
        self.assertIn("<b>1</b><span>issues published</span>", self.sponsor)
        self.assertNotRegex(self.sponsor, r"(?i)\d[\d,]*\+? (readers|subscribers|commuters)")

    def test_the_contact_route_is_a_private_form(self):
        self.assertIn('<form class="stack" id="contactform" method="post" action="/api/contact">', self.sponsor)
        self.assertIn("The site doesn't store it and nothing you write here is public.", self.sponsor)
        for field in ("c-name", "c-org", "c-email", "c-message"):
            self.assertIn(f'<label for="{field}">', self.sponsor)

    def test_no_payment_link_shows_until_one_is_set(self):
        self.assertNotIn("Pay for a booked slot", self.sponsor)
        with mock.patch.object(build, "SPONSOR_PAYMENT_URL", "https://pay.example/slot"):
            self.assertIn('href="https://pay.example/slot"', build.render_payment_slot())


class SponsorSlot(unittest.TestCase):
    booked = [{"issue": "2026-12-24", "name": "Test Changer", "line": "Rates posted daily.", "url": "https://example.com/rates", "link_text": "See today's rates"}]

    def test_an_empty_slot_says_nobody_booked_and_links_to_the_sponsor_page(self):
        with mock.patch.object(build, "TODAY", D(2026, 12, 24)), mock.patch.object(build, "SPONSORS", []):
            slot = build.render_sponsor_slot()
        self.assertIn("Nobody has booked this issue.", slot)
        self.assertIn('href="/sponsor"', slot)

    def test_a_booked_slot_is_labelled_sponsor_and_its_link_is_marked_sponsored(self):
        with mock.patch.object(build, "TODAY", D(2026, 12, 24)), mock.patch.object(build, "SPONSORS", self.booked):
            slot = build.render_sponsor_slot()
        self.assertIn('<span class="tag">Sponsor</span>', slot)
        self.assertIn("<b>Test Changer.</b> Rates posted daily.", slot)
        self.assertIn('<a href="https://example.com/rates" rel="sponsored noopener">', slot)

    def test_a_booking_for_another_sunday_does_not_show(self):
        with mock.patch.object(build, "TODAY", D(2026, 12, 27)), mock.patch.object(build, "SPONSORS", self.booked):
            self.assertIn("Nobody has booked this issue.", build.render_sponsor_slot())


class SponsorPageWithZeroReaders(Built):
    readers = {"confirmed": 0, "counted": "2026-12-24"}

    def test_a_count_of_zero_is_left_out(self):
        self.assertNotIn("confirmed email readers", self.sponsor)


class SponsorPageWithReaders(Built):
    readers = {"confirmed": 37, "counted": "2026-12-24"}

    def test_a_counted_figure_is_shown_with_the_day_it_was_counted(self):
        self.assertIn("<b>37</b><span>confirmed email readers</span><small>each one clicked a link to confirm, counted on 24 Dec 2026</small>", self.sponsor)


class NoFigures(unittest.TestCase):
    def test_no_issues_and_no_readers_means_no_figures_at_all(self):
        self.assertEqual(build.counted_figures([], None), [])
        self.assertEqual(build.counted_figures([], {"confirmed": 0, "counted": "2026-12-24"}), [])


class PrivacyPage(Built):
    def test_it_quotes_the_limits_the_api_enforces(self):
        limits = build.js_limits()
        for phrase in (
            f"The link works for {limits['CONFIRM_LINK_HOURS']} hours",
            f"once it's {limits['PENDING_KEEP_DAYS']} days old",
            f"for {limits['SIGNUP_IP_WINDOW_MINUTES']} minutes of counting",
            f"at {limits['MAIL_PER_ADDRESS_MAX']} a day",
            f"older than {limits['RATE_KEEP_DAYS']} days",
            f"for {limits['CONTACT_IP_WINDOW_MINUTES']} minutes",
            f"wrong owner keys per connection for {limits['OWNER_FAIL_WINDOW_MINUTES']} minutes",
        ):
            self.assertIn(phrase, self.privacy)
        self.assertEqual(limits["CONFIRM_LINK_HOURS"], 48)

    def test_it_names_the_three_things_a_reader_record_holds(self):
        # tests/js/limits.test.js proves storage holds exactly these fields.
        self.assertIn("That record of address, time asked and time confirmed is all we hold about a reader.", self.privacy)
        self.assertIn("We never store the IP address itself", self.privacy)

    def test_it_says_how_long_an_unconfirmed_address_can_really_stay(self):
        # The clean-up runs with the weekly send, so "7 days" can be 14.
        limits = build.js_limits()
        self.assertIn(f"up to {limits['PENDING_KEEP_DAYS'] + 7} days after your latest request", self.privacy)
        self.assertIn(f"up to {limits['RATE_KEEP_DAYS'] + 7} days", self.privacy)

    def test_it_covers_old_addresses_and_everyone_who_handles_the_list(self):
        self.assertIn("before the confirmation step existed", self.privacy)
        self.assertIn("We send those addresses nothing", self.privacy)
        self.assertIn("our code host", self.privacy)
        self.assertIn("keeps its own delivery records", self.privacy)

    def test_the_pages_load_nothing_from_another_site(self):
        for name in ("index.html", "sponsor.html", "privacy.html", "owner.html"):
            text = (self.out / name).read_text()
            self.assertNotRegex(text, r'<link[^>]+rel="stylesheet"', name)
            self.assertNotRegex(text, r'<iframe', name)
            self.assertNotRegex(text, r'<script[^>]+src=', name)
            self.assertNotRegex(text, r'<img[^>]+src="https?://', name)
            self.assertNotIn("document.cookie", text, name)


class WeekendBlock(unittest.TestCase):
    def block(self, today, sg=(), my=()):
        with mock.patch.object(build, "TODAY", today):
            return build.weekend_block({d: "Holiday" for d in sg}, {d: "Holiday" for d in my})

    def test_an_ordinary_week_shows_friday_to_sunday(self):
        self.assertEqual(self.block(D(2027, 1, 10)), [D(2027, 1, 15), D(2027, 1, 16), D(2027, 1, 17)])

    def test_a_friday_holiday_brings_in_thursday_evening(self):
        self.assertEqual(self.block(D(2026, 12, 27), sg=[D(2027, 1, 1)]), [D(2026, 12, 31), D(2027, 1, 1), D(2027, 1, 2), D(2027, 1, 3)])

    def test_a_holiday_on_one_side_only_still_counts(self):
        self.assertEqual(self.block(D(2027, 1, 17), my=[D(2027, 1, 22)]), [D(2027, 1, 21), D(2027, 1, 22), D(2027, 1, 23), D(2027, 1, 24)])

    def test_a_monday_holiday_extends_the_block(self):
        days = self.block(D(2027, 1, 31), sg=[D(2027, 2, 6), D(2027, 2, 7), D(2027, 2, 8)], my=[D(2027, 2, 6), D(2027, 2, 7), D(2027, 2, 8), D(2027, 2, 9)])
        self.assertEqual(days, [D(2027, 2, 5) + dt.timedelta(days=i) for i in range(5)])

    def test_days_already_gone_are_dropped(self):
        self.assertEqual(self.block(D(2026, 12, 24), sg=[D(2026, 12, 25)]), [D(2026, 12, 25), D(2026, 12, 26), D(2026, 12, 27)])
        self.assertEqual(self.block(D(2027, 1, 16)), [D(2027, 1, 17)])


class RiskRule(unittest.TestCase):
    def day(self, d, sg=None, my=None, ranges=()):
        return build.forecast_day(d, sg or {}, my or {}, list(ranges))

    def test_an_ordinary_wednesday_is_low_both_ways_with_no_reason(self):
        f = self.day(D(2027, 1, 13))
        self.assertEqual((f["to_jb"], f["to_sg"], f["why"]), ("Low", "Low", []))

    def test_a_plain_weekend_is_medium_out_on_friday_and_saturday_and_back_on_sunday(self):
        self.assertEqual(self.day(D(2027, 1, 15))["to_jb"], "Medium")
        self.assertEqual(self.day(D(2027, 1, 16))["to_jb"], "Medium")
        sunday = self.day(D(2027, 1, 17))
        self.assertEqual((sunday["to_jb"], sunday["to_sg"]), ("Low", "Medium"))

    def test_the_eve_of_a_friday_holiday_is_medium_out_on_one_side_alone(self):
        f = self.day(D(2026, 12, 31), sg={D(2027, 1, 1): "New Year's Day"})
        self.assertEqual((f["to_jb"], f["to_sg"]), ("Medium", "Low"))
        self.assertEqual(f["why"], ["eve of New Year's Day in Singapore"])

    def test_a_holiday_shared_by_both_sides_is_named_once(self):
        both = {D(2026, 12, 25): "Christmas Day"}
        f = self.day(D(2026, 12, 25), sg=both, my=both)
        self.assertEqual(f["to_jb"], "High")
        self.assertIn("Christmas Day in Singapore and Johor", f["why"])

    def test_the_last_day_of_a_long_weekend_is_high_coming_back(self):
        f = self.day(D(2027, 2, 8), sg={D(2027, 2, 8): "Day off for Chinese New Year"})
        self.assertEqual(f["to_sg"], "High")
        self.assertIn("last day of the break", f["why"])

    def test_school_holidays_lift_a_plain_friday_to_high(self):
        term = {"side": "sg", "start": D(2026, 11, 21), "end": D(2027, 1, 3)}
        self.assertEqual(self.day(D(2026, 12, 11), ranges=[term])["to_jb"], "High")
        self.assertEqual(self.day(D(2026, 12, 9), ranges=[term])["to_jb"], "Low")

    def test_the_last_day_of_a_school_holiday_counts_for_the_return(self):
        term = {"side": "my", "start": D(2026, 12, 5), "end": D(2027, 1, 3)}
        f = self.day(D(2027, 1, 3), ranges=[term])
        self.assertEqual(f["to_sg"], "High")
        self.assertIn("Johor school holidays end", f["why"])


class AdvisoryDays(unittest.TestCase):
    advisory = [{"start": D(2026, 12, 24), "end": D(2027, 1, 4), "level": "High", "why": "ICA expects heavy traffic"}]

    def day(self, d, advisories):
        return build.risk_day(d, {}, {}, [], advisories)

    def test_the_advisory_lifts_both_directions_and_says_why(self):
        f = self.day(D(2027, 1, 4), self.advisory)
        self.assertEqual((f["to_jb"], f["to_sg"]), ("High", "High"))
        self.assertEqual(f["why"], ["ICA expects heavy traffic"])

    def test_the_day_after_the_advisory_ends_is_back_to_the_calendar(self):
        f = self.day(D(2027, 1, 5), self.advisory)
        self.assertEqual((f["to_jb"], f["to_sg"], f["why"]), ("Low", "Low", []))

    def test_an_advisory_without_a_level_changes_nothing(self):
        note = [{"start": D(2026, 12, 24), "end": D(2027, 1, 4)}]
        self.assertEqual(self.day(D(2027, 1, 4), note)["to_jb"], "Low")


class ReportedFacts(unittest.TestCase):
    def test_a_fact_with_no_government_source_counts_as_reported(self):
        self.assertTrue(build.is_reported({"source": "https://www.bernama.com/en/news.php?id=1"}))
        self.assertFalse(build.is_reported({"source": "https://www.lta.gov.sg/x"}))
        self.assertFalse(build.is_reported({"source": "https://mediadigitaljohor.gov.my/x"}))
        self.assertFalse(build.is_reported({"source": "https://www.facebook.com/x", "also": [{"source": "https://www.ica.gov.sg/y"}]}))
        self.assertTrue(build.is_reported({"source": "https://notgov.sg.example.com/x"}))
        self.assertTrue(build.is_reported({"source": "https://evilgov.sg/x"}))

    def test_every_news_only_rule_says_who_said_it(self):
        for group in ("rule_changes", "standing_rules"):
            for item in build.FACTS[group]:
                if build.is_reported(item):
                    self.assertRegex(item["body"], r"\b(said|says|reported|reports|announced)\b", item["title"])


class FactHolidays(unittest.TestCase):
    def test_new_years_day_2027_is_not_a_johor_holiday_even_if_a_calendar_says_so(self):
        _, my, sources = live()["holidays"]
        self.assertNotIn(D(2027, 1, 1), my)
        self.assertNotIn(("my", D(2027, 1, 1)), sources)

    def test_an_official_entry_wins_and_brings_its_source(self):
        sg, my, sources = live()["holidays"]
        self.assertEqual(sg[D(2027, 1, 1)], "New Year's Day")
        self.assertEqual(my[D(2027, 1, 22)], "Thaipusam")
        self.assertIn("kabinet.gov.my", sources[("my", D(2027, 1, 22))]["source"])
        self.assertTrue(sources[("my", D(2027, 1, 22))]["official"])


class FactsFile(unittest.TestCase):
    def test_every_dated_fact_has_a_source_a_name_and_a_check_date(self):
        facts = build.FACTS
        for group in ("school_holidays", "public_holidays", "not_public_holidays", "advisories", "rule_changes"):
            for item in facts[group]:
                label = f"{group}: {item.get('title') or item.get('label') or item.get('name')}"
                self.assertTrue(item["source"].startswith("https://"), label)
                self.assertTrue(item["source_name"].strip(), label)
                D.fromisoformat(item["checked"])
        for item in facts["school_holidays"] + facts["advisories"]:
            self.assertLessEqual(D.fromisoformat(item["start"]), D.fromisoformat(item["end"]))

    def test_no_fact_gives_a_queue_time_of_our_own(self):
        # Waiting times may appear only inside an advisory, which quotes ICA.
        for group in ("rule_changes", "standing_rules"):
            for item in build.FACTS[group]:
                self.assertNotRegex(item["body"], r"(?i)\b(wait|queue)\w* (of|up to|about|around) ", item["title"])


if __name__ == "__main__":
    unittest.main()
