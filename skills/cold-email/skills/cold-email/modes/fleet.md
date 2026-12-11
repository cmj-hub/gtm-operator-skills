# Fleet: this week's keep / fix / cancel / promote / buy plan

Gives every sending domain one verdict from measured numbers, then says how many reserves to promote and how many domains to buy. It plans; the operator cancels, buys and moves. Run it once a week, after the `deliverability` mode has baselined each new domain.

## Contents

- Activation
- Step 1: collect the numbers
- Step 2: run the scorer
- Step 3: report
- Rules the plan never breaks
- References

## Activation

- "Which domains should I cancel", "is this domain burned", "how many domains do I need to buy"
- "My inbox bill is too high", "we are under our send goal"
- Monday in the `rhythm` mode, when the operator sends from more than one domain

## Step 1: collect the numbers

Ask for one export from the sending tool covering the last 30 days, per sending domain: status (active, reserve, warmup), first send date, sends, replies, bounces, and, if the tool splits them, bounces where the recipient does not exist versus bounces where the receiver refused the sender. Add auth from the latest `deliverability` run (`pass`, `fail`, `unknown` or per record), blocklist status, and any seed placement test results for the domain and for a control domain sending the same copy.

Ask for the daily send target and how many sends a day one domain carries in their setup. Never fill in a number the operator did not give; leave it out and the scorer reports what it could not judge. A missing sends, replies or bounces count makes the domain NEEDS_DATA, never a zero. Without the daily target and per-domain number, a burned domain is not cancelled yet (unless it is on a blocklist): the plan cannot check the cancel leaves no shortfall.

Write `gtm/fleet.json` in the shape of [examples/fleet.json](../../../examples/fleet.json). Domains the operator wants to cancel go in `proposed_cancel`.

## Step 2: run the scorer

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/score_fleet.py --file gtm/fleet.json
```

Exit 0: nothing to do this week. Exit 1: act on each `- what → change` line. Exit 2: fix the JSON. The floors (30 days, 200 sends, 30 classified bounces, 1% replies, 3% bounces, 70% inbox placement) are starting defaults; if the operator has their own, put them under `thresholds`.

## Step 3: report

Show the scorer's table as is, then group the actions:

```markdown
# Fleet: <date>

## Cancel (BURNED)
- <domain>: <why>

## Fix, do not cancel
- <domain> AUTH_FIX / CHECK_AUTH / NEEDS_DATA / LIST_PROBLEM / MIXED / COPY_PROBLEM: <action>

## Test before deciding
- <domain> PLACEMENT_TEST / BOUNCE_SAMPLE: <action>

## Capacity
- Promote: <domains>  Buy: <N> (they need warm-up before they carry sends)
- Hold: <domain> HOLD_CANCEL until its replacement is warm

## Refused cancels
- <domain>: <verdict and why>
```

## Rules the plan never breaks

1. A domain under the age or send floor is not judged on replies. Early numbers are noise.
2. Fixable auth is fixed, never cancelled.
3. High bounces are classified before anyone blames the domain: missing recipients are a list problem (`found-vs-deliverable`, `list` mode), refusals are the sender.
4. Low replies with good inbox placement are an offer or targeting problem. More domains will not fix them.
5. Never cancel into a shortfall: buy first, cancel once the replacement is warm. A blocklisted domain stops anyway.
6. Nothing here cancels, buys or changes a sending tool. Hand the plan to the operator.

## References

- [deliverability.md](deliverability.md): auth and blocklist checks per domain
- [list.md](list.md): when the verdict is LIST_PROBLEM
- [lint.md](lint.md): when the verdict is COPY_PROBLEM
- [test.md](test.md): when a fix needs proving
