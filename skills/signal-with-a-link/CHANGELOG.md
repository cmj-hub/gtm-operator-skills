# Changelog

- Bad-input scorer errors, including CLI usage errors, end stderr with a `Next:` line.

## Unreleased: signal recipes

### Fixed
- SKILL.md says the 90-day date limit applies to untyped signals; typed signals use their type default or `max_age_days`.
- Hiring-surge postings require a valid hostname before counting; untyped base URL checks retain their prior behavior.
- Bracketed hosts are validated explicitly on older supported interpreters.
- Excessively nested JSON produces a sanitized bad-input error instead of a traceback.
- Huge-integer regression coverage follows the interpreter's JSON limit, preserving older-runtime behavior without adding a new cutoff.
- Equivalent posting URLs with default ports or path dot segments count once; conflicting dates across these aliases are refused.
- Quote minimums for job postings and posts default to 4 words and can be set with `min_quote_words`.
- New-role copy uses the announcement date without implying that a future appointment has already started.
- Hiring surge URL deduplication ignores hostname case while preserving path and query case. Conflicting dates for the same posting URL are refused regardless of list order, including fragment and hostname variants.
- Hiring surges require `date` to match the newest counted posting inside `window_days`. URL fragments no longer inflate the count; duplicates across different sources require a manual check.
- Malformed base and posting URLs produce sanitized refusals. JSON integers beyond the runtime parser limit produce sanitized bad-input errors.
- Untyped JSON keeps its original response keys.
- Customer sources stay on the prospect's own site. The shared date rule explicitly permits technology observation dates.

### Added
- `references/recipes.md`: one recipe per signal type (`job_posting`, `funding`, `new_in_role`, `hiring_surge`, `pricing_change`, `technology`, `customer_mention`, `post`). Each gives what counts, the near-miss, the kinds of public source, what to capture, the fields, a settable staleness default, the copy shape and the trap. No vendor named.
- Scorer: optional `type`. With a type it requires that type's fields, applies the type's staleness default (settable with `max_age_days`) and refuses a missing, malformed or stale field as `- what is wrong → what to change`. A `hiring_surge` count must come from listed, dated postings inside `window_days`. Without `type` nothing changes.
- `recipe` argument in `SKILL.md`, and two trigger phrases ("where do I find a signal", "how old is too old").
- Examples `signal-typed-new-in-role.json`, `signal-typed-hiring-surge.json`, `signal-typed-missing-field.json`; eval `hiring-surge-count`; tests for each typed refusal and pass path.

## 0.1.0 — 2026-10-08

- First public MIT release.
- Instrument: a buying signal is a dated, linkable event.
- Banned: no intent score without a URL and a date.
- Scorer `skills/signal-with-a-link/scripts/score.py` (stdlib only): requires `event`, `url`, `date`; refuses firmographic state, stale (>90 days) and future dates, and intent-without-link.
- Kickoff + validate modes in `SKILL.md`.
- Worked examples: good, with-intent, no-url, no-date, intent-only, firmographic.
- Claude Code plugin manifests under `.claude-plugin/`.
