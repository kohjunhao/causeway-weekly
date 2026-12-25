"""Published issues keep their numbers and pages, whatever checkout builds next."""
import json
import re
import sys
import unittest
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import build  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def entry(date, number):
    return {"date": date, "title": f"Issue {number}, some day", "summary": "s"}


LIVE = [entry("2026-12-20", 13), entry("2026-11-09", 7), entry("2026-11-02", 6), entry("2026-10-25", 5)]
BEHIND = [entry("2026-11-02", 6), entry("2026-10-25", 5)]


class StaleCheckout(unittest.TestCase):
    def test_it_names_the_published_issues_a_checkout_lacks(self):
        self.assertEqual(build.missing_from_checkout(BEHIND, LIVE), ["2026-11-09", "2026-12-20"])
        self.assertEqual(build.missing_from_checkout(LIVE, LIVE), [])

    def test_a_checkout_ahead_of_the_live_site_is_fine(self):
        self.assertEqual(build.missing_from_checkout(LIVE, BEHIND), [])

    def test_a_build_from_a_checkout_that_is_behind_stops_before_numbering_anything(self):
        with self.assertRaises(build.StaleCheckout) as stopped:
            build.check_archive_is_current(BEHIND, fetch=lambda: LIVE)
        self.assertIn("2026-11-09", str(stopped.exception))
        self.assertIn("2026-12-20", str(stopped.exception))

    def test_a_current_checkout_builds(self):
        build.check_archive_is_current(LIVE, fetch=lambda: LIVE)

    def test_a_live_site_that_cannot_be_read_does_not_stop_the_weekly_issue(self):
        def down():
            raise requests.ConnectionError("no route")
        build.check_archive_is_current(BEHIND, fetch=down)

    def test_a_live_archive_that_is_not_a_list_of_issues_does_not_stop_the_build(self):
        build.check_archive_is_current(BEHIND, fetch=lambda: {"error": "not found"})


class CommittedArchive(unittest.TestCase):
    def test_every_listed_issue_has_its_page_and_numbers_run_without_gaps(self):
        manifest = json.loads((ROOT / "public" / "issues" / "issues.json").read_text())
        dates = [m["date"] for m in manifest]
        self.assertEqual(dates, sorted(dates, reverse=True), "newest first")
        self.assertEqual(len(dates), len(set(dates)))
        numbers = [int(re.match(r"Issue (\d+),", m["title"]).group(1)) for m in manifest]
        self.assertEqual(numbers, list(range(len(manifest), 0, -1)))
        for m in manifest:
            self.assertTrue((ROOT / "public" / "issues" / f"{m['date']}.html").exists(), m["date"])


if __name__ == "__main__":
    unittest.main()
