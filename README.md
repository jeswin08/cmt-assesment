# Brasswork Makerspace: AI drafts, a person decides

Reads makerspace applications, checks them against the area rules with plain code, drafts a short
note for the reviewer, and (from v1.0) gives staff a web app to make the decision.
**Nothing in this project decides anything about an applicant.**

Status: **v1.0**.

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
Offline (no network, no key):
```bash
python -m brasswork --input data --output output --offline
```
With a model: copy `.env.example` to `.env` and fill in the three values (or export them in the shell). Never commit `.env`.
```bash
cp .env.example .env      # then edit .env
python -m brasswork --input data --output output
```
Example values (check your provider's current model names):

| Provider | `LLM_BASE_URL` | `LLM_MODEL` |
|---|---|---|
| Groq | `https://api.groq.com/openai/v1` | a model from console.groq.com |
| OpenRouter | `https://openrouter.ai/api/v1` | a `:free` model from openrouter.ai |
| Ollama (local) | `http://localhost:11434/v1` | e.g. `qwen2.5:3b-instruct` (`LLM_API_KEY` can be any text) |

The run prints how many drafts came from the model, the offline drafter, or `offline-fallback` (the model failed, so the offline draft was used and flagged).

## Run the evaluation
```bash
python -m brasswork.evaluate --input data --output output          # offline + model (if configured), 3 runs each
python -m brasswork.evaluate --input data --output output --offline
```
Writes `output/eval.md`. Every number in it is computed by the script.

## Run the review app
```bash
python -m brasswork.app --input data --output output
```
Open http://127.0.0.1:8000. (If `output/drafts.jsonl` is missing it first runs the offline pipeline.) Filter the list, open an application, read the draft, and record a decision. Decisions are stored in `output/decisions.sqlite3` (git-ignored), separate from `drafts.jsonl`, with full history. Export from the list page, or: `http://127.0.0.1:8000/export/decisions.csv` (add `?all=1` for history).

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
| `eval.md` | written by the evaluation script |
| `decisions.sqlite3` | written by the review app (staff decisions) |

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

## Model used
- **Model:** `openai/gpt-oss-20b` (hosted), through Groq's OpenAI-compatible API (`https://api.groq.com/openai/v1`).
- **Settings:** temperature 0, `LLM_MAX_TOKENS=1000`, `LLM_REASONING_EFFORT=low`.
- **Committed outputs:** `output/` was produced by a run with this model (every draft has `drafted_by: llm`).
- **Results:** `output/eval.md` is written by `python -m brasswork.evaluate`; every number in it is computed by the script. It compares the model with the offline keyword drafter on `labelled_sample.jsonl`. Note the offline rules were tuned on that same sample, and the model prompt's tag guide was written after looking at it, so both scores are optimistic.
- **Free-tier note:** Groq's free tier rate-limits requests, so a full run takes a while. The code waits as the provider asks and prints progress.

### Local model bonus
Not done. Drafting used a hosted model only.

## Screen recording
`demo/review-app-demo.mp4` (about 3 minutes): the review app being used.

## Layout
`brasswork/` loader, dedupe, rules, offline, llm, writers, pipeline, evaluate, store, app. `tests/` unit tests (`python -m unittest discover -s tests`). See `DESIGN.md`.
