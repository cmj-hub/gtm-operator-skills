# Test: one change, a floor from the baseline, a call the counts support

Writes an experiment card before anything is sent, then checks the readout once the counts are in. One test changes one thing. Test the offer or the list before a copy tweak. The score is positive replies per sent, or meetings per sent. Opens are not a decision metric.

## Contents

- Activation
- Step 1: write the card
- Step 2: score the card
- Step 3: read out
- What a test can and cannot say
- References

## Activation

- "Set up an A/B test", "test a new list against the old one", "which subject line won"
- "Did my test win", "is this result real"
- Friday in the `rhythm` mode: the single lever for next week becomes a card

## Step 1: write the card

Ask, one question at a time:

1. What one change should move positive replies or meetings, and why? (the hypothesis.) Prefer an offer or a list over a copy tweak. Subject lines, a P.S. and length are copy tweaks.
2. What changes between the two arms: list, copy or offer? If more than one, ask which to test first. A whole new campaign for a new buyer is `combined`, and its result is a lead, not a conclusion.
3. What stays fixed? Run both arms at the same time. Randomize within each sending inbox, so one arm does not get the new domains and the other the warm ones. A test that moves sending setup between arms measures the setup, not the change.
4. What baseline rate are you planning, and what relative lift is worth detecting? The default lift is +50% (2% to 3%). The floor is the send count that can detect that gap, and it is never under 200. At 2% to 3% the floor is 3,823 sends per arm. Do not start a test whose floor is below that count.

The floor comes from 80% power at a two-sided 0.05, equal arms, rounded up:

n ≈ 7.85 · (p1·(1−p1) + p2·(1−p2)) / (p2−p1)²

| Baseline | Detect | Per arm |
|---|---|---|
| 2% reply | 3% (+50%) | about 3,800 |
| 2% reply | 2.4% (+20%) | about 21,000 |
| 0.5% positive reply | 1.0% | about 4,700 |
| 0.3% meetings | 0.6% | about 7,800 |

500 per arm at a 2% base detects only about a 2.6x gap. At 200 per arm a batch can only catch a disaster. It cannot pick a winner.

Name the maturity window before the first send. Count a lead as a non-responder only after that window closes. Turn auto-optimize off in the sending tool while the test is learning. It is not evidence.

Write `gtm/experiment.json` in the shape of [examples/experiment.json](../../../examples/experiment.json). Set `metric` to `positive_reply_rate` or `meetings_per_sent`, `baseline_rate` to a proportion such as `0.02`, and `lift` to the relative lift (`0.5` means +50%). Opens are not counted. Raw replies include "remove me".

## Step 2: score the card

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/score_experiment.py --file gtm/experiment.json
```

Exit 1 lists each problem as `- what → change`. Fix the card before the first send.

## Step 3: read out

When both arms reach the floor, add `baseline` and `variant` with `sent` and `positive_replies` (or `meetings`). Count positives with the `reply` mode. Then set `conclusion` to `variant wins`, `baseline wins` or `no call yet`, and `about` naming what a winner is about. Run the scorer again.

The read is a beta-binomial with a Beta(1,1) prior. Each arm is Beta(1+successes, 1+sent−successes). The number on the readout is P(variant at least (1+lift) times the baseline). Variant wins at 0.95 or more. Baseline wins at 0.05 or less, and only when the baseline rate is ahead. Anything else is no call yet, and that is a pass.

10 positive replies from 500 sends against 18 from 500 is no call yet. Do not ship "the variant lifts replies 80%".

Report:

```markdown
# Test: <hypothesis>
- Baseline: <rate> (<successes>/<sent>)  Variant: <rate> (<successes>/<sent>)  P(lift) = <P>
- Call: <variant wins | baseline wins | no call yet>  About: <list | copy | offer>
- Next week's one change: <from the call>
```

## What a test can and cannot say

- Before the floor, there is no call. Watching a test and stopping when it looks good finds winners that are not there.
- A winner needs 10 or more successes in all, both arms at the floor, and the probability above.
- No call yet means the counts cannot support a winner. It does not prove the arms are equal.
- The floor is fixed before the test starts. Never extend a test or raise its floor after looking: each extra look raises the chance of a false winner. For a firmer answer, plan a new test.
- A winner is not the default until a second run on fresh recipients agrees. This check scores one read.
- A rollout is usually smaller than the test gap. If past campaigns for this buyer sat near 2% positive replies, a stronger prior pulls a 500-send gap toward that average. This check uses the flat prior only and does not apply that stronger prior.
- A list test says nothing about copy, and the reverse. A combined test cannot say which change won.

## References

- [reply.md](reply.md): counting positive replies
- [rhythm.md](rhythm.md): where the call goes on Friday
- [fleet.md](fleet.md): sending setup that must stay fixed during a test
