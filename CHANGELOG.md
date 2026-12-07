# Changelog

## [1.0.0] - final version
### Added
- `llm`: model drafting through any OpenAI-compatible API (`LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`, read from the environment or a local `.env`). Only the free-text answers are sent; flagged sentences are withheld. Output is validated in code and falls back to the offline draft on any failure.
- `evaluate`: `python -m brasswork.evaluate` writes `output/eval.md` (tag and review agreement, wrong cases, change between runs, time per draft). All numbers are computed.
- `app`: local review web app with filters, a clearly labelled draft, rule results, and a decision form.
- `store`: append-only decision history in SQLite, separate from drafts; `decisions.csv` export (current, or full history with `?all=1`).
- `DESIGN.md`, completed `AI_LOG.md`, fuller README.
### Fixed / improved after first real model runs
- Certificates: use `certifi` so https works on macOS Python installs.
- A provider-friendly `User-Agent` (some providers block the default Python one).
- Rate limits: honour `Retry-After`, show progress, stop early on daily quota, bad key or wrong model name.
- Settings `LLM_MAX_TOKENS`, `LLM_REASONING_EFFORT`, `LLM_MIN_INTERVAL` for thinking models and strict free tiers.
- A tag guide in the prompt after the first evaluation showed the model missing the staff tagging conventions.
- The evaluation reports model time separately from time spent waiting on rate limits.
- Offline drafter no longer crashes when `experience` or `project_idea` is not text (found by a fuzz test).
### Changed
- The pipeline without `--offline` now needs the three `LLM_*` settings and exits with a clear message if they are missing.
- The run prints how many drafts came from the model, the offline drafter, or the fallback.

## [0.1.0] - offline pipeline works end to end
### Added
- Loader with validation, re-application handling, rule checks, offline drafter, CLI, unit tests.
