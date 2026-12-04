"""Step 2: people who apply more than once. The latest submission wins."""
import re
import unicodedata
from datetime import datetime, timezone

_INVISIBLE = re.compile(r"[\u200b-\u200f\u2060\ufeff\u00a0]")
_EARLIEST = datetime.min.replace(tzinfo=timezone.utc)


def norm_text(value):
    """Lowercase, NFKC-normalise, drop invisible characters, squeeze spaces."""
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFKC", value)
    value = _INVISIBLE.sub("", value)
    return re.sub(r"\s+", " ", value).strip().lower()


def person_key(record):
    """Identify the person behind a submission.

    Name + date of birth is the main key. Email alone is NOT used, because
    family members can share one (the Kulkarni children do).
    If there is no usable date of birth we fall back to name + email, and if
    even that is missing the submission stays on its own.
    """
    a = record.get("applicant") or {}
    name = norm_text(a.get("name"))
    dob = norm_text(a.get("date_of_birth"))
    email = norm_text(a.get("email"))
    if name and dob:
        return ("name+dob", name, dob)
    if name and email:
        return ("name+email", name, email)
    return ("single", record["application_id"])


def dedupe(records):
    """Returns (current, superseded).

    current    : records to keep, in original file order
    superseded : list of dicts {application_id, replaced_by}
    """
    groups = {}
    for rec in records:
        groups.setdefault(person_key(rec), []).append(rec)

    replaced = {}  # application_id -> id of the submission that replaced it
    for group in groups.values():
        if len(group) == 1:
            continue
        # Latest submitted_at wins; ties go to the later line in the file.
        group.sort(key=lambda r: (r["_submitted"] or _EARLIEST, r["_line"]))
        winner = group[-1]
        for old in group[:-1]:
            replaced[old["application_id"]] = winner["application_id"]

    current = [r for r in records if r["application_id"] not in replaced]
    superseded = [{"application_id": r["application_id"],
                   "replaced_by": replaced[r["application_id"]]}
                  for r in records if r["application_id"] in replaced]
    return current, superseded
