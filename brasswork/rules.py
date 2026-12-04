"""Step 3: check each application against areas.json.

Pure code, no model. For every requested area we produce rows with
check in {area_open, age, induction, availability} and
result in {pass, fail, unclear}.

Reading the results:
  pass    the rule is met
  fail    the rule is not met
  unclear the data is missing or odd, so a person has to look
Note: "fail" on `induction` just means no valid induction is on record yet.
That is the normal case for a newcomer, not a reason to decline.
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MIN_OVERLAP_MINUTES = 60
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


# ---------------------------------------------------------------- helpers
def parse_date(value):
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        return None


def age_on(dob, as_of):
    """Whole years between dob and as_of."""
    return as_of.year - dob.year - ((as_of.month, as_of.day) < (dob.month, dob.day))


def add_one_year(d):
    try:
        return d.replace(year=d.year + 1)
    except ValueError:  # 29 Feb -> 28 Feb
        return d.replace(year=d.year + 1, day=28)


def day_index(name):
    if not isinstance(name, str) or len(name.strip()) < 3:
        return None
    try:
        return DAYS.index(name.strip()[:3].lower())
    except ValueError:
        return None


def parse_hhmm(value):
    """'17:30' -> minutes since midnight. '24:00' is allowed. None if bad."""
    if not isinstance(value, str):
        return None
    parts = value.strip().split(":")
    if len(parts) != 2 or not all(p.isdigit() for p in parts):
        return None
    h, m = int(parts[0]), int(parts[1])
    if m > 59 or h > 24 or (h == 24 and m != 0):
        return None
    return h * 60 + m


def row(app_id, area_id, check, result, detail):
    return {"application_id": app_id, "area_id": area_id, "check": check,
            "result": result, "detail": detail}


def fmt_min(m):
    m %= 24 * 60
    return f"{m // 60:02d}:{m % 60:02d}"


# ----------------------------------------------------------------- checks
def check_age(app, area, as_of):
    a = app.get("applicant") or {}
    dob = parse_date(a.get("date_of_birth"))
    if dob is None:
        return "unclear", "date of birth missing or not YYYY-MM-DD"
    if dob > as_of:
        return "unclear", f"date of birth {dob} is in the future"
    age = age_on(dob, as_of)

    note = ""
    stated = a.get("stated_age")
    try:
        if stated not in (None, "") and int(stated) != age:
            note = f" (note: stated_age {stated} does not match date of birth; using date of birth)"
    except (TypeError, ValueError):
        note = " (note: stated_age is not a number; using date of birth)"

    if age < area["min_age"]:
        return "fail", f"age {age} is below minimum {area['min_age']}{note}"
    if age < area["guardian_below"]:
        g = app.get("guardian")
        if isinstance(g, dict) and isinstance(g.get("name"), str) and g["name"].strip():
            return "pass", f"age {age}; under {area['guardian_below']} and a guardian is named{note}"
        return "fail", f"age {age}; under {area['guardian_below']} so a named guardian is required, none given{note}"
    return "pass", f"age {age}, meets minimum {area['min_age']}{note}"


def check_induction(app, area, as_of):
    needed = area["induction"]
    entries = app.get("inductions")
    if not isinstance(entries, list):
        entries = []
    matching = [e for e in entries if isinstance(e, dict) and e.get("induction") == needed]
    if not matching:
        return "fail", f"no {needed} induction on record"

    odd, expired_on = [], None
    for e in matching:
        done = parse_date(e.get("completed_on"))
        if done is None:
            odd.append(f"unreadable completed_on {e.get('completed_on')!r}")
            continue
        if done > as_of:
            odd.append(f"completed_on {done} is in the future")
            continue
        valid_until = add_one_year(done)  # valid through the anniversary (inclusive)
        if as_of <= valid_until:
            return "pass", f"{needed} completed {done}, valid until {valid_until}"
        if expired_on is None or valid_until > expired_on:
            expired_on = valid_until
    if odd:
        return "unclear", f"{needed}: " + "; ".join(odd)
    return "fail", f"{needed} expired on {expired_on}"


def _intervals_for_windows(windows, tz, slot_tz, week_start):
    """Turn applicant windows into (start, end) datetimes in slot_tz, in the
    reference week. Returns (intervals, problems)."""
    out, problems = [], []
    for w in windows:
        if not isinstance(w, dict):
            problems.append("a window is not an object")
            continue
        d, f, t = day_index(w.get("day")), parse_hhmm(w.get("from")), parse_hhmm(w.get("to"))
        if d is None or f is None or t is None:
            problems.append(f"unreadable window {w!r}")
            continue
        if t <= f:
            # "21:00 -> 00:00" means to midnight; anything else crosses midnight
            t += 24 * 60
        day = week_start + timedelta(days=d)
        midnight = datetime(day.year, day.month, day.day, tzinfo=tz)
        start = midnight + timedelta(minutes=f)
        end = midnight + timedelta(minutes=t)
        out.append((start.astimezone(slot_tz), end.astimezone(slot_tz)))
    return out, problems


def check_availability(app, area, as_of, slot_tz_name):
    av = app.get("availability")
    if not isinstance(av, dict):
        return "unclear", "no availability given"
    windows = av.get("windows")
    if not isinstance(windows, list) or not windows:
        notes = av.get("notes")
        extra = f"; free-text notes say: {notes!r}" if isinstance(notes, str) and notes.strip() else ""
        return "unclear", "no availability windows given" + extra
    tz_name = av.get("timezone")
    if not isinstance(tz_name, str) or not tz_name.strip():
        return "unclear", "availability has no time zone, so windows cannot be compared"
    try:
        tz = ZoneInfo(tz_name.strip())
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return "unclear", f"unknown time zone {tz_name!r}"

    slot_tz = ZoneInfo(slot_tz_name)
    week_start = as_of - timedelta(days=as_of.weekday())  # Monday of the as_of week
    mine, problems = _intervals_for_windows(windows, tz, slot_tz, week_start)

    slots = []
    for s in area.get("open_slots", []):
        d, f, t = day_index(s[0]), parse_hhmm(s[1]), parse_hhmm(s[2])
        if d is None or f is None or t is None:
            continue
        day = week_start + timedelta(days=d)
        mid = datetime(day.year, day.month, day.day, tzinfo=slot_tz)
        slots.append((mid + timedelta(minutes=f), mid + timedelta(minutes=t), s))

    best, best_txt = 0.0, ""
    for a_start, a_end in mine:
        for s_start, s_end, s in slots:
            # try the week before/after too, in case a window wraps past Sunday night
            for shift in (-7, 0, 7):
                sh = timedelta(days=shift)
                ov = (min(a_end, s_end + sh) - max(a_start, s_start + sh)).total_seconds() / 60
                if ov > best:
                    best = ov
                    best_txt = (f"{a_start:%a} {a_start:%H:%M}-{a_end:%H:%M} (in {slot_tz_name}) "
                                f"vs slot {s[0]} {s[1]}-{s[2]}")
    if best >= MIN_OVERLAP_MINUTES:
        return "pass", f"best overlap {int(best)} min: {best_txt}"
    if problems:
        return "unclear", "no 60-minute overlap among readable windows; " + "; ".join(problems)
    if best > 0:
        return "fail", f"best overlap only {int(best)} min (need {MIN_OVERLAP_MINUTES}): {best_txt}"
    return "fail", "no availability window overlaps an open slot"


# ------------------------------------------------------------------- main
def check_application(app, areas_by_id, as_of, slot_tz_name):
    """All rule rows for one application, one block per requested area."""
    app_id = app["application_id"]
    rows, seen = [], set()
    for area_id in app.get("requested_areas", []):
        if not isinstance(area_id, str) or not area_id.strip():
            continue
        area_id = area_id.strip()
        if area_id in seen:
            continue
        seen.add(area_id)

        area = areas_by_id.get(area_id)
        if area is None:
            rows.append(row(app_id, area_id, "area_open", "unclear",
                            f"{area_id} is not a known area"))
            continue
        if area.get("status") != "open":
            until = area.get("closed_until")
            why = area.get("note") or "area is not open"
            rows.append(row(app_id, area_id, "area_open", "fail",
                            f"status {area.get('status')!r}"
                            + (f" until {until}" if until else "") + f". {why}"))
            continue

        rows.append(row(app_id, area_id, "area_open", "pass", "area is open"))
        for check, fn in (("age", check_age), ("induction", check_induction)):
            result, detail = fn(app, area, as_of)
            rows.append(row(app_id, area_id, check, result, detail))
        result, detail = check_availability(app, area, as_of, slot_tz_name)
        rows.append(row(app_id, area_id, "availability", result, detail))
    return rows
