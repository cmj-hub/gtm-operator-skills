# Changelog

## Unreleased: tune mode

### Fixed
- Preserve numeric commas such as `1,000` as part of one condition.
- Refuse explicit coordinators and category-relative clauses that add a condition.
- Accept bounded shared service and product categories without a compound-name whitelist; document the syntax gate's limits.
- End every sanitized bad-input diagnostic with `Next:`, including argument, file, decoding and validation failures.
- Refuse question clauses after periods or colons and symbolic coordination with `&`, while preserving punctuation inside names.
- Require articles on each noun-exclusion alternative so predicate adjectives remain visible; accept terminal "or not" for a single binary condition.
- Refuse indirect description requests addressed to arbitrary people.
- Validate bare hostnames before duplicate and freshness checks, rejecting URL-shaped input as sanitized exit 2.
- Resolve current text and version references to the same question identity in either round order while retaining stale-reference refusals.
- Restrict location masking to recognized compound names so capitalized compliance predicates remain visible.
- Refuse comma-separated fit clauses and text after a question mark while preserving bounded exclusions and supported noun phrases.
- Refuse auxiliary-led requests addressed to the reader; keep direct company capability questions supported.
- Keep later fit conditions visible after comma-led exclusions and refuse semicolon-separated clauses.
- Accept capitalized location names and supported conventional noun compounds under a shared service or product category; keep other coordinated predicates refused.
- Check explicit tested question text in each of the final two rounds even when a matching version is supplied.
- Refuse shared-auxiliary compound predicates and category alternatives while accepting names containing "Both", single paired customer groups and contracted auxiliaries.
- Require a current question version for versioned rounds; normalize a trailing domain root dot before duplicate and freshness checks.
- Sanitize JSON integer-limit failures and CLI parse errors as exit 2 without input echo or traceback.
- Expose the label-balance cutoff as `min_per_label`, a validated positive whole number defaulting to 2.

### Added
- `tune` mode and `skills/qualify-before-enrich/scripts/score_tune.py`: check a yes/no fit question on labelled batches before it runs over a whole list. Refuses a question that is not answerable yes or no or asks about two things; per round it reports labelled rows, agreement and each disagreement; ready to scale only when the last two rounds each reach the labelled-rows minimum (default 10) and the agreement floor (default 100%), used the same question version, cover different companies and together meet the label-balance minimum (default 2 of each label). `unsure` counts as a disagreement. All three cut-offs are settable defaults.
- Draft `gtm/fit-tune.json`; examples `fit-tune-ready.json` and `fit-tune-not-ready.json`; tests `tests/test_tune.py`; evals `tune-two-clean-rounds` and `near-miss-icp-field-check`.
- `SKILL.md` routes `tune`, with the `argument-hint` word and the scorer in `allowed-tools`.

## 0.1.0 — 2026-10-08

- Initial free MIT pack: ICP field check before any paid finder.
- Banned pattern shipped in `SKILL.md`: **no paid lookup on a failing row**.
- Deterministic stdlib scorer `skills/qualify-before-enrich/scripts/score.py` with exit 0/1/2, `--json`, and next-step lines.
- Examples: good enrich, honest drop, fail-icp with paid flag, missing fields claimed as enrich.
- Kickoff checklist + 15-minute worked example on sample data.
- Plugin manifests, tests, SECURITY.md, CONTRIBUTING.md.
