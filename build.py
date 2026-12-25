#!/usr/bin/env python3
"""Build Causeway Weekly.

Pulls live data (checkpoint cameras, public holidays on both sides, the ringgit
rate), combines it with the dated facts in data/facts.json, and writes the whole
site into public/: the home page, one page per issue, the sponsor, privacy and
owner pages, an RSS feed, and the markdown body of the weekly GitHub issue. The
email that send.py posts to subscribers goes to email/, outside the site.
"""
import datetime as dt
import html
import io
import json
import os
import re
from pathlib import Path
from urllib.parse import quote, urlparse

import requests
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).parent
PUBLIC = ROOT / "public"
ISSUES = PUBLIC / "issues"
EMAIL_OUT = ROOT / "email"
FACTS = json.loads((ROOT / "data" / "facts.json").read_text())
SPONSORS = json.loads((ROOT / "data" / "sponsors.json").read_text())

SGT = dt.timezone(dt.timedelta(hours=8))
NOW = dt.datetime.now(SGT)
# The weekly Action sets ISSUE_DATE to the Sunday it was scheduled for, because
# GitHub starts scheduled runs hours late and a run after midnight would
# otherwise date the issue Monday. Example: ISSUE_DATE=2026-11-08.
TODAY = dt.date.fromisoformat(os.environ["ISSUE_DATE"]) if os.environ.get("ISSUE_DATE") else NOW.date()
WINDOW_DAYS = 14
GLANCE_DAYS = 28
RULE_HISTORY_DAYS = 120
MAX_BRIDGE_DAYS = 3
LOOKAHEAD_DAYS = 120
BEYOND_MAX = 8
FX_RANGE_DAYS = 30
FLAT_THRESHOLD = 0.05

SITE_NAME = "Causeway Weekly"
SITE_URL = (os.environ.get("SITE_URL") or "https://causeway-weekly.vercel.app").rstrip("/")
SITE_HOST = SITE_URL.split("://", 1)[1]
REPO_URL = "https://github.com/kohjunhao/causeway-weekly"
SPONSOR_PRICE_SGD = 200
LEGACY_SPONSOR_URL = REPO_URL + "/issues/new?title=Sponsor%20an%20issue"
# The one place a payment step could go. Set SPONSOR_PAYMENT_URL to a hosted
# checkout page and the sponsor page shows a "Pay for a booked slot" link.
# Nothing in this repo takes money.
SPONSOR_PAYMENT_URL = os.environ.get("SPONSOR_PAYMENT_URL", "")
UNSUBSCRIBE_PLACEHOLDER = "{{UNSUBSCRIBE_URL}}"
LIVE_CAMERAS_URL = "https://onemotoring.lta.gov.sg/content/onemotoring/home/driving/traffic_information/traffic-cameras.html"

TRAFFIC_API = "https://api.data.gov.sg/v1/transport/traffic-images"
FX_API = "https://api.frankfurter.dev/v1"
SG_ICS = "https://calendar.google.com/calendar/ical/en.singapore%23holiday%40group.v.calendar.google.com/public/basic.ics"
MY_ICS = "https://calendar.google.com/calendar/ical/en.malaysia%23holiday%40group.v.calendar.google.com/public/basic.ics"
GOOGLE_CALENDAR_PAGE = "https://calendar.google.com/calendar/embed?src=en.{}%23holiday%40group.v.calendar.google.com"
STATS_PATH = "/api/stats"
CALENDAR_FILE = "calendar.ics"
CALENDAR_LINE_BYTES = 75
CALENDAR_REFRESH = "PT12H"
LIVE_ARCHIVE_PATH = "/issues/issues.json"
# A fact whose sources are all outside these hosts is known only from the
# news, and the page presents it as reported.
OFFICIAL_HOST_SUFFIXES = (".gov.sg", ".gov.my")
DAYS_BETWEEN_CLEAN_UPS = 7

# Camera ids from LTA DataMall, names as OneMotoring labels them. Since 30 June
# 2026 only the checkpoint cameras (plus Sentosa) stay switched on.
CAMERAS = {
    "2701": "Woodlands Causeway, towards Johor",
    "2702": "Woodlands Checkpoint, towards BKE",
    "2704": "Woodlands Flyover, towards the checkpoint",
    "4703": "Second Link at Tuas",
    "4713": "Tuas Checkpoint",
    "4712": "AYE after Tuas West Road, towards the checkpoint",
}
CAMERA_WIDTH = 960

HIGH, MEDIUM, LOW = "High", "Medium", "Low"
LEVEL_ORDER = {LOW: 0, MEDIUM: 1, HIGH: 2}
# The whole risk rule is these numbers. The method section on the home page is
# written from them, so the page cannot describe a different rule.
HIGH_SCORE = 3
MEDIUM_SCORE = 2
WEEKEND_SCORE = 2
EVE_SCORE = 2
HOLIDAY_SCORE = 1
RETURN_SCORE = 2
SCHOOL_EDGE_SCORE = 2
SCHOOL_INSIDE_SCORE = 1
TIMEOUT = 30
CAMERA_ATTEMPTS = 2


def get(url, **kwargs):
    r = requests.get(url, timeout=TIMEOUT, **kwargs)
    r.raise_for_status()
    return r


# ---------- live data ----------

def fetch_cameras():
    data = get(TRAFFIC_API).json()["items"][0]
    stamp = data["timestamp"]
    out = []
    for cam in data["cameras"]:
        cid = cam["camera_id"]
        if cid not in CAMERAS:
            continue
        out.append({"id": cid, "name": CAMERAS[cid], "image": cam["image"]})
    out.sort(key=lambda c: list(CAMERAS).index(c["id"]))
    return stamp, out


def save_camera_image(cam, folder):
    path = folder / f"cam-{cam['id']}.jpg"
    img = Image.open(io.BytesIO(get(cam["image"]).content)).convert("RGB")
    ratio = CAMERA_WIDTH / img.width
    img = img.resize((CAMERA_WIDTH, round(img.height * ratio)))
    img.save(path, "JPEG", quality=72, optimize=True)
    cam["file"] = path.name
    cam["height"] = img.height


def save_camera_images(cams, folder):
    """Save each camera's photo and return the cameras that worked.

    LTA sometimes serves a half-written photo, so one bad camera is retried
    and then left out of the issue instead of stopping the whole build.
    """
    folder.mkdir(parents=True, exist_ok=True)
    kept = []
    for cam in cams:
        for attempt in range(1, CAMERA_ATTEMPTS + 1):
            try:
                save_camera_image(cam, folder)
            except (requests.RequestException, OSError) as e:
                print(f"camera {cam['id']} attempt {attempt} failed: {e}")
                continue
            kept.append(cam)
            break
    return kept


def parse_ics(text):
    """Return a list of (date, summary, description) for all-day events."""
    lines = []
    for line in text.splitlines():
        if line.startswith(" ") and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    events, cur = [], None
    for line in lines:
        if line == "BEGIN:VEVENT":
            cur = {}
        elif line == "END:VEVENT" and cur is not None:
            if "date" in cur:
                events.append((cur["date"], cur.get("summary", ""), cur.get("desc", "")))
            cur = None
        elif cur is not None:
            if line.startswith("DTSTART;VALUE=DATE:"):
                cur["date"] = dt.datetime.strptime(line.split(":", 1)[1][:8], "%Y%m%d").date()
            elif line.startswith("SUMMARY:"):
                cur["summary"] = line[8:].replace("\\,", ",")
            elif line.startswith("DESCRIPTION:"):
                cur["desc"] = line[12:].replace("\\,", ",")
    return events


def fetch_holidays():
    """Return (sg, my, sources): holiday names by date for each side, and for
    each (side, date) where the entry came from.

    The Google calendars cover every year without upkeep but are not official,
    so an entry in data/facts.json always wins and brings its official source.
    """
    sg, my, sources = {}, {}, {}
    for date, summary, desc in parse_ics(get(SG_ICS).text):
        if desc.startswith("Public holiday"):
            sg[date] = clean_name(summary)
            sources[("sg", date)] = google_source("singapore")
    for date, summary, desc in parse_ics(get(MY_ICS).text):
        first = desc.split("\n")[0]
        national = first.startswith("Public holiday") and " in " not in first
        johor = first.startswith("Public holiday in") and "Johor" in first
        if national or johor:
            my[date] = clean_name(summary)
            sources[("my", date)] = google_source("malaysia")
    apply_fact_holidays(sg, my, sources)
    return sg, my, sources


def google_source(country):
    return {"source": GOOGLE_CALENDAR_PAGE.format(country), "source_name": "Google holiday calendar (unofficial)",
            "checked": TODAY.isoformat(), "official": False}


def apply_fact_holidays(sg, my, sources):
    for h in FACTS["public_holidays"]:
        date = dt.date.fromisoformat(h["date"])
        (sg if h["side"] == "sg" else my)[date] = h["name"]
        sources[(h["side"], date)] = {"source": h["source"], "source_name": h["source_name"], "checked": h["checked"],
                                      "official": h.get("verified", True), "note": h.get("note")}
    for h in FACTS["not_public_holidays"]:
        date = dt.date.fromisoformat(h["date"])
        (sg if h["side"] == "sg" else my).pop(date, None)
        sources.pop((h["side"], date), None)


def fetch_reader_count():
    """Confirmed readers, counted by the site itself, or None.

    Runs only where EXPORT_KEY is set, which is the weekly Action. Any failure
    means the sponsor page shows no reader figure, never a guess.
    """
    key = os.environ.get("EXPORT_KEY")
    if not key:
        return None
    try:
        data = get(SITE_URL + STATS_PATH, headers={"Authorization": f"Bearer {key}"}).json()
        return {"confirmed": int(data["confirmed"]), "counted": data["counted_at"][:10]}
    except (requests.RequestException, KeyError, ValueError, TypeError) as e:
        print(f"reader count not available: {e}")
        return None


class StaleCheckout(Exception):
    """This checkout lacks issues the live site has already published."""


def fetch_live_archive():
    return get(SITE_URL + LIVE_ARCHIVE_PATH).json()


def missing_from_checkout(local, published):
    """Dates of published issues that the local archive does not list."""
    have = {m["date"] for m in local}
    return sorted(m["date"] for m in published if m["date"] not in have)


def check_archive_is_current(local, fetch=fetch_live_archive):
    """Refuse to build from a checkout that is behind the live site.

    An issue's number and the "issues published" figure are counted from the
    local archive, so a stale checkout would reuse numbers the live site has
    already given out and drop those issues from the archive, the feed and
    the sitemap. Example: on 24 Dec 2026 a copy holding issues 1 to 6 built
    "issue 7" while the live site was on issue 13. A live site that cannot be
    read is reported and skipped, so an outage does not cancel a Sunday.
    """
    try:
        missing = missing_from_checkout(local, fetch())
    except (requests.RequestException, ValueError, KeyError, TypeError) as e:
        print(f"live archive not readable, so this checkout was not compared with it: {e}")
        return
    if missing:
        raise StaleCheckout(
            f"{SITE_URL} has published {len(missing)} issue(s) this checkout lacks ({', '.join(missing)}). "
            "Pull the latest main branch before building, or the new issue takes a number that is already used.")


def clean_name(summary):
    return re.sub(r"\s*\((regional|state) holiday\)", "", summary).strip()


def fetch_fx():
    latest = get(f"{FX_API}/latest", params={"base": "SGD", "symbols": "MYR"}).json()
    week_ago = get(f"{FX_API}/{TODAY - dt.timedelta(days=7)}", params={"base": "SGD", "symbols": "MYR"}).json()
    start = TODAY - dt.timedelta(days=FX_RANGE_DAYS)
    series = get(f"{FX_API}/{start}..{TODAY}", params={"base": "SGD", "symbols": "MYR"}).json()["rates"]
    values = [v["MYR"] for v in series.values()]
    return {
        "rate": latest["rates"]["MYR"],
        "date": latest["date"],
        "week_ago": week_ago["rates"]["MYR"],
        "low": min(values),
        "high": max(values),
    }


# ---------- risk rule ----------

def school_ranges():
    out = []
    for r in FACTS["school_holidays"]:
        out.append(dict(r, start=dt.date.fromisoformat(r["start"]), end=dt.date.fromisoformat(r["end"])))
    return out


def level(score):
    if score >= HIGH_SCORE:
        return HIGH
    if score >= MEDIUM_SCORE:
        return MEDIUM
    return LOW


def forecast_day(d, sg_ph, my_ph, ranges):
    """Jam risk for one day and each direction, from the calendar alone.

    The rules assume that traffic to Johor builds on the eve of a day off,
    that traffic back to Singapore builds on the last day off, and that
    school holidays on either side lift every day inside them. That split by
    direction is this site's own assumption. Nothing here measures or
    predicts a queue.
    """
    to_jb, to_sg, why = 0, 0, []
    prev, nxt = d - dt.timedelta(days=1), d + dt.timedelta(days=1)

    def is_off(x):
        return x.weekday() >= 5 or x in sg_ph or x in my_ph

    wd = d.weekday()
    if wd == 4:
        to_jb += WEEKEND_SCORE
        why.append("Friday evening before the weekend")
    if wd == 5:
        to_jb += WEEKEND_SCORE
        why.append("Saturday, first day of the weekend")
    if wd == 6:
        to_sg += WEEKEND_SCORE
        why.append("Sunday, last day of the weekend")
    eves, todays = {}, {}
    for cal, name in ((sg_ph, "Singapore"), (my_ph, "Johor")):
        if nxt in cal:
            to_jb += EVE_SCORE
            eves.setdefault(cal[nxt], []).append(name)
        if d in cal:
            to_jb += HOLIDAY_SCORE
            to_sg += HOLIDAY_SCORE
            todays.setdefault(cal[d], []).append(name)
    why += [f"eve of {holiday} in {' and '.join(sides)}" for holiday, sides in eves.items()]
    why += [f"{holiday} in {' and '.join(sides)}" for holiday, sides in todays.items()]
    if is_off(d) and not is_off(nxt) and (d in sg_ph or d in my_ph or prev in sg_ph or prev in my_ph):
        to_sg += RETURN_SCORE
        why.append("last day of the break")
    for r in ranges:
        side = "Singapore" if r["side"] == "sg" else "Johor"
        if d == r["start"] - dt.timedelta(days=1) or d == r["start"]:
            to_jb += SCHOOL_EDGE_SCORE
            why.append(f"{side} school holidays begin")
        elif d == r["end"]:
            to_sg += SCHOOL_EDGE_SCORE
            why.append(f"{side} school holidays end")
        elif r["start"] < d < r["end"]:
            to_jb += SCHOOL_INSIDE_SCORE
            to_sg += SCHOOL_INSIDE_SCORE
            if f"{side} school holidays" not in why:
                why.append(f"{side} school holidays")
    return {
        "date": d,
        "to_jb": level(to_jb),
        "to_sg": level(to_sg),
        "why": why,
        "score": max(to_jb, to_sg),
    }


def advisory_ranges():
    return [dict(a, start=dt.date.fromisoformat(a["start"]), end=dt.date.fromisoformat(a["end"])) for a in FACTS["advisories"]]


def risk_day(d, sg_ph, my_ph, ranges, advisories):
    """The level shown for one day: the calendar rule, lifted to the level of
    any official advisory that covers the day.

    An agency's own forecast outranks a count of calendar entries. Without
    this, Mon 4 Jan 2027 showed Low beside ICA's advisory of heavy traffic
    from 24 Dec to 4 Jan. An advisory lifts a day only when its entry in
    data/facts.json carries a "level".
    """
    f = forecast_day(d, sg_ph, my_ph, ranges)
    for a in advisories:
        if not a.get("level") or not a["start"] <= d <= a["end"]:
            continue
        for direction in ("to_jb", "to_sg"):
            f[direction] = max(f[direction], a["level"], key=LEVEL_ORDER.get)
        if a["why"] not in f["why"]:
            f["why"].insert(0, a["why"])
    return f


def high_days_beyond(sg_ph, my_ph):
    """Every day after the fortnight, up to LOOKAHEAD_DAYS out, that reaches
    High in either direction. The calendar file lists them all, so a day never
    drops out one week and comes back the next."""
    ranges, advisories = school_ranges(), advisory_ranges()
    rows = (risk_day(TODAY + dt.timedelta(days=i), sg_ph, my_ph, ranges, advisories) for i in range(WINDOW_DAYS + 1, LOOKAHEAD_DAYS + 1))
    return [f for f in rows if HIGH in (f["to_jb"], f["to_sg"])]


def forecast(sg_ph, my_ph):
    ranges, advisories = school_ranges(), advisory_ranges()
    days = [risk_day(TODAY + dt.timedelta(days=i), sg_ph, my_ph, ranges, advisories) for i in range(1, WINDOW_DAYS + 1)]
    beyond = high_days_beyond(sg_ph, my_ph)
    # Keep the worst days, so Christmas or Chinese New Year outrank the
    # ordinary school-holiday weekends that would otherwise fill the list.
    beyond = sorted(beyond, key=lambda f: (-f["score"], f["date"]))[:BEYOND_MAX]
    beyond.sort(key=lambda f: f["date"])
    return days, beyond


# ---------- the answer at a glance ----------

def weekend_block(sg_ph, my_ph):
    """The days the top of the page answers for.

    The coming Saturday and Sunday, any public holiday joined to them on
    either side of the Causeway, and the day before, because the rule puts the
    outbound crowd on the eve. Example: built on Sun 27 Dec 2026 with New
    Year's Day on Friday, the block is Thu 31 Dec to Sun 3 Jan.
    """
    day = dt.timedelta(days=1)
    first = TODAY + day
    sunday = first + dt.timedelta(days=(6 - first.weekday()) % 7)
    block = [sunday - day, sunday]

    def is_holiday(d):
        return d in sg_ph or d in my_ph

    for _ in range(MAX_BRIDGE_DAYS):
        if is_holiday(block[0] - day):
            block.insert(0, block[0] - day)
        if is_holiday(block[-1] + day):
            block.append(block[-1] + day)
    block.insert(0, block[0] - day)
    return [d for d in block if d > TODAY]


def worst(rows, key):
    top = max((r[key] for r in rows), key=LEVEL_ORDER.get)
    return {"level": top, "days": [r["date"] for r in rows if r[key] == top]}


def glance(sg_ph, my_ph):
    ranges, advisories = school_ranges(), advisory_ranges()
    rows = [risk_day(d, sg_ph, my_ph, ranges, advisories) for d in weekend_block(sg_ph, my_ph)]
    return {
        "rows": rows,
        "first": rows[0]["date"],
        "last": rows[-1]["date"],
        "long": any(r["date"] in sg_ph or r["date"] in my_ph for r in rows),
        "to_jb": worst(rows, "to_jb"),
        "to_sg": worst(rows, "to_sg"),
    }


def holidays_ahead(sg_ph, my_ph, sources):
    """Public and school holidays that touch the next GLANCE_DAYS days."""
    end = TODAY + dt.timedelta(days=GLANCE_DAYS)
    by_date = {}
    for side, cal in (("sg", sg_ph), ("my", my_ph)):
        for d, name in cal.items():
            if TODAY <= d <= end:
                by_date.setdefault(d, {"date": d, "names": {}, "sources": [], "notes": []})
                by_date[d]["names"][side] = name
                by_date[d]["sources"].append(sources[(side, d)])
    for h in FACTS["not_public_holidays"]:
        d = dt.date.fromisoformat(h["date"])
        if TODAY <= d <= end:
            by_date.setdefault(d, {"date": d, "names": {}, "sources": [], "notes": []})
            by_date[d]["notes"].append(h["note"])
            by_date[d]["sources"].append(h)
    school = [r for r in school_ranges() if r["start"] <= end and r["end"] >= TODAY]
    return [by_date[d] for d in sorted(by_date)], school, end


def advisories_now():
    end = TODAY + dt.timedelta(days=GLANCE_DAYS)
    return [a for a in advisory_ranges() if a["start"] <= end and a["end"] >= TODAY]


def rule_groups():
    """Dated rule changes, split by how soon they matter.

    ahead: start inside the next GLANCE_DAYS days, the ones the glance shows.
    recent: already in force, started within RULE_HISTORY_DAYS.
    later: further out than the glance.
    """
    ahead, recent, later = [], [], []
    for r in FACTS["rule_changes"]:
        date = dt.date.fromisoformat(r["date"])
        item = dict(r, when=date)
        if date < TODAY:
            if (TODAY - date).days <= RULE_HISTORY_DAYS:
                recent.append(item)
        elif date <= TODAY + dt.timedelta(days=GLANCE_DAYS):
            ahead.append(item)
        else:
            later.append(item)
    for group in (ahead, recent, later):
        group.sort(key=lambda x: x["when"])
    recent.reverse()
    return ahead, recent, later


# ---------- words ----------

def fmt(d):
    return d.strftime("%a %-d %b")


def fmt_long(d):
    return d.strftime("%A %-d %B %Y")


def fmt_iso(iso):
    return dt.date.fromisoformat(iso).strftime("%-d %b %Y")


def span(a, b):
    """'Fri 25 to Sun 27 Dec', or 'Thu 31 Dec to Sun 3 Jan' across a month end."""
    if a == b:
        return fmt(a)
    if a.month == b.month:
        return f"{a.strftime('%a %-d')} to {fmt(b)}"
    return f"{fmt(a)} to {fmt(b)}"


def short_span(a, b):
    """'25 to 27 Dec', or '31 Dec to 3 Jan' across a month end."""
    if a == b:
        return a.strftime("%-d %b")
    if a.month == b.month:
        return f"{a.day} to {b.strftime('%-d %b')}"
    return f"{a.strftime('%-d %b')} to {b.strftime('%-d %b')}"


def join_and(items):
    items = list(items)
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def esc(s):
    return html.escape(str(s))


def badge(lvl):
    return f'<span class="risk risk-{lvl.lower()}">{lvl}</span>'


def direction_words(w):
    if w["level"] == LOW:
        return "Low on every day shown"
    return f"{w['level']} on {join_and(fmt(d) for d in w['days'])}"


def weekend_name(g):
    return "This long weekend" if g["long"] else "This weekend"


def quiet_days_line(days):
    """The days whose worse direction is lowest, as runs of dates: 'Tue 5 to
    Thu 7 Jan, Low both ways.' A reader who can move the trip wants these."""
    def worse(f):
        return max(f["to_jb"], f["to_sg"], key=LEVEL_ORDER.get)

    best = min((worse(f) for f in days), key=LEVEL_ORDER.get)
    if best == HIGH:
        return "No day is below High in both directions."
    runs = []
    for f in days:
        if worse(f) != best:
            continue
        if runs and (f["date"] - runs[-1][1]).days == 1:
            runs[-1][1] = f["date"]
        else:
            runs.append([f["date"], f["date"]])
    tail = "Low both ways" if best == LOW else "Medium at most"
    return f"{join_and(span(a, b) for a, b in runs)}, {tail}."


def answer_line(g):
    return f"To JB: {direction_words(g['to_jb'])}. To Singapore: {direction_words(g['to_sg'])}."


def subject_line(g):
    def part(w):
        if w["level"] == LOW:
            return "Low"
        return f"{w['level']} ({', '.join(d.strftime('%a') for d in w['days'])})"
    return f"Causeway {short_span(g['first'], g['last'])}: to JB {part(g['to_jb'])}, to SG {part(g['to_sg'])}"


def rule_tag(r):
    if r.get("last_day"):
        # A deadline, such as the last day of a price: "from" would mislead.
        return f"Ended {r['when'].strftime('%-d %b %Y')}" if r["when"] < TODAY else f"Until {fmt_long(r['when'])}"
    if r["when"] < TODAY:
        return f"In force since {r['when'].strftime('%-d %b %Y')}"
    if r.get("month_only"):
        return f"Expected {r['when'].strftime('%B %Y')}, no date yet"
    if r["when"] == TODAY:
        return "From today"
    return f"From {fmt_long(r['when'])}"


def next_change_line(ahead):
    if not ahead:
        return "No rule changes are due in the next four weeks."
    r = ahead[0]
    when = r["when"].strftime("%B %Y") if r.get("month_only") else fmt(r["when"])
    return f"Next rule change, {when}: {r['title']}."


def is_official(url):
    return (urlparse(url).hostname or "").endswith(OFFICIAL_HOST_SUFFIXES)


def is_reported(item):
    """True when no source of a fact is a government site."""
    return not any(is_official(s["source"]) for s in [item] + item.get("also", []))


def source_label(item):
    return "Reported by" if is_reported(item) else "Source"


def source_links(item):
    """'<a>name</a> and <a>name</a>, checked 24 Dec 2026' for one fact."""
    links = [f'<a href="{esc(item["source"])}">{esc(item["source_name"])}</a>']
    links += [f'<a href="{esc(s["source"])}">{esc(s["source_name"])}</a>' for s in item.get("also", [])]
    checked = f', checked {fmt_iso(item["checked"])}' if item.get("checked") else ""
    return join_and(links) + checked


def source_text(item):
    names = [item["source_name"]] + [s["source_name"] for s in item.get("also", [])]
    checked = f', checked {fmt_iso(item["checked"])}' if item.get("checked") else ""
    return join_and(names) + checked


def cited(item, names):
    """The source names of one fact for running text, marked when the fact
    is known only from the news: 'reported by Bernama, 11 Dec 2026'."""
    return f"reported by {names}" if is_reported(item) else names


def md_source(item):
    link = f"[{item['source_name']}]({item['source']})"
    return f"Reported by {link}" if is_reported(item) else link


def holiday_words(h):
    """('Christmas Day', 'Singapore and Johor') for one date in the holiday list."""
    names = h["names"]
    where = {"sg": "Singapore", "my": "Johor"}
    if not names:
        return "", ""
    if len(set(names.values())) == 1:
        return next(iter(names.values())), join_and(where[s] for s in names)
    return "; ".join(f"{name} ({where[s]})" for s, name in names.items()), ""


def holiday_line(h):
    """'New Year's Day in Singapore. A normal working day in Johor.' as plain text."""
    name, where = holiday_words(h)
    what = f"{name} in {where}" if where else name
    notes = " ".join(h["notes"])
    if what and notes:
        return f"{what}. {notes}"
    return what or notes


def school_words(r):
    """When a school holiday runs, said from today's point of view."""
    if r["start"] <= TODAY:
        return f"until {fmt(r['end'])}"
    return f"{fmt(r['start'])} to {fmt(r['end'])}"


def sponsor_for(date):
    for s in SPONSORS:
        if s["issue"] == date.isoformat():
            return s
    return None


# ---------- page shell ----------

STYLE = """
:root{--paper:#f6f4ee;--card:#ffffff;--ink:#14201b;--muted:#55615b;--line:#d8d4c7;--sign:#0b5a3c;--sign-deep:#084a31;--lane:#f2c230;
--high:#b42318;--med:#f2c230;--med-ink:#3b2a00;--soft:#fbf9f3}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--paper);color:var(--ink);font:17px/1.55 ui-sans-serif,-apple-system,"Segoe UI",Inter,Roboto,Helvetica,Arial,sans-serif}
a{color:var(--sign);text-underline-offset:2px}a:hover{color:var(--sign-deep)}
img{max-width:100%;height:auto;display:block}
:focus-visible{outline:3px solid var(--ink);outline-offset:3px;border-radius:4px}
.skip{position:absolute;left:-999px;top:8px;background:var(--ink);color:#fff;padding:10px 14px;border-radius:8px;z-index:5}.skip:focus{left:8px}
.wrap{max-width:1080px;margin:0 auto;padding:0 16px}.read{max-width:720px}
header.top{background:var(--card);border-bottom:1px solid var(--line)}
header.top .wrap{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:0 18px;padding-top:4px;padding-bottom:4px}
.brand{font-weight:800;font-size:19px;letter-spacing:-.01em;color:var(--ink);text-decoration:none;padding:10px 0;display:inline-flex;align-items:center;gap:9px}
nav{display:flex;flex-wrap:wrap;gap:0 11px}
nav a{font-size:14.5px;font-weight:600;color:var(--muted);text-decoration:none;padding:11px 0;min-height:44px;display:inline-flex;align-items:center}
nav a:hover{color:var(--ink);text-decoration:underline}
h1{font-size:27px;line-height:1.12;letter-spacing:-.025em;font-weight:800;margin:18px 0 8px;max-width:26ch}
h2{font-size:23px;line-height:1.2;letter-spacing:-.015em;font-weight:800;margin:40px 0 12px}
h2::before{content:"";display:block;width:34px;height:5px;border-radius:3px;background:var(--lane);margin-bottom:10px}
h3{font-size:17px;margin:20px 0 4px}
p.lead{font-size:16.5px;color:#33403a;margin:0 0 6px;max-width:60ch}
.muted{color:var(--muted)}.small{font-size:14.5px}.sub{color:var(--muted);font-size:15px;margin:-6px 0 12px}
.kicker{font-size:14px;font-weight:700;color:var(--muted);margin:22px 0 0}
.kicker+h1{margin-top:6px}
.top-grid{display:grid;gap:22px;margin-top:16px}
.board{background:var(--sign);color:#fff;border-radius:18px;padding:22px 18px 18px;box-shadow:inset 0 0 0 5px var(--sign),inset 0 0 0 7px rgba(255,255,255,.92),0 14px 26px -18px rgba(8,74,49,.75)}
.board :focus-visible{outline-color:#fff}
.board .kicker{color:#cfe6d9;margin:0}
.board h2{margin:4px 0 14px;font-size:28px;line-height:1.08;letter-spacing:-.02em}.board h2::before{display:none}
.board h2 span{display:block;font-size:17px;font-weight:600;letter-spacing:0;color:#e6f2eb;margin-top:5px}
.stale{background:var(--lane);color:var(--med-ink);border-radius:10px;padding:10px 12px;font-weight:700;font-size:15px;margin:0 0 12px}
.dirs{display:grid;gap:10px;margin:0 0 16px}
.dir{background:rgba(255,255,255,.11);border-radius:12px;padding:12px 14px;display:grid;grid-template-columns:1fr auto;gap:3px 10px;align-items:center}
.dir .route{font-weight:800;font-size:16.5px}.dir .when{grid-column:1/-1;font-size:15.5px;color:#e6f2eb}
table.days{width:100%;border-collapse:collapse;font-size:15.5px}
table.days thead th{font-size:13.5px;color:#cfe6d9;font-weight:700;padding:0 0 6px}
table.days th{text-align:left}
table.days tbody th,table.days td{padding:10px 0 0;border-top:1px solid rgba(255,255,255,.24);vertical-align:middle}
table.days .lv{text-align:center;width:86px}
table.days tr.why td{border-top:0;padding:3px 0 10px;font-size:14.5px;color:#dcebe3}
.risk{display:inline-block;padding:3px 10px;border-radius:999px;font-size:13.5px;font-weight:800;white-space:nowrap;line-height:1.4;min-width:72px;text-align:center}
.risk-high{background:var(--high);color:#fff}.risk-medium{background:var(--med);color:var(--med-ink)}.risk-low{color:var(--muted);font-weight:700}
.board .risk{box-shadow:0 0 0 2px rgba(255,255,255,.9)}.board .risk-low{box-shadow:none;color:#e6f2eb}
.quiet{margin:0 0 16px;font-size:15.5px;color:#e6f2eb}.quiet b{color:#fff}
.advice{background:#fff;color:var(--ink);border-radius:12px;padding:12px 14px;margin:16px 0 0;font-size:15.5px}.advice b{display:block;margin:2px 0}
.board-note{font-size:14px;color:#dcebe3;margin:14px 0 0}.board-note a{color:#fff}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:20px 16px}
.card>h2:first-child{margin-top:0}
ul.facts{list-style:none;margin:0;padding:0}
ul.facts li{padding:11px 0;border-top:1px solid var(--line)}ul.facts li:first-child{border-top:0;padding-top:2px}
.facts .when{display:block;font-weight:800}.facts .what{display:block}
.src{display:block;font-size:13.5px;color:var(--muted);margin-top:4px}
.tag{display:inline-block;margin-right:6px;font-size:13px;font-weight:800;background:#fdf3cf;color:#5a4300;border-radius:6px;padding:2px 7px}
.rules{display:grid;gap:14px}
.rule{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px 16px}
.rule .when{font-size:14px;font-weight:700;color:var(--muted);margin-right:8px}
.rule b{display:block;font-size:17.5px;line-height:1.3;margin:4px 0 4px}.rule p{margin:0}
ol.fortnight{list-style:none;margin:0;padding:0;background:var(--card);border:1px solid var(--line);border-radius:16px;overflow:hidden}
ol.fortnight li{display:grid;grid-template-columns:1fr auto;gap:2px 12px;padding:11px 14px;border-top:1px solid var(--line);align-items:center}
ol.fortnight li:first-child{border-top:0}ol.fortnight li.weekend{background:var(--soft)}
.fortnight .d{font-weight:800}.fortnight .lv{display:flex;gap:6px;align-items:center;font-size:12.5px;font-weight:700;color:var(--muted)}
.fortnight .why{grid-column:1/-1;font-size:14.5px;color:var(--muted)}
label{font-weight:700;font-size:15px;display:block;margin-bottom:4px}
input,textarea,select{width:100%;padding:12px 13px;border:1.5px solid #7d8780;border-radius:10px;font:inherit;background:#fff;color:var(--ink);min-height:48px}
textarea{min-height:130px;resize:vertical}
button,.btn{background:var(--sign);color:#fff;border:0;border-radius:10px;padding:12px 18px;font:inherit;font-weight:800;cursor:pointer;text-decoration:none;display:inline-flex;align-items:center;justify-content:center;min-height:48px}
button:hover,.btn:hover{background:var(--sign-deep);color:#fff}
.btn.ghost{background:#fff;color:var(--ink);box-shadow:inset 0 0 0 1.5px var(--ink)}.btn.ghost:hover{background:var(--ink);color:#fff}
form.sub{display:grid;gap:10px;margin:12px 0 0}form.stack{display:grid;gap:14px;margin:14px 0 0}
.msg{font-size:15px;font-weight:600;line-height:1.5;margin:10px 0 0;min-height:4.5em}.msg.short{min-height:3em}
#copylink{min-width:136px}
.share{display:flex;flex-wrap:wrap;gap:10px;margin:14px 0 0}
.follow{display:grid;gap:22px}.way h3{margin:0 0 8px}.way p.sub{margin:0 0 4px}.way .share{margin:12px 0 10px}.way .small{margin:0 0 8px}.btn.copy{min-height:44px;padding:8px 14px;margin-top:8px;min-width:140px;font-size:15px}
.way+.way{border-top:1px solid var(--line);padding-top:20px}.gate-closed #byemail{order:2;border-top:1px solid var(--line);padding-top:20px}.gate-closed #bycalendar{border-top:0;padding-top:0}
.closed{margin:0;max-width:60ch}.url{font-weight:700;color:var(--ink);overflow-wrap:anywhere}
.oneline{font-size:21px;font-weight:800;margin:6px 0;letter-spacing:-.01em}
.cams{display:grid;gap:12px}.cam{margin:0}.cam img{border-radius:10px;border:1px solid var(--line)}.cam figcaption{font-size:13.5px;color:var(--muted);margin-top:4px}
.slot{border:2px dashed #b9b4a3;border-radius:14px;padding:16px;background:var(--soft)}.slot p{margin:0}.slot .tag+p{margin-top:6px}
ul.archive{list-style:none;padding:0;margin:0}ul.archive li{border-top:1px solid var(--line)}ul.archive li:first-child{border-top:0}
ul.archive a{display:block;min-height:48px;padding:11px 0;color:var(--ink);text-decoration:none}
ul.archive a b{display:block;color:var(--sign);text-decoration:underline;text-underline-offset:2px}ul.archive a:hover b{color:var(--sign-deep)}
ul.archive a span{display:block;font-size:14.5px;color:var(--muted)}
table.method{width:100%;border-collapse:collapse;font-size:15.5px;background:var(--card);border:1px solid var(--line);border-radius:12px;overflow:hidden}
table.method th,table.method td{text-align:left;padding:9px 12px;border-top:1px solid var(--line);vertical-align:top}
table.method thead th{border-top:0;font-size:13.5px;color:var(--muted)}
table.method td.n{white-space:nowrap;font-weight:800;font-variant-numeric:tabular-nums}
.figures{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));margin:14px 0}
.figure{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px}
.figure b{display:block;font-size:36px;line-height:1;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.figure b.blank{width:1.4em;height:1em;border-radius:6px;background:var(--line)}
.figure span{display:block;font-weight:700;margin-top:8px}.figure small{display:block;color:var(--muted);font-size:13.5px;margin-top:2px}
footer{border-top:1px solid var(--line);margin-top:56px;padding:24px 0 44px;color:var(--muted);font-size:14.5px;background:var(--card)}
footer p{max-width:72ch}footer nav{margin-bottom:6px}
@media(min-width:560px){h1{font-size:34px;margin-top:26px}p.lead{font-size:18px}nav{gap:0 18px}nav a{font-size:15px}form.sub{grid-template-columns:1fr auto;align-items:end}.msg{min-height:3em}.cams{grid-template-columns:1fr 1fr}.card{padding:22px}.board{padding:26px 24px 22px}}
@media(min-width:860px){.rules{grid-template-columns:1fr 1fr}.follow{grid-template-columns:1fr 1fr;gap:32px}.way+.way,.gate-closed #byemail{border-top:0;padding-top:0}}
@media(min-width:960px){.msg,.msg.short{min-height:1.5em}.top-grid{grid-template-columns:minmax(0,7fr) minmax(0,5fr);align-items:start}h1{font-size:46px}.board h2{font-size:34px}}
@media(prefers-reduced-motion:no-preference){html{scroll-behavior:smooth}}
"""

SCRIPT = """
(function(){
  function wire(formId,msgId,url,done,off,bad){
    var f=document.getElementById(formId);if(!f){return}
    var m=document.getElementById(msgId);
    f.addEventListener('submit',function(e){
      e.preventDefault();
      var data={};new FormData(f).forEach(function(v,k){data[k]=v});
      m.textContent='Sending...';
      fetch(url,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(data)})
        .then(function(r){
          if(r.status===200){m.textContent=done;f.reset();return}
          if(r.status===503){
            r.json().then(function(j){m.textContent=j&&j.reason==='try_later'?'We could not send the email just now. Try again in a few minutes.':off})
              .catch(function(){m.textContent=off});
            return}
          if(r.status===429){m.textContent='Too many tries from this connection. Wait a few minutes, then try again.';return}
          m.textContent=bad;
        }).catch(function(){m.textContent='We could not reach the server. Try again in a minute.'});
    });
  }
  wire('subform','submsg','/api/subscribe',
    'Check your inbox. If that address can receive mail, a link to confirm is on its way.',
    'The Sunday email is not open yet. Nothing was saved. Add the calendar or use the RSS feed until it opens.',
    'That email address did not go through. Check it and try again.');
  wire('contactform','contactmsg','/api/contact',
    'Sent. You will get a reply at the address you gave.',
    'The contact form is not switched on yet. Nothing was sent.',
    'Add a working email address and a message, then send it again.');
  ['copylink','copycal'].forEach(function(id){
    var c=document.getElementById(id);
    if(c&&navigator.clipboard){
      c.hidden=false;
      c.addEventListener('click',function(){navigator.clipboard.writeText(c.getAttribute('data-url')).then(function(){c.textContent='Copied'})});
    }
  });
})();
"""

# These two run right after the element they show, before the browser first
# draws the page, so nothing below them moves. At the end of the page they
# would run after a slow connection had already drawn the top.
STALE_SCRIPT = "(function(s){if(Date.now()>new Date(s.getAttribute('data-last')+'T23:59:59+08:00').getTime()){s.hidden=false}})(document.getElementById('stale'))"
# Asks the host whether a form can work. Its fields stay disabled until the
# answer arrives, so nobody is typing when a closed form gives way to a plain
# sentence. On the home page the calendar then moves up to first place.
# A host that stalls must not keep the form locked: the fields come back
# after this long whatever happens.
GATE_WAIT_MS = 4000
GATE_SCRIPT = ("(function(s,u,a,b){if(!window.fetch){return}var o=document.getElementById(a),f=o.querySelectorAll('input,textarea,button');"
               "function hold(v){for(var i=0;i<f.length;i++){f[i].disabled=v}}hold(true);setTimeout(function(){hold(false)},%d);"
               "fetch(u).then(function(r){return r.json()}).then(function(j){if(j&&j.open===false){s.classList.add('gate-closed');o.hidden=true;document.getElementById(b).hidden=false}})"
               ".catch(function(){}).then(function(){hold(false)})})") % GATE_WAIT_MS
SIGNUP_SCRIPT = GATE_SCRIPT + "(document.getElementById('subscribe'),'/api/subscribe','signup-open','signup-closed')"
CONTACT_SCRIPT = GATE_SCRIPT + "(document.getElementById('enquire'),'/api/contact','contact-open','contact-closed')"
COPY_SCRIPT = "(function(c){if(navigator.clipboard){c.hidden=false}})(document.getElementById('copylink'))"

ICON = "data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%230b5a3c'/%3E%3Crect x='3.5' y='3.5' width='25' height='25' rx='4.5' fill='none' stroke='%23fff' stroke-width='1.6'/%3E%3Cpath d='M8 20h16' stroke='%23f2c230' stroke-width='3' stroke-linecap='round'/%3E%3Cpath d='M8 13h16' stroke='%23fff' stroke-width='3' stroke-linecap='round'/%3E%3C/svg%3E"
BRAND_MARK = '<svg width="26" height="26" viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="7" fill="#0b5a3c"/><rect x="3.5" y="3.5" width="25" height="25" rx="4.5" fill="none" stroke="#fff" stroke-width="1.6"/><path d="M8 20h16" stroke="#f2c230" stroke-width="3" stroke-linecap="round"/><path d="M8 13h16" stroke="#fff" stroke-width="3" stroke-linecap="round"/></svg>'
SHARE_CARD_SIZE = (1200, 630)


def page(title, body, description, path, image=None, json_ld=None, index=True):
    url = SITE_URL + path
    image_tags = ""
    if image:
        image_tags = (f'<meta property="og:image" content="{SITE_URL}{image}"><meta property="og:image:width" content="{SHARE_CARD_SIZE[0]}">'
                      f'<meta property="og:image:height" content="{SHARE_CARD_SIZE[1]}"><meta name="twitter:card" content="summary_large_image">')
    ld = ""
    if json_ld:
        # "</" inside the JSON would end the script element early.
        safe = json.dumps(json_ld).replace("</", "<\\/")
        ld = f'<script type="application/ld+json">{safe}</script>'
    robots = "" if index else '<meta name="robots" content="noindex">'
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title><meta name="description" content="{esc(description)}">{robots}
<link rel="canonical" href="{url}">
<link rel="alternate" type="application/rss+xml" title="{SITE_NAME}" href="{SITE_URL}/feed.xml">
<link rel="alternate" type="text/calendar" title="{SITE_NAME} risk days and rule changes" href="{SITE_URL}/{CALENDAR_FILE}">
<meta property="og:site_name" content="{SITE_NAME}"><meta property="og:type" content="article"><meta property="og:url" content="{url}">
<meta property="og:title" content="{esc(title)}"><meta property="og:description" content="{esc(description)}">{image_tags}
<meta name="theme-color" content="#0b5a3c"><link rel="icon" href="{ICON}">{ld}
<style>{STYLE}</style></head>
<body>
<a class="skip" href="#main">Skip to content</a>
<header class="top"><div class="wrap"><a class="brand" href="/">{BRAND_MARK}{SITE_NAME}</a>
<nav aria-label="Main"><a href="/#latest">Weekend</a><a href="/#holidays">Holidays</a><a href="/#rules">Rules</a><a href="/#archive">Archive</a><a href="/sponsor">Sponsor</a></nav></div></header>
<main class="wrap" id="main">
{body}
</main>
<footer><div class="wrap">
<nav aria-label="Footer"><a href="/#method">How the risk level works</a><a href="/privacy">Privacy</a><a href="/sponsor">Sponsor</a><a href="/#subscribe">Calendar</a><a href="/feed.xml">RSS</a><a href="{REPO_URL}">Source code</a></nav>
<p>A script builds {SITE_NAME} every Sunday at 6 pm Singapore time from LTA traffic cameras, official holiday and school calendars, and dated government and news releases. Nobody edits an issue before it goes out, so check anything you plan a trip around against the linked source.</p>
<p>The risk level is a calendar rule. It doesn't measure traffic and it doesn't give queue times. For the live picture, use <a href="{LIVE_CAMERAS_URL}">LTA's checkpoint cameras</a>.</p>
</div></footer>
<script>{SCRIPT}</script>
</body></html>"""


# ---------- sections ----------

def render_board(ctx):
    g = ctx["glance"]

    def direction(route, w):
        days = "every day shown" if w["level"] == LOW else "on " + join_and(fmt(d) for d in w["days"])
        return f'<div class="dir"><span class="route">{route}</span>{badge(w["level"])}<span class="when">{days}</span></div>'

    # The reasons get a row of their own so they can use the full width of a phone.
    rows = "".join(
        f'<tr><th scope="row">{fmt(r["date"])}</th><td class="lv">{badge(r["to_jb"])}</td><td class="lv">{badge(r["to_sg"])}</td></tr>'
        f'<tr class="why"><td colspan="3">{esc("; ".join(r["why"]) or "An ordinary working day")}</td></tr>' for r in g["rows"])
    advice = "".join(
        f'<div class="advice"><span class="tag">Official advisory, {short_span(a["start"], a["end"])}</span><b>{esc(a["title"])}</b>{esc(a["body"])}'
        f'<span class="src">Source: {source_links(a)}</span></div>' for a in ctx["advisories"])
    return f"""<section class="board" aria-labelledby="glance-h">
<p class="stale" id="stale" data-last="{g['last'].isoformat()}" hidden>This weekend has passed. The next issue is built on Sunday at 6 pm Singapore time.</p>
<script>{STALE_SCRIPT}</script>
<p class="kicker">Jam risk, built {fmt(TODAY)} {TODAY.year}</p>
<h2 id="glance-h">{weekend_name(g)}<span>{span(g['first'], g['last'])}</span></h2>
<div class="dirs">{direction("Singapore to Johor Bahru", g["to_jb"])}{direction("Johor Bahru to Singapore", g["to_sg"])}</div>
<p class="quiet"><b>Lowest risk in the next two weeks:</b> {quiet_days_line(ctx["days"])}</p>
<table class="days"><thead><tr><th scope="col">Day</th><th scope="col" class="lv">To JB</th><th scope="col" class="lv">To SG</th></tr></thead><tbody>{rows}</tbody></table>
{advice}
<p class="board-note">The level comes from the calendar: weekends, public holidays and school holidays on both sides, plus any official traffic advisory. It isn't a queue time. <a href="/#method">See the rule</a> or check <a href="{LIVE_CAMERAS_URL}">LTA's live cameras</a>.</p>
</section>"""


def render_holidays(ctx):
    public, school, _ = ctx["holidays"]
    items = []
    for h in public:
        doubt = "" if all(s.get("official", True) for s in h["sources"]) else '<span class="tag">Not yet on an official list</span> '
        seen, links = set(), []
        for s in h["sources"]:
            if s["source"] not in seen:
                seen.add(s["source"])
                links.append(source_links(s))
        items.append(f'<li><span class="when">{fmt(h["date"])}</span><span class="what">{doubt}{esc(holiday_line(h))}</span>'
                     f'<span class="src">Source: {"; ".join(links)}</span></li>')
    public_html = f'<ul class="facts">{"".join(items)}</ul>' if items else "<p>No public holiday on either side in the next four weeks.</p>"
    rows = []
    for r in school:
        note = f' {esc(r["note"])}' if r.get("note") else ""
        rows.append(f'<li><span class="when">{esc(r["label"])}</span><span class="what">{school_words(r)}.{note}</span>'
                    f'<span class="src">Source: {source_links(r)}</span></li>')
    school_html = f'<ul class="facts">{"".join(rows)}</ul>' if rows else "<p>Schools on both sides are in session for the next four weeks.</p>"
    return f"""<section class="card" id="holidays" aria-labelledby="holidays-h">
<h2 id="holidays-h">Holidays in the next four weeks</h2>
<h3>Public holidays</h3>{public_html}
<h3>School holidays</h3>{school_html}
</section>"""


def render_rule(r):
    news = '<span class="tag">News report</span>' if is_reported(r) else ""
    return (f'<div class="rule"><span class="when">{esc(rule_tag(r))}</span>{news}<b>{esc(r["title"])}</b><p>{esc(r["body"])}</p>'
            f'<span class="src">{source_label(r)}: {source_links(r)}</span></div>')


def render_rules_ahead(ctx):
    ahead = ctx["rules"][0]
    inner = f'<div class="rules">{"".join(render_rule(r) for r in ahead)}</div>' if ahead else "<p>No rule changes are due in the next four weeks.</p>"
    return f'<section id="rules" aria-labelledby="rules-h"><h2 id="rules-h">Rule changes in the next four weeks</h2>{inner}</section>'


def render_rules_rest(ctx):
    _, recent, later = ctx["rules"]
    out = []
    if later:
        out.append(f'<h3>Further out</h3><div class="rules">{"".join(render_rule(r) for r in later)}</div>')
    if recent:
        out.append(f'<h3>Changed in the last four months</h3><div class="rules">{"".join(render_rule(r) for r in recent)}</div>')
    standing = "".join(f'<li><span class="when">{esc(r["title"])}</span><span class="what">{esc(r["body"])}</span>'
                       f'<span class="src">{source_label(r)}: {source_links(r)}</span></li>' for r in FACTS["standing_rules"])
    out.append(f'<h3>Standing rules</h3><ul class="facts">{standing}</ul>')
    return "".join(out)


def render_fortnight(days):
    rows = []
    for f in days:
        cls = ' class="weekend"' if f["date"].weekday() >= 5 else ""
        why = "; ".join(f["why"]) if f["why"] else "An ordinary working day"
        rows.append(f'<li{cls}><span class="d">{fmt(f["date"])}</span><span class="lv"><span>JB</span>{badge(f["to_jb"])}<span>SG</span>{badge(f["to_sg"])}</span>'
                    f'<span class="why">{esc(why)}</span></li>')
    return f'<ol class="fortnight">{"".join(rows)}</ol>'


def render_beyond(beyond):
    if not beyond:
        return "<p>No day in the next four months reaches High.</p>"
    items = []
    for f in beyond:
        d = "both directions" if f["to_jb"] == HIGH and f["to_sg"] == HIGH else ("to JB" if f["to_jb"] == HIGH else "to Singapore")
        items.append(f'<li><span class="when">{fmt(f["date"])}, {d}</span><span class="what">{esc("; ".join(f["why"]))}</span></li>')
    return '<ul class="facts">' + "".join(items) + "</ul>"


def render_fx(fx):
    hundred = fx["rate"] * 100
    return f"""<p class="oneline">S$1 = RM{fx['rate']:.4f}</p>
<p>The Singapore dollar is {week_change(fx)} (RM{fx['week_ago']:.4f} a week ago). Over the last {FX_RANGE_DAYS} days it ranged from RM{fx['low']:.4f} to RM{fx['high']:.4f}. S$100 changes to about RM{hundred:,.0f} at the mid-market rate on {fmt_iso(fx['date'])}, and a money changer takes a cut on top. <span class="src">Source: European Central Bank reference rates through frankfurter.dev, read {fmt(TODAY)} {TODAY.year}</span></p>"""


def week_change(fx):
    change = (fx["rate"] - fx["week_ago"]) / fx["week_ago"] * 100
    if abs(change) < FLAT_THRESHOLD:
        return "flat against the ringgit this week"
    return f"{abs(change):.1f}% {'stronger' if change > 0 else 'weaker'} against the ringgit than a week ago"


def render_cams(cams, stamp, folder_rel):
    if not cams:
        return f'<p>No camera photo came through at build time. <a href="{LIVE_CAMERAS_URL}">See the live cameras on OneMotoring</a>.</p>'
    figs = []
    for c in cams:
        figs.append(f'<figure class="cam"><img src="/{folder_rel}/{c["file"]}" alt="{esc(c["name"])}" loading="lazy" width="{CAMERA_WIDTH}" height="{c["height"]}"><figcaption>{esc(c["name"])}</figcaption></figure>')
    when = dt.datetime.fromisoformat(stamp).strftime("%A %-d %B %Y, %H:%M")
    return f'<p class="sub">One photo from each camera at {when} Singapore time, from LTA through data.gov.sg. They show that moment only. <a href="{LIVE_CAMERAS_URL}">Live view on OneMotoring</a>.</p><div class="cams">{"".join(figs)}</div>'


def render_sponsor_slot():
    s = sponsor_for(TODAY)
    if s:
        return (f'<div class="slot"><span class="tag">Sponsor</span><p><b>{esc(s["name"])}.</b> {esc(s["line"])} '
                f'<a href="{esc(s["url"])}" rel="sponsored noopener">{esc(s["link_text"])}</a></p></div>')
    return (f'<div class="slot"><p>Nobody has booked this issue. One sponsor per issue, two plain lines, '
            f'S${SPONSOR_PRICE_SGD}, no tracking. <a href="/sponsor">See what a sponsor gets</a>.</p></div>')


def share_text(ctx):
    g = ctx["glance"]
    return f"Causeway jam risk, {span(g['first'], g['last'])}. {answer_line(g)} Holidays and rule changes with sources:"


def render_share(ctx):
    url = f"{SITE_URL}/issues/{TODAY.isoformat()}"
    text = share_text(ctx)
    whatsapp = "https://wa.me/?text=" + quote(f"{text} {url}", safe="")
    telegram = f"https://t.me/share/url?url={quote(url, safe='')}&text={quote(text, safe='')}"
    return f"""<div class="share" aria-label="Share this issue">
<a class="btn ghost" href="{whatsapp}" rel="noopener">Send on WhatsApp</a>
<a class="btn ghost" href="{telegram}" rel="noopener">Send on Telegram</a>
<button class="btn ghost" type="button" id="copylink" data-url="{url}" hidden>Copy link</button>
</div><script>{COPY_SCRIPT}</script>"""


def render_subscribe():
    limits = js_limits()
    return f"""<section class="card" id="subscribe" aria-labelledby="subscribe-h" style="margin-top:28px">
<h2 id="subscribe-h">Get the next issue without checking back</h2>
<div class="follow">
<div class="way" id="byemail">
<h3>By email, every Sunday evening</h3>
<div id="signup-open">
<p class="sub">We send a link first and add you only after you confirm it, within {limits['CONFIRM_LINK_HOURS']} hours. Every issue has a one-click unsubscribe link. <a href="/privacy">What we store</a>.</p>
<form class="sub" id="subform" method="post" action="/api/subscribe">
<div><label for="email">Email address</label><input type="email" id="email" name="email" required autocomplete="email" inputmode="email" maxlength="{limits['MAX_EMAIL_CHARS']}"></div>
<button type="submit">Send me the link</button>
</form>
<p class="msg" id="submsg" role="status" aria-live="polite"></p>
</div>
<p class="closed" id="signup-closed" hidden>The Sunday email isn't open yet, so there's no form to fill in. Until it opens, the calendar carries the risk days and rule changes, and the <a href="/feed.xml">RSS feed</a> carries every issue.</p>
</div>
<div class="way" id="bycalendar">
<h3>In your calendar</h3>
<p class="sub">The days marked High or Medium in the next two weeks, every High day of the next four months and every dated rule change, as all-day entries. Your calendar app fetches each new issue by itself, usually within a day. We never see who subscribes.</p>
<div class="share"><a class="btn" href="webcal://{SITE_HOST}/{CALENDAR_FILE}">Add to my calendar</a><a class="btn ghost" href="/{CALENDAR_FILE}">Download the file</a></div>
<p class="small muted">On Android the button often does nothing. Open Google Calendar on a computer, choose Other calendars, then From URL, and paste this address. The calendar then shows on your phone too.</p>
<p class="small"><span class="url">{SITE_URL}/{CALENDAR_FILE}</span> <button class="btn ghost copy" type="button" id="copycal" data-url="{SITE_URL}/{CALENDAR_FILE}" hidden>Copy address</button></p>
</div>
</div>
</section><script>{SIGNUP_SCRIPT}</script>"""


def issue_sections(ctx):
    days, beyond, fx = ctx["days"], ctx["beyond"], ctx["fx"]
    first, last = days[0]["date"], days[-1]["date"]
    return f"""<div class="top-grid"><div>{render_board(ctx)}{render_share(ctx)}</div>{render_holidays(ctx)}</div>
{render_rules_ahead(ctx)}
{render_subscribe()}
<div class="read">
<h2 id="fortnight">Day by day, {span(first, last)}</h2>
{render_fortnight(days)}

<h2>Days that reach High after that</h2>
<p class="sub">The highest-scoring days in the next four months.</p>
{render_beyond(beyond)}

<h2>Other rules in force</h2>
{render_rules_rest(ctx)}

<h2>The ringgit this week</h2>
{render_fx(fx)}

<h2>The checkpoints when this issue was built</h2>
{render_cams(ctx['cams'], ctx['stamp'], ctx['folder_rel'])}

<h2 id="sponsor">Sponsor</h2>
{render_sponsor_slot()}
</div>
"""


def render_method():
    record = FACTS["records"]["single_day"]
    rows = [
        ("Friday", f"+{WEEKEND_SCORE}", "0"),
        ("Saturday", f"+{WEEKEND_SCORE}", "0"),
        ("Sunday", "0", f"+{WEEKEND_SCORE}"),
        ("The day before a public holiday, counted for each side that has it", f"+{EVE_SCORE}", "0"),
        ("A public holiday, counted for each side that has it", f"+{HOLIDAY_SCORE}", f"+{HOLIDAY_SCORE}"),
        ("The last day off of a break that includes a public holiday", "0", f"+{RETURN_SCORE}"),
        ("The day before a school holiday starts, and its first day", f"+{SCHOOL_EDGE_SCORE}", "0"),
        ("The last day of a school holiday", "0", f"+{SCHOOL_EDGE_SCORE}"),
        ("Any other day inside a school holiday, counted for each side", f"+{SCHOOL_INSIDE_SCORE}", f"+{SCHOOL_INSIDE_SCORE}"),
        ("A day inside an official heavy-traffic advisory, whatever its points", HIGH, HIGH),
    ]
    body = "".join(f'<tr><td>{esc(what)}</td><td class="n">{jb}</td><td class="n">{sg}</td></tr>' for what, jb, sg in rows)
    return f"""<h2 id="method">How the risk level works</h2>
<p>Each day gets points for each direction from the calendar. {HIGH_SCORE} points or more is High, {MEDIUM_SCORE} is Medium, anything less is Low. One thing outranks the points: when ICA or another agency issues a heavy-traffic advisory, every day it covers shows High in both directions. That is the whole rule.</p>
<table class="method"><thead><tr><th scope="col">What the calendar says</th><th scope="col">To JB</th><th scope="col">To SG</th></tr></thead><tbody>{body}</tbody></table>
<p>The level says how many known crowd-makers land on one day. It doesn't measure traffic, and we never publish a queue time or a prediction of one. ICA's advisories name the periods when it expects heavy traffic, which are long weekends and school holidays. Which direction fills on which day, out on the eve and the first day and back on the last day, is our own assumption. Low means the calendar shows nothing unusual, and the everyday rush hours still apply. The busiest day ICA has reported is {fmt_long(dt.date.fromisoformat(record['date']))}, with more than {record['count']:,} crossings at Woodlands and Tuas together. <span class="src">Source: {source_links(record)}</span></p>
<p>The calendars: Singapore public holidays from MOM, Malaysian and Johor holidays from the federal list, MOE school terms, and the KPM calendar for Group B states, which Johor follows. Dates that aren't on an official list yet come from Google's public holiday calendars and are marked as such. Every dated fact sits in <a href="{REPO_URL}/blob/main/data/facts.json">one file</a> with its source and the day it was last checked.</p>"""


# ---------- email and markdown ----------

EMAIL_CHIP = {HIGH: "background:#b42318;color:#ffffff", MEDIUM: "background:#f2c230;color:#3b2a00"}


def email_chip(lvl):
    # Low is the normal state, so it is plain text and only Medium and High get a pill.
    if lvl not in EMAIL_CHIP:
        return f'<span style="color:#55615b;font-size:13px;white-space:nowrap">{lvl}</span>'
    return f'<span style="{EMAIL_CHIP[lvl]};padding:2px 9px;border-radius:99px;font-size:13px;font-weight:bold;white-space:nowrap">{lvl}</span>'


def render_email(ctx):
    """The issue as an email. send.py swaps UNSUBSCRIBE_PLACEHOLDER for each
    reader's own link, so the same link sits in the footer and in the
    List-Unsubscribe header."""
    g = ctx["glance"]
    public, school, _ = ctx["holidays"]
    ahead = ctx["rules"][0]
    url = f"{SITE_URL}/issues/{TODAY.isoformat()}"
    cell = "padding:8px 6px 0 0;border-top:1px solid #d8d4c7;vertical-align:top"
    rows = "".join(
        f'<tr><td style="{cell}"><b>{fmt(r["date"])}</b></td><td style="{cell}">{email_chip(r["to_jb"])}</td><td style="{cell}">{email_chip(r["to_sg"])}</td></tr>'
        f'<tr><td colspan="3" style="padding:2px 0 8px;color:#55615b;font-size:13px">{esc("; ".join(r["why"]) or "An ordinary working day")}</td></tr>' for r in g["rows"])
    advice = "".join(f'<p style="background:#fdf3cf;padding:10px 12px;border-radius:8px"><b>{esc(a["title"])}.</b> {esc(a["body"])} ({source_links(a)})</p>' for a in ctx["advisories"])
    holiday_items = []
    for h in public:
        holiday_items.append(f'<li><b>{fmt(h["date"])}:</b> {esc(holiday_line(h))}</li>')
    for r in school:
        holiday_items.append(f'<li><b>{esc(r["label"])}:</b> {school_words(r)}</li>')
    holidays_html = f'<ul style="padding-left:18px">{"".join(holiday_items)}</ul>' if holiday_items else "<p>None on either side.</p>"
    rules_html = "".join(f'<p><b>{esc(rule_tag(r))}: {esc(r["title"])}.</b> {esc(r["body"])} ({cited(r, source_links(r))})</p>' for r in ahead) or "<p>None due.</p>"
    sponsor = sponsor_for(TODAY)
    sponsor_html = (f'<p style="border:1px dashed #b9b4a3;padding:10px 12px;border-radius:8px"><b>Sponsor: {esc(sponsor["name"])}.</b> {esc(sponsor["line"])} '
                    f'<a href="{esc(sponsor["url"])}" style="color:#0b5a3c">{esc(sponsor["link_text"])}</a></p>') if sponsor else ""
    h2 = "font-size:18px;margin:26px 0 8px"
    body = f"""<div style="font:16px/1.55 -apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif;color:#14201b;max-width:600px;margin:0 auto">
<p style="color:#55615b;font-size:13px;margin:0">{SITE_NAME}, issue {ctx['number']}, {fmt_long(TODAY)}</p>
<h1 style="font-size:24px;line-height:1.2;margin:6px 0 10px">{weekend_name(g)}, {span(g['first'], g['last'])}</h1>
<p style="font-size:17px"><b>To JB:</b> {direction_words(g['to_jb'])}.<br><b>To Singapore:</b> {direction_words(g['to_sg'])}.</p>
<p><b>Lowest risk in the next two weeks:</b> {quiet_days_line(ctx['days'])}</p>
<table style="width:100%;border-collapse:collapse;font-size:15px"><tr><th style="text-align:left;font-size:12px;color:#55615b">Day</th><th style="text-align:left;font-size:12px;color:#55615b">To JB</th><th style="text-align:left;font-size:12px;color:#55615b">To SG</th></tr>{rows}</table>
<p style="color:#55615b;font-size:13px">The level comes from the calendar and any official traffic advisory. It isn't a queue time. <a href="{SITE_URL}/#method" style="color:#0b5a3c">See the rule</a>.</p>
{advice}
<h2 style="{h2}">Holidays in the next four weeks</h2>{holidays_html}
<h2 style="{h2}">Rule changes in the next four weeks</h2>{rules_html}
{sponsor_html}
<p><a href="{url}" style="display:inline-block;background:#0b5a3c;color:#ffffff;padding:11px 16px;border-radius:8px;text-decoration:none;font-weight:bold">Read the full issue with sources</a></p>
<p style="color:#55615b;font-size:13px;border-top:1px solid #d8d4c7;padding-top:12px;margin-top:26px">You get this email because you confirmed this address at {SITE_HOST}. <a href="{UNSUBSCRIBE_PLACEHOLDER}" style="color:#0b5a3c">Unsubscribe in one click</a>.</p>
</div>"""
    lines = [f"{SITE_NAME}, issue {ctx['number']}, {fmt_long(TODAY)}", "",
             f"{weekend_name(g)}, {span(g['first'], g['last'])}",
             f"To JB: {direction_words(g['to_jb'])}.", f"To Singapore: {direction_words(g['to_sg'])}.",
             f"Lowest risk in the next two weeks: {quiet_days_line(ctx['days'])}", ""]
    for r in g["rows"]:
        lines.append(f"{fmt(r['date'])}: to JB {r['to_jb']}, to SG {r['to_sg']}. {'; '.join(r['why']) or 'An ordinary working day'}")
    lines += ["", "The level comes from the calendar and any official traffic advisory. It isn't a queue time.", ""]
    for a in ctx["advisories"]:
        lines += [f"{a['title']}. {a['body']} ({source_text(a)}: {a['source']})", ""]
    lines.append("Rule changes in the next four weeks:")
    lines += [f"- {rule_tag(r)}: {r['title']}. {r['body']} ({cited(r, source_text(r))}: {r['source']})" for r in ahead] or ["- None due."]
    lines += ["", f"Full issue with sources: {url}", "",
              f"You get this email because you confirmed this address at {SITE_HOST}.", f"Unsubscribe in one click: {UNSUBSCRIBE_PLACEHOLDER}"]
    return body, "\n".join(lines)


def issue_markdown(ctx):
    g, days, beyond, fx = ctx["glance"], ctx["days"], ctx["beyond"], ctx["fx"]
    public, school, _ = ctx["holidays"]
    ahead, recent, later = ctx["rules"]
    lines = [f"# {SITE_NAME}, issue {ctx['number']}, {fmt_long(TODAY)}", "",
             f"**{weekend_name(g)}, {span(g['first'], g['last'])}.** {answer_line(g)}", "",
             f"Read online: {SITE_URL}/issues/{TODAY.isoformat()}", "",
             "| Day | Why | To JB | To SG |", "|---|---|---|---|"]
    for r in g["rows"]:
        lines.append(f"| {fmt(r['date'])} | {'; '.join(r['why']) or 'An ordinary working day'} | {r['to_jb']} | {r['to_sg']} |")
    for a in ctx["advisories"]:
        lines += ["", f"**{a['title']}.** {a['body']} [{a['source_name']}]({a['source']})"]
    lines += ["", "## Holidays in the next four weeks", ""]
    for h in public:
        lines.append(f"- **{fmt(h['date'])}:** {holiday_line(h)}")
    for r in school:
        lines.append(f"- **{r['label']}:** {school_words(r)} [{r['source_name']}]({r['source']})")
    if not public and not school:
        lines.append("None on either side.")
    lines += ["", "## Rule changes in the next four weeks", ""]
    lines += [f"- **{rule_tag(r)}: {r['title']}.** {r['body']} {md_source(r)}" for r in ahead] or ["None due."]
    lines += ["", f"## Day by day, {span(days[0]['date'], days[-1]['date'])}", "",
              "| Date | Why | To JB | To SG |", "|---|---|---|---|"]
    for f in days:
        lines.append(f"| {fmt(f['date'])} | {'; '.join(f['why']) or 'An ordinary working day'} | {f['to_jb']} | {f['to_sg']} |")
    lines += ["", "## Days that reach High after that", ""]
    for f in beyond:
        d = "both directions" if f["to_jb"] == HIGH and f["to_sg"] == HIGH else ("to JB" if f["to_jb"] == HIGH else "to Singapore")
        lines.append(f"- **{fmt(f['date'])}**, {d}: {'; '.join(f['why'])}")
    if not beyond:
        lines.append("None in the next four months.")
    lines += ["", "## Other rules in force", ""]
    for r in later + recent:
        lines.append(f"- **{rule_tag(r)}: {r['title']}.** {r['body']} {md_source(r)}")
    for r in FACTS["standing_rules"]:
        lines.append(f"- **{r['title']}.** {r['body']} {md_source(r)}")
    lines += ["", "## The ringgit this week", "",
              f"S$1 = RM{fx['rate']:.4f} on {fx['date']}, {week_change(fx)}. {FX_RANGE_DAYS}-day range RM{fx['low']:.4f} to RM{fx['high']:.4f}.",
              "", "## The checkpoints when this issue was built", ""]
    for c in ctx["cams"]:
        lines.append(f"![{c['name']}]({SITE_URL}/{ctx['folder_rel']}/{c['file']})")
        lines.append("")
    lines += ["---", f"Built by a script every Sunday at 6 pm Singapore time. The risk level is a calendar rule: {SITE_URL}/#method. Sponsor an issue: {SITE_URL}/sponsor"]
    return "\n".join(lines)


def write_share_card(ctx, path):
    """The picture WhatsApp and Telegram show beside a shared link."""
    g = ctx["glance"]
    green, white, pale, yellow = (11, 90, 60), (255, 255, 255), (220, 235, 227), (242, 194, 48)
    chip = {HIGH: ((180, 35, 24), white), MEDIUM: (yellow, (59, 42, 0)), LOW: ((220, 239, 227), (11, 90, 60))}
    img = Image.new("RGB", SHARE_CARD_SIZE, green)
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((22, 22, SHARE_CARD_SIZE[0] - 22, SHARE_CARD_SIZE[1] - 22), radius=34, outline=white, width=6)
    draw.rounded_rectangle((80, 86, 150, 98), radius=6, fill=yellow)
    draw.text((80, 116), f"{SITE_NAME}: jam risk from the calendar", font=ImageFont.load_default(size=34), fill=pale)
    draw.text((80, 168), f"{weekend_name(g)}, {span(g['first'], g['last'])}", font=ImageFont.load_default(size=58), fill=white)
    y = 290
    for route, w in (("To Johor Bahru", g["to_jb"]), ("To Singapore", g["to_sg"])):
        draw.text((80, y + 6), route, font=ImageFont.load_default(size=44), fill=white)
        fill, ink = chip[w["level"]]
        label_font = ImageFont.load_default(size=40)
        width = draw.textlength(w["level"], font=label_font)
        draw.rounded_rectangle((470, y, 470 + width + 56, y + 66), radius=33, fill=fill, outline=white, width=3)
        draw.text((498, y + 10), w["level"], font=label_font, fill=ink)
        days = "every day shown" if w["level"] == LOW else ", ".join(d.strftime("%a %-d") for d in w["days"])
        draw.text((470 + width + 84, y + 12), days, font=ImageFont.load_default(size=38), fill=pale)
        y += 108
    draw.text((80, 540), f"Not a queue time. Holidays and rule changes with sources at {SITE_HOST}", font=ImageFont.load_default(size=26), fill=pale)
    img.save(path, "PNG", optimize=True)


# ---------- other pages ----------

def js_limits():
    """The numbers in lib/limits.js, so pages quote what the API enforces."""
    text = (ROOT / "lib" / "limits.js").read_text()
    return {name: int(value) for name, value in re.findall(r"^export const (\w+) = (\d+);", text, re.M)}


def counted_figures(manifest, readers):
    """Figures for the sponsor page. Each one is counted from this site's own
    records at build time. A count that is missing or zero is left out."""
    figures = []
    if manifest:
        first = dt.date.fromisoformat(min(m["date"] for m in manifest))
        figures.append((f"{len(manifest):,}", "issues published", f"since {first.strftime('%-d %b %Y')}, counted from the archive on {fmt(TODAY)} {TODAY.year}"))
    if readers and readers["confirmed"] > 0:
        figures.append((f"{readers['confirmed']:,}", "confirmed email readers",
                        f"each one clicked a link to confirm, counted on {fmt_iso(readers['counted'])}"))
    return figures


def render_payment_slot():
    if not SPONSOR_PAYMENT_URL:
        return ""
    return f'<p><a class="btn" href="{esc(SPONSOR_PAYMENT_URL)}" rel="noopener">Pay for a booked slot</a></p>'


def write_sponsor_page(manifest, readers):
    figures = counted_figures(manifest, readers)
    tiles = "".join(f'<div class="figure"><b>{number}</b><span>{esc(label)}</span><small>{esc(note)}</small></div>' for number, label, note in figures)
    numbers = f"""<h2>The numbers</h2>
<div class="figures">{tiles}</div>
<p class="small muted">We count these ourselves at each build. We don't track opens or clicks, so we have no open rate to quote and won't estimate one.</p>""" if figures else ""
    limits = js_limits()
    body = f"""<div class="read">
<h1>Sponsor one issue of {SITE_NAME}</h1>
<p class="lead">{SITE_NAME} tells people who cross between Johor Bahru and Singapore what the coming weekend looks like: the calendar-based jam risk, holidays on both sides and rule changes, each with its source.</p>
{numbers}
<h2>What you get</h2>
<ul class="facts">
<li><span class="when">One slot, one sponsor</span><span class="what">Your name, two plain lines and one link, in that Sunday's email and on that issue's page for good. Nobody else is in the issue.</span></li>
<li><span class="when">S${SPONSOR_PRICE_SGD} an issue</span><span class="what">A flat price. You pay only after we agree the date and the wording.</span></li>
<li><span class="when">Clearly labelled</span><span class="what">The slot is marked "Sponsor" and sits apart from the facts. A script builds every issue from dated sources, and a sponsor can't change what an issue says.</span></li>
<li><span class="when">No tracking</span><span class="what">Your link is a plain link. We add no pixels and no redirect, so add your own campaign tag if you want to count visits.</span></li>
</ul>
<h2>What the slot looks like</h2>
<div class="slot"><span class="tag">Sponsor</span><p><b>Your business name.</b> Two plain lines about what you offer people who cross the Causeway. <a href="#enquire">Your link</a></p></div>
{render_payment_slot()}
<section class="card" id="enquire" aria-labelledby="enquire-h" style="margin-top:28px">
<h2 id="enquire-h">Ask about a date</h2>
<div id="contact-open">
<p class="sub">Your message goes straight to the owner's inbox by email. The site doesn't store it and nothing you write here is public.</p>
<form class="stack" id="contactform" method="post" action="/api/contact">
<input type="hidden" name="topic" value="sponsor">
<div><label for="c-name">Your name</label><input id="c-name" name="name" autocomplete="name" maxlength="{limits['MAX_NAME_CHARS']}"></div>
<div><label for="c-org">Business</label><input id="c-org" name="organisation" autocomplete="organization" maxlength="{limits['MAX_NAME_CHARS']}"></div>
<div><label for="c-email">Email address for the reply</label><input type="email" id="c-email" name="email" required autocomplete="email" inputmode="email" maxlength="{limits['MAX_EMAIL_CHARS']}"></div>
<div><label for="c-message">Which Sunday, and what you'd like to say</label><textarea id="c-message" name="message" required maxlength="{limits['MAX_MESSAGE_CHARS']}"></textarea></div>
<div><button type="submit">Send enquiry</button></div>
</form>
<p class="msg" id="contactmsg" role="status" aria-live="polite"></p>
</div>
<p class="closed" id="contact-closed" hidden>The enquiry form isn't open yet. Until it opens, no message can be sent from this page.</p>
</section><script>{CONTACT_SCRIPT}</script>
</div>"""
    (PUBLIC / "sponsor.html").write_text(page(
        f"Sponsor {SITE_NAME}: one plain-text slot per Sunday issue", body,
        f"One sponsor per issue of {SITE_NAME}, the Sunday briefing for people who cross between Johor Bahru and Singapore. S${SPONSOR_PRICE_SGD}, plain text, no tracking.",
        "/sponsor"))


def write_privacy_page():
    limits = js_limits()
    body = f"""<div class="read">
<h1>What {SITE_NAME} stores about you</h1>
<p class="lead">Short version: your email address if you sign up, and nothing else that names you. This page lists every record the site's code writes. Last revised {fmt(TODAY)} {TODAY.year}.</p>

<h2>If you only read the site</h2>
<p>The pages set no cookies and load no analytics, adverts, fonts or scripts from anyone else. The camera photos are copies saved on this site, so your browser doesn't contact LTA. Our hosting provider keeps its own short-term access logs, which include IP addresses, as every web host does. We don't copy or analyse them. The calendar file works the same way: your calendar app fetches it as a browser fetches a page, and we keep no list of who subscribes.</p>

<h2>If you sign up for the email</h2>
<ul class="facts">
<li><span class="when">When you ask to sign up</span><span class="what">We save your email address and the time you asked, then email you a link. The link works for {limits['CONFIRM_LINK_HOURS']} hours.</span></li>
<li><span class="when">When you confirm</span><span class="what">We add the time you confirmed. That record of address, time asked and time confirmed is all we hold about a reader.</span></li>
<li><span class="when">If you never confirm</span><span class="what">You get no further email, and the weekly clean-up deletes your address once it's {limits['PENDING_KEEP_DAYS']} days old. The clean-up runs once a week with the Sunday send, so an unconfirmed address can stay for up to {limits['PENDING_KEEP_DAYS'] + DAYS_BETWEEN_CLEAN_UPS} days after your latest request. Asking again restarts that count.</span></li>
<li><span class="when">When you unsubscribe</span><span class="what">Your record is deleted at once. Every issue has a one-click unsubscribe link in its footer and in the header your mail app reads.</span></li>
</ul>
<p>Each address is one private file in our hosting provider's file storage. An email delivery provider sends the messages, so it handles your address to deliver them and keeps its own delivery records for a time under its own rules. Unsubscribing deletes our record and doesn't reach those. Each Sunday a scheduled job on our code host reads the list to send the issue and keeps no copy. We don't sell or rent the list, nobody else gets it, and sponsors never see it.</p>
<p>The first version of this site saved an address as soon as it was typed in, before the confirmation step existed. We send those addresses nothing. They stay in storage until we email each one a single request to confirm, and from then on the rules above apply: no confirmation, no more email, and the address is deleted.</p>

<h2>What we keep to stop abuse</h2>
<p>The sign-up form counts attempts so nobody can use it to flood an inbox. For each connection we keep a counter under a scrambled code made from the IP address, for {limits['SIGNUP_IP_WINDOW_MINUTES']} minutes of counting. For each email address we keep a counter under a scrambled code made from the address, for {limits['MAIL_PER_ADDRESS_WINDOW_HOURS']} hours of counting, which caps the emails one address can get at {limits['MAIL_PER_ADDRESS_MAX']} a day. The owner's own pages count wrong owner keys per connection for {limits['OWNER_FAIL_WINDOW_MINUTES']} minutes in the same way. The counters hold a start time and a number. We never store the IP address itself, and the weekly clean-up deletes counters older than {limits['RATE_KEEP_DAYS']} days, so a counter can stay for up to {limits['RATE_KEEP_DAYS'] + DAYS_BETWEEN_CLEAN_UPS} days.</p>

<h2>What the emails contain</h2>
<p>The same issue you can read on the site. We add no tracking pixels and don't rewrite links, so we can't tell whether you opened an email or what you clicked.</p>

<h2>The contact form</h2>
<p>A message sent through the <a href="/sponsor#enquire">contact form</a> is emailed to the owner with your address as the reply address. The site doesn't store it. The form counts attempts per connection for {limits['CONTACT_IP_WINDOW_MINUTES']} minutes the same way sign-up does.</p>

<h2>Your choices</h2>
<p>Unsubscribe with the link in any issue and your record is gone. To ask what we hold or to have something corrected or deleted, use the <a href="/sponsor#enquire">contact form</a> and say it's a privacy request.</p>
</div>"""
    (PUBLIC / "privacy.html").write_text(page(
        f"Privacy: what {SITE_NAME} stores about you", body,
        f"{SITE_NAME} stores an email address only if you sign up, with the time you asked and the time you confirmed. No cookies, no analytics, no tracking in emails.",
        "/privacy"))


OWNER_FIGURES = (("confirmed", "confirmed readers"), ("waiting_to_confirm", "waiting to confirm"),
                 ("legacy_unconfirmed", "old sign-ups never asked to confirm"))

OWNER_SCRIPT = """
(function(){
  var f=document.getElementById('ownerform'),out=document.getElementById('ownerout'),msg=document.getElementById('ownermsg');
  f.addEventListener('submit',function(e){
    e.preventDefault();
    msg.textContent='Counting...';
    fetch('/api/stats',{headers:{authorization:'Bearer '+f.key.value}})
      .then(function(r){return r.json().then(function(j){return [r.status,j]})})
      .then(function(x){
        if(x[0]===429){msg.textContent='Too many wrong keys from this connection. Wait BLOCK_MINUTES minutes, then try again.';return}
        if(x[0]!==200){msg.textContent=x[0]===403?'That key was refused.':'The counter is not switched on yet.';return}
        var j=x[1];
        out.querySelectorAll('[data-figure]').forEach(function(b){b.textContent=j[b.getAttribute('data-figure')];b.className=''});
        msg.textContent='Counted '+new Date(j.counted_at).toLocaleString();
      }).catch(function(){msg.textContent='We could not reach the server.'});
  });
})();
"""


def write_owner_page():
    # The three figures are on the page from the start, each with a grey block
    # where its number goes, so the count fills them in and moves nothing.
    tiles = "".join(f'<div class="figure"><b class="blank" data-figure="{key}"></b><span>{label}</span></div>' for key, label in OWNER_FIGURES)
    body = f"""<div class="read">
<h1>Confirmed sign-ups</h1>
<p class="lead">The key goes to this site only, in a request header, and this page doesn't save it.</p>
<form class="sub" id="ownerform">
<div><label for="key">Owner key</label><input type="password" id="key" name="key" required autocomplete="off"></div>
<button type="submit">Count</button>
</form>
<div id="ownerout" role="status" aria-live="polite">
<p class="msg short" id="ownermsg"></p>
<div class="figures">{tiles}</div>
</div>
</div>
<script>{OWNER_SCRIPT.replace("BLOCK_MINUTES", str(js_limits()["OWNER_FAIL_WINDOW_MINUTES"]))}</script>"""
    (PUBLIC / "owner.html").write_text(page(f"Owner counter | {SITE_NAME}", body, "Counts confirmed sign-ups for the owner.", "/owner", index=False))


# ---------- site assembly ----------

def load_manifest():
    path = ISSUES / "issues.json"
    return json.loads(path.read_text()) if path.exists() else []


def write_feed(manifest):
    items = []
    for m in manifest[:20]:
        items.append(f"""<item><title>{esc(m['title'])}</title><link>{SITE_URL}/issues/{m['date']}</link><guid>{SITE_URL}/issues/{m['date']}</guid>
<pubDate>{dt.datetime.fromisoformat(m['date']).strftime('%a, %d %b %Y 18:00:00 +0800')}</pubDate><description>{esc(m['summary'])}</description></item>""")
    (PUBLIC / "feed.xml").write_text(f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel><title>{SITE_NAME}</title><link>{SITE_URL}</link><description>The coming weekend on the Johor to Singapore Causeway: calendar-based jam risk, holidays on both sides and rule changes, each with its source. Every Sunday.</description>
{''.join(items)}</channel></rss>""")


def ics_text(value):
    """Escape a value for a calendar file (RFC 5545, section 3.3.11)."""
    return str(value).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def ics_fold(line):
    """Split one line so no piece is longer than 75 bytes. A continuation
    starts with a space, and a letter of several bytes is never cut in two."""
    pieces, piece, size = [], "", 0
    for ch in line:
        width = len(ch.encode())
        if size + width > CALENDAR_LINE_BYTES:
            pieces.append(piece)
            piece, size = " ", 1
        piece += ch
        size += width
    return pieces + [piece]


def calendar_summary(f):
    if f["to_jb"] == f["to_sg"]:
        return f"Causeway: {f['to_jb']} jam risk both ways"
    return f"Causeway: {f['to_jb']} jam risk to JB, {f['to_sg']} to Singapore"


def calendar_entries(ctx):
    """(id, date, title, text) for each all-day entry: every day of the
    fortnight above Low, the far-off High days, and each rule change that has
    a day to sit on."""
    entries = []
    for f in ctx["days"] + ctx["far_high"]:
        if f["to_jb"] == LOW and f["to_sg"] == LOW:
            continue
        text = f"{'; '.join(f['why'])}. A calendar rule sets the level and measures no traffic. {SITE_URL}/#method"
        entries.append((f"risk-{f['date'].isoformat()}", f["date"], calendar_summary(f), text))
    ahead, _, later = ctx["rules"]
    for r in ahead + later:
        if r.get("month_only"):
            continue
        links = " ".join(x["source"] for x in [r] + r.get("also", []))
        text = f"{r['body']}\n\n{source_label(r)} {source_text(r)}: {links}"
        slug = re.sub(r"[^a-z0-9]+", "-", r["title"].lower()).strip("-")
        entries.append((f"rule-{r['date']}-{slug}", r["when"], f"Rule change: {r['title']}", text))
    return entries


def write_calendar(ctx):
    """A calendar a reader subscribes to once. Each build rewrites it, and an
    entry keeps its id from build to build, so a calendar app updates the
    entry it has instead of adding a second one."""
    stamp = TODAY.strftime("%Y%m%dT100000Z")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", f"PRODID:-//{SITE_NAME}//EN", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
             f"X-WR-CALNAME:{ics_text(SITE_NAME)}",
             "X-WR-CALDESC:" + ics_text("Jam risk days on the Johor to Singapore Causeway and dated rule changes, from a calendar rule."),
             f"REFRESH-INTERVAL;VALUE=DURATION:{CALENDAR_REFRESH}", f"X-PUBLISHED-TTL:{CALENDAR_REFRESH}"]
    for uid, date, title, text in calendar_entries(ctx):
        lines += ["BEGIN:VEVENT", f"UID:{uid}@{SITE_HOST}", f"DTSTAMP:{stamp}",
                  f"DTSTART;VALUE=DATE:{date.strftime('%Y%m%d')}", f"DTEND;VALUE=DATE:{(date + dt.timedelta(days=1)).strftime('%Y%m%d')}",
                  f"SUMMARY:{ics_text(title)}", f"DESCRIPTION:{ics_text(text)}", "TRANSP:TRANSPARENT", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    folded = [piece for line in lines for piece in ics_fold(line)]
    (PUBLIC / CALENDAR_FILE).write_bytes(("\r\n".join(folded) + "\r\n").encode())


def write_sitemap(manifest):
    urls = [f"{SITE_URL}/", f"{SITE_URL}/sponsor", f"{SITE_URL}/privacy"] + [f"{SITE_URL}/issues/{m['date']}" for m in manifest]
    body = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
    (PUBLIC / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>\n')
    (PUBLIC / "robots.txt").write_text(f"User-agent: *\nDisallow: /api/\nDisallow: /owner\n\nSitemap: {SITE_URL}/sitemap.xml\n")


def retire_legacy_links():
    """Issues published before the sponsor page pointed sponsors at a public
    GitHub issue. Their pages are never rebuilt, so repoint that one link."""
    for path in ISSUES.glob("*.html"):
        text = path.read_text()
        if LEGACY_SPONSOR_URL in text:
            path.write_text(text.replace(LEGACY_SPONSOR_URL, "/sponsor"))


def article_ld(title, description, path):
    return {"@context": "https://schema.org", "@type": "Article", "headline": title, "description": description,
            "datePublished": f"{TODAY.isoformat()}T18:00:00+08:00", "mainEntityOfPage": SITE_URL + path,
            "author": {"@type": "Organization", "name": SITE_NAME}, "publisher": {"@type": "Organization", "name": SITE_NAME}}


def write_index(manifest, ctx, sections, description, image):
    g = ctx["glance"]
    archive = "".join(f'<li><a href="/issues/{m["date"]}"><b>{esc(m["title"])}</b><span>{esc(m["summary"])}</span></a></li>' for m in manifest)
    body = f"""
<h1>Should you cross the Causeway this weekend?</h1>
<div id="latest">
{sections}
</div>
<div class="read">
<h2 id="archive">Archive</h2>
<ul class="archive">{archive}</ul>
{render_method()}
</div>
"""
    title = f"Causeway jam risk this weekend, {short_span(g['first'], g['last'])} | {SITE_NAME}"
    ld = {"@context": "https://schema.org", "@type": "WebSite", "name": SITE_NAME, "url": SITE_URL + "/", "description": description}
    (PUBLIC / "index.html").write_text(page(title, body, description, "/", image=image, json_ld=ld))


def build_site(live):
    """Write every page from data already gathered. No network use here, so
    tests can call it with made-up data."""
    PUBLIC.mkdir(exist_ok=True)
    ISSUES.mkdir(exist_ok=True)
    EMAIL_OUT.mkdir(exist_ok=True)
    manifest = [m for m in load_manifest() if m["date"] != TODAY.isoformat()]
    number = len(manifest) + 1
    sg_ph, my_ph, sources = live["holidays"]
    days, beyond = forecast(sg_ph, my_ph)
    folder_rel = f"issues/{TODAY.isoformat()}"
    ctx = dict(number=number, days=days, beyond=beyond, glance=glance(sg_ph, my_ph), far_high=high_days_beyond(sg_ph, my_ph), holidays=holidays_ahead(sg_ph, my_ph, sources),
               advisories=advisories_now(), rules=rule_groups(), fx=live["fx"], cams=live["cams"], stamp=live["stamp"], folder_rel=folder_rel)
    g = ctx["glance"]

    (PUBLIC / folder_rel).mkdir(parents=True, exist_ok=True)
    image = f"/{folder_rel}/share.png"
    write_share_card(ctx, PUBLIC / folder_rel / "share.png")

    sections = issue_sections(ctx)
    summary = f"{weekend_name(g)}, {span(g['first'], g['last'])}. {answer_line(g)} {next_change_line(ctx['rules'][0])}"
    subject = subject_line(g)
    issue_path = f"/issues/{TODAY.isoformat()}"
    issue_title = f"Causeway jam risk, {short_span(g['first'], g['last'])} {g['last'].year} | {SITE_NAME}"
    issue_body = f'<p class="kicker">Issue {number}, {fmt_long(TODAY)}</p><h1>Causeway jam risk, {short_span(g["first"], g["last"])}</h1>{sections}'
    (ISSUES / f"{TODAY.isoformat()}.html").write_text(
        page(issue_title, issue_body, summary, issue_path, image=image, json_ld=article_ld(issue_title, summary, issue_path)))
    manifest.insert(0, {"date": TODAY.isoformat(), "title": f"Issue {number}, {fmt_long(TODAY)}", "summary": summary})
    (ISSUES / "issues.json").write_text(json.dumps(manifest, indent=1))

    email_html, email_text = render_email(ctx)
    (EMAIL_OUT / "latest.html").write_text(email_html)
    (EMAIL_OUT / "latest.txt").write_text(email_text)
    (EMAIL_OUT / "latest.json").write_text(json.dumps({"date": TODAY.isoformat(), "subject": subject}))
    (PUBLIC / "latest.md").write_text(issue_markdown(ctx))
    (PUBLIC / "latest-title.txt").write_text(f"{SITE_NAME} {TODAY.isoformat()}: {subject}\n")

    retire_legacy_links()
    write_feed(manifest)
    write_calendar(ctx)
    write_sitemap(manifest)
    write_index(manifest, ctx, sections, summary, image)
    write_sponsor_page(manifest, live.get("readers"))
    write_privacy_page()
    write_owner_page()
    return number, summary


def main():
    check_archive_is_current(load_manifest())
    stamp, cams = fetch_cameras()
    cams = save_camera_images(cams, PUBLIC / "issues" / TODAY.isoformat())
    live = {"stamp": stamp, "cams": cams, "holidays": fetch_holidays(), "fx": fetch_fx(), "readers": fetch_reader_count()}
    number, summary = build_site(live)
    print(f"built issue {number} for {TODAY}: {summary}")


if __name__ == "__main__":
    main()
