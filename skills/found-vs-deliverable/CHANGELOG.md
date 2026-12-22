# Changelog

- Bad-input scorer errors, including CLI usage errors, end stderr with a `Next:` line.
- JSON nested too deeply, or holding a number too long to parse, is bad input (exit 2 and a `Next:` line), not a crash.

## 0.1.0 — 2026-10-08

- Free MIT pack: find then verify; buckets deliverable / catch-all / unknown / invalid.
- Scorer refuses catch-all, unknown, or invalid marked sendable, and found marked sendable.
- Held catch-all (sendable false) and held found rows exit 0 with a hold next-step.
- Kickoff skill routes sample → draft → score.
- Worked examples under `skills/found-vs-deliverable/examples/`.
- Claude Code plugin manifests, SECURITY.md, unittest suite.
