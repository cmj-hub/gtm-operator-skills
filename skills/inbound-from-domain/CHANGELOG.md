# Changelog

- Bad-input scorer errors, including CLI usage errors, end stderr with a `Next:` line.
- JSON nested too deeply, or holding a number too long to parse, is bad input (exit 2 and a `Next:` line), not a crash.

## Unreleased

### Changed
- Routes renamed so a free skill names no paid offer: `build-review` is now `high-touch`, `operator-pass` is now `self-serve`. Old names are no longer accepted.

## 0.1.0 — 2026-10-08

- First public MIT release.
- Skill `inbound-from-domain`: enrich inbound from email domain, route in seconds.
- Kickoff skill with sample loop (good vs CRM-write).
- Deterministic scorer: kinds (`corporate`, `free-mail`, `disposable`, `personal-looking`), routes (`high-touch`, `self-serve`, `need-more`, `personal`, `disqualify`).
- Banned: CRM write-back (`crm_write` must be false); free-mail to Build; disposable kept alive.
- Worked example: `alex@northwind.io` → `high-touch`.
- Stdlib Python only. Zero paid APIs. No network.
