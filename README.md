# Brasswork Makerspace: AI drafts, a person decides

Reads makerspace applications, checks them against the area rules with plain code, drafts a short
note for the reviewer, and (from v1.0) gives staff a web app to make the decision.
**Nothing in this project decides anything about an applicant.**

Status: **v0.1** (offline pipeline). Model drafting, the review app and `eval.md` arrive in v1.0.

## Setup
Needs Python 3.10 or newer.

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt  # only installs tzdata (time-zone data for Windows)
```

Put the files CMTPL sent in a folder called `data/` (it is git-ignored):
`applications.jsonl`, `areas.json`, `labelled_sample.jsonl`.

## Run the pipeline
```bash
python -m brasswork --input data --output output --offline
```
`--offline` makes no network call and needs no key. In v0.1 the offline drafter is the only drafter.

## Run the tests
```bash
python -m unittest discover -s tests -v
```

## What it writes (in `--output`)
| File | Contents |
|---|---|
| `rejected.csv` | `line_number, application_id, reason` for lines that cannot be used |
| `superseded.csv` | `application_id, replaced_by` for earlier submissions of a repeat applicant |
| `rule_checks.csv` | one row per area and check: `area_open`, `age`, `induction`, `availability` |
| `drafts.jsonl` | one draft per current application |

Reading `rule_checks.csv`: `pass`, `fail`, or `unclear` (data missing or odd, so a person must look).
`induction = fail` only means no valid induction is on record yet, which is normal for newcomers.

## Decisions the code makes (assumptions)
- Everything is judged on the `as_of` date in `areas.json` (1 Dec 2026).
- Age comes from `date_of_birth`, never `stated_age`; a mismatch is flagged.
- An induction is valid through the 12-month anniversary of its completion date (inclusive).
- Same person = same normalised name + date of birth. Email alone is never enough (siblings share one).
- A second line with an already-accepted `application_id` goes to `rejected.csv`.
- Unknown area -> `area_open = unclear`; closed area -> `area_open = fail`. No other rows for either.
- Missing time zone or missing windows -> `availability = unclear`.
- Window ending `00:00` means end of day.
