# Changelog

- Bad-input scorer errors, including CLI usage errors, end stderr with a `Next:` line.
- JSON nested too deeply, or holding a number too long to parse, is bad input (exit 2 and a `Next:` line), not a crash.

## Unreleased: tune mode

### Fixed
- The 2-in-10 example in `tune.md` and the README reads as an illustration of scale, not an estimate of a list's error rate.
- Replace the compound-question refusal and its grammar exceptions with required boolean `question.one_condition`, confirmed by the operator. Missing or false refuses; other types exit 2 without echo.
- Warn on conjunctions, commas outside numbers and possible relative clauses. Warnings appear as `Check:` lines before the final `Next:` or in the JSON `warnings` list, and never change the verdict or exit code. Ignore trailing "or not".
- Keep the simple refusal for text after a question mark.
- End every sanitized bad-input diagnostic with `Next:`, including argument, file, decoding and validation failures.
- Refuse indirect description requests addressed to arbitrary people.
- Validate bare hostnames before duplicate and freshness checks, rejecting URL-shaped input as sanitized exit 2.
- Resolve current text and version references to the same question identity in either round order while retaining stale-reference refusals.
- Refuse auxiliary-led requests addressed to the reader; keep direct company capability questions supported.
- Check explicit tested question text in each of the final two rounds even when a matching version is supplied.
- Require a current question version for versioned rounds; normalize a trailing domain root dot before duplicate and freshness checks.
- Sanitize JSON integer-limit failures and CLI parse errors as exit 2 without input echo or traceback.
- Expose the label-balance cutoff as `min_per_label`, a validated positive whole number defaulting to 2.

### Added
- `tune` mode and `skills/qualify-before-enrich/scripts/score_tune.py`: check a yes/no fit question on labelled batches before it runs over a whole list. Refuses a question it can see is open-ended (what, which, how, or an instruction such as describe or list that does not ask for a yes or no, or a request for someone to describe the company), after any leading context, or one that lacks the operator's one-condition confirmation; other wording passes with a `Check:` line; per round it reports labelled rows, agreement and each disagreement; ready to scale only when the last two rounds each reach the labelled-rows minimum (default 10) and the agreement floor (default 100%), used the same question version, cover different companies (`www.` is ignored when comparing domains) and together meet the label-balance minimum (default 2 of each label). `unsure` counts as a disagreement. All three cut-offs are settable defaults.
- Draft `gtm/fit-tune.json`; examples `fit-tune-ready.json` and `fit-tune-not-ready.json`; tests `tests/test_tune.py`; evals `tune-two-clean-rounds` and `near-miss-icp-field-check`.
- `SKILL.md` routes `tune`, with the `argument-hint` word and the scorer in `allowed-tools`.

## 0.1.0 — 2026-10-08

- Initial free MIT pack: ICP field check before any paid finder.
- Banned pattern shipped in `SKILL.md`: **no paid lookup on a failing row**.
- Deterministic stdlib scorer `skills/qualify-before-enrich/scripts/score.py` with exit 0/1/2, `--json`, and next-step lines.
- Examples: good enrich, honest drop, fail-icp with paid flag, missing fields claimed as enrich.
- Kickoff checklist + 15-minute worked example on sample data.
- Plugin manifests, tests, SECURITY.md, CONTRIBUTING.md.
