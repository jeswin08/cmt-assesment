"""Step 1: read applications.jsonl line by line and validate every line.

A line that cannot be used goes into the `rejected` list with a reason.
Nothing in here is allowed to raise because of bad data.
"""
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

# Used only to recover an id from a line whose JSON is broken (for rejected.csv).
_ID_RE = re.compile(r'"application_id"\s*:\s*"([^"]*)"')


def is_text(value):
    """True if value is a string with something other than whitespace in it."""
    return isinstance(value, str) and value.strip() != ""


def parse_submitted_at(value, default_tz):
    """Parse an ISO 8601 timestamp. Naive times are assumed to be in default_tz.
    Returns an aware datetime, or None if it cannot be parsed."""
    if not is_text(value):
        return None
    text = value.strip()
    if text[-1:] in ("Z", "z"):          # Python < 3.11 cannot read a trailing Z
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=default_tz)
    return dt


def validate(record):
    """Return None if the record is usable, otherwise the reason it is not.

    Required (data dictionary): application_id, applicant name, at least one
    way to contact the applicant (email or phone), at least one requested area.
    """
    if not is_text(record.get("application_id")):
        return "missing application_id"
    applicant = record.get("applicant")
    if not isinstance(applicant, dict):
        return "missing applicant"
    if not is_text(applicant.get("name")):
        return "missing applicant name"
    if not (is_text(applicant.get("email")) or is_text(applicant.get("phone"))):
        return "no way to contact applicant (no email and no phone)"
    areas = record.get("requested_areas")
    if not isinstance(areas, list) or not any(is_text(a) for a in areas):
        return "no requested area"
    return None


def load_applications(path, slot_tz="Asia/Kolkata"):
    """Read the file. Returns (records, rejected).

    records  : list of dicts, each the original object plus
               "_line" (1-based line number) and "_submitted" (aware datetime or None)
    rejected : list of dicts with line_number, application_id, reason
    """
    tz = ZoneInfo(slot_tz)
    records, rejected = [], []
    seen_ids = {}  # application_id -> line number of the first accepted line

    # errors="replace": a stray bad byte must not stop the whole run.
    with open(path, encoding="utf-8", errors="replace", newline="") as fh:
        for line_number, raw in enumerate(fh, start=1):
            text = raw.strip().lstrip("\ufeff")
            if not text:
                continue  # blank line: nothing to report

            try:
                obj = json.loads(text)
            except (json.JSONDecodeError, RecursionError) as exc:
                m = _ID_RE.search(text)
                rejected.append({
                    "line_number": line_number,
                    "application_id": m.group(1) if m else "",
                    "reason": f"invalid JSON: {exc}",
                })
                continue

            if not isinstance(obj, dict):
                rejected.append({"line_number": line_number, "application_id": "",
                                 "reason": "line is not a JSON object"})
                continue

            app_id = obj.get("application_id")
            app_id_str = app_id.strip() if isinstance(app_id, str) else ""

            reason = validate(obj)
            if reason:
                rejected.append({"line_number": line_number,
                                 "application_id": app_id_str, "reason": reason})
                continue

            if app_id_str in seen_ids:
                rejected.append({
                    "line_number": line_number, "application_id": app_id_str,
                    "reason": f"duplicate application_id (already accepted from line {seen_ids[app_id_str]})",
                })
                continue

            seen_ids[app_id_str] = line_number
            obj["application_id"] = app_id_str
            obj["_line"] = line_number
            obj["_submitted"] = parse_submitted_at(obj.get("submitted_at"), tz)
            records.append(obj)

    return records, rejected
