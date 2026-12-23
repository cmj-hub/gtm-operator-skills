# Changelog

- Bad-input scorer errors, including CLI usage errors, end stderr with a `Next:` line.
- A broken Unicode escape in the input prints as `?` instead of crashing the script.

## 0.2.0 — 2026-10-10

- Print one to three real gaps. A healthy page can print one. No filler third gap.
- Tools seen (GTM, HubSpot, and the rest) are listed as facts, not as a leak.
- Live runs also read `/pricing` and `/careers` (or `/jobs`). Offline flags: `--pricing-file`, `--careers-file`.
- New checks: thin or missing pricing; a careers page exists while the homepage never names who they sell to.

## 0.1.0 — 2026-10-10

- First public release. Domain or HTML fixture in, three GTM gaps out.
