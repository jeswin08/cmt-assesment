# Changelog

## [0.1.0] - offline pipeline works end to end
### Added
- `loader`: reads `applications.jsonl` line by line; bad lines go to `rejected.csv` with a reason and never stop the run.
- `dedupe`: repeat applicants are matched on normalised name + date of birth; the latest submission wins, earlier ones go to `superseded.csv`. A repeated `application_id` is rejected.
- `rules`: code-only checks per requested area (`area_open`, `age`, `induction`, `availability`) written to `rule_checks.csv`, including time-zone conversion and the 60-minute overlap rule.
- `offline` drafter: keyword tags, exact-quote evidence, review flags (instructions in text, health/personal circumstances, non-English, empty, very long text, rule problems). Writes `drafts.jsonl`.
- CLI: `python -m brasswork --input <folder> --output <folder> [--offline]`.
- Unit tests (`python -m unittest discover -s tests`).

### Not yet
- Language-model drafting, the review web app, the evaluation script (planned for v1.0).
