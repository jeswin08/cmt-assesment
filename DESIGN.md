# Design

## How it works
`python -m brasswork --input data --output output` runs five steps.
1. **Read** (`loader.py`): every line of `applications.jsonl` is parsed and validated. A line that cannot be used (broken JSON, no name, no contact, no area, repeated id) goes to `rejected.csv` with its line number and reason. One bad line never stops the run.
2. **Deduplicate** (`dedupe.py`): the same person is matched on normalised name plus date of birth (Unicode-normalised, invisible characters removed, case ignored). The latest `submitted_at` wins; earlier ones go to `superseded.csv`. Email alone is never used, because siblings share one.
3. **Check rules** (`rules.py`): plain code reads `areas.json` and writes `rule_checks.csv`: area open, age and guardian, induction validity (12 months), and availability (windows converted to the slot time zone, at least 60 minutes of overlap). No model is involved. Missing or odd data gives `unclear`, never a guess.
4. **Draft** (`llm.py` or `offline.py`): a model, or keyword rules with `--offline`, writes the note in `drafts.jsonl`.
5. **Review** (`app.py`): a local web app shows the form, the rule results and the draft. Staff record their own decision in a separate append-only SQLite table, and can export `decisions.csv`.

## What goes to the model, and why
Only the `experience` and `project_idea` text, with repeated sentences removed and capped at 1,500 characters. Names, email, phone, date of birth, guardian, ids and rule results are **not** sent: the model does not need them to pick tags, and sending less means less personal data leaves the machine. Sentences that code flags as instructions to the reviewer or model, or as health or personal circumstances, are replaced by a placeholder, so the model never sees them. The applicant text is wrapped in tags and the system prompt says it is data, not instructions, but the real defence is the next point. The prompt also contains a short **tag guide** (what each allowed tag means). I added it after the first evaluation showed the model disagreeing with the staff member's tagging habits, so the scores after that change are somewhat optimistic: I looked at the same 30 samples while writing it.

**The model's answer is untrusted and checked in code.** Tags outside the allowed list are dropped. Each evidence quote must be an exact substring of the form field, or it is dropped. Suggested areas must exist and be open. A summary containing an email or phone number is replaced. `needs_review` can only be raised by code (injection phrases, health text, other languages, empty text, rule problems), never lowered by the model. If the call fails or the JSON is unusable, the offline draft is used, marked `offline-fallback` and flagged for a person. Rate limits (HTTP 429) are waited out using the provider's `Retry-After`; a wrong key, wrong model, bad certificates or a used-up daily quota turn the model off for the rest of the run with one clear warning, so the run still finishes.

## What the tool leaves to a person
Every decision: book an induction, ask for more information, or decline. The draft is labelled DRAFT in the app and is stored apart from decisions. The tool does not rank applicants, approve anyone or send anything. Anything touching health, money, criminal records, age doubts, other languages or odd instructions is flagged for a closer read and is not tagged or summarised.

## What it does not handle
- Offline mode cannot read other languages reliably; it flags them. Its keywords were tuned on the 30 labelled examples, so its scores there are optimistic.
- Two people with the same name and date of birth would be merged; a person who changes their name or birth date between submissions would not be.
- Windows are compared on one reference week (the week of the export date), so time-zone offsets that change on other dates are not modelled.
- The app has no logins. It listens only on `127.0.0.1`, and staff type their own name. It is meant for one computer, not for shared hosting.
- Free-text availability notes ("weekday evenings") are shown to staff but not interpreted.
- The model can still tag wrongly. The checks catch malformed or invented output, not every wrong judgement.
