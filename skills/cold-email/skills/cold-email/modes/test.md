# Test: one change, a fixed baseline, a call the counts support

Writes an experiment card before anything is sent, then checks the readout once the counts are in. One test changes one thing: the list, the copy or the offer. The score is positive replies per sent.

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

1. What one change should move positive replies, and why? (the hypothesis)
2. What changes between the two arms: list, copy or offer? If more than one, ask which to test first. A whole new campaign for a new buyer is `combined`, and its result is a lead, not a conclusion.
3. What stays fixed? Both arms send from the same domains on the same schedule. A test that moves sending setup between arms measures the setup, not the change.
4. How many sends per arm before anyone looks? Default 300, never under 200.

Write `gtm/experiment.json` in the shape of [examples/experiment.json](../../../examples/experiment.json), with `metric` set to `positive_reply_rate`. Opens are not counted; raw replies include "remove me".

## Step 2: score the card

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/score_experiment.py --file gtm/experiment.json
```

Exit 1 lists each problem as `- what → change`. Fix the card before the first send.

## Step 3: read out

When both arms reach the floor, add `baseline` and `variant` with `sent` and `positive_replies` (count positives with the `reply` mode), then the call: `variant wins`, `baseline wins`, `no difference` or `inconclusive`, and `about` naming what the call is about. Run the scorer again. With no call it prints the call the counts support.

Report:

```markdown
# Test: <hypothesis>
- Baseline: <rate> (<positives>/<sent>)  Variant: <rate> (<positives>/<sent>)  p = <p>
- Call: <call>  About: <list | copy | offer>
- Next week's one change: <from the call>
```

## What a test can and cannot say

- Before the floor, there is no call. Watching a test and stopping when it looks good finds winners that are not there.
- A winner needs 10 or more positive replies in all, a smaller arm that expects 5 or more positives and 5 or more non-replies at the pooled rate, and p under 0.05.
- With enough data (the first two hold) and p of 0.05 or more, the call is "no difference": no gap was detected at this sample. That does not prove the arms are equal. Keeping the cheaper arm is a cost choice, not a finding.
- Without enough data the call is "inconclusive". Log it as inconclusive, never as "no difference".
- The floor is fixed before the test starts. Never extend a test or raise its floor after looking at the counts: each extra look raises the chance of a false winner. For a firmer answer, plan a new test with a larger floor.
- A list test says nothing about copy, and the reverse. A combined test cannot say which change won; turn its lead into a single-variable test.

## References

- [reply.md](reply.md): counting positive replies
- [rhythm.md](rhythm.md): where the call goes on Friday
- [fleet.md](fleet.md): sending setup that must stay fixed during a test
