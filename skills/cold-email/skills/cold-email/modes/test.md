# Test: one change, a floor from the baseline, a call the counts support

Writes an experiment card before anything is sent, then checks the readout once the counts are in. One test changes one thing. Test structural offers, angles or lists; copy tweaks require pooling. The score is positive replies per sent, or meetings per sent. Opens are not a decision metric.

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

Route an unpooled subject-line, P.S. or length request to a structural offer or angle test, or hold it for the approved pooled workflow. A structural angle changes the proposition or buyer problem, not just an opener's wording. Pooling stays off until its simulation is reviewed and posted on #942. Do not sum cells into this scorer. A future pooled contract must predeclare the same contrast, eligible audiences, weights, stratified model and conflict rule, show each cell beside the pooled read, and hold the whole decision on a conflict; never drop cells after seeing outcomes. Operational D3 keeps offer, then copy, then list ordering; this mode does not authorize changing that order.

## Step 1: write the card

Ask, one question at a time:

1. What one change should move positive replies or meetings, and why? (the hypothesis.) Test structural offers, angles, lists, segments or channels first. Subject lines, a P.S. and length are copy tweaks. Copy tweaks run only as pooled tests.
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

The numerical read supports at most 10,000,000 sends per arm; larger reads are refused rather than approximated without validation. Unrepresentable target gaps or sample requirements above the supported card count range (10¹²) are bad input (exit 2).

Exit 1 lists each problem as `- what → change`. Fix the card before the first send.

## Step 3: read out

When both arms reach the floor, add `baseline` and `variant` with `sent` and `positive_replies` (or `meetings`). Count positives with the `reply` mode. Then set `conclusion` to `variant wins`, `drop variant / retain control` or `no call yet`, and `about` naming what a winner is about. Run the scorer again.

The read is a beta-binomial with a Beta(1,1) prior. Each arm is Beta(1+successes, 1+sent−successes). The number on the readout is P(variant at least (1+lift) times the baseline). Variant wins at 0.95 or more. At 0.05 or less, drop variant / retain control: the variant lacks evidence of useful lift. This does not prove that control is better; no observed-rate condition is added. Anything else is no call yet, and that is a pass.

10 positive replies from 500 sends against 18 from 500 is no call yet. Do not ship "the variant lifts replies 80%".

Report:

```markdown
# Test: <hypothesis>
- Baseline: <rate> (<successes>/<sent>)  Variant: <rate> (<successes>/<sent>)  P(lift) = <P>
- Call: <variant wins | drop variant / retain control | no call yet>  About: <list | copy | offer>
- Next week's one change: <from the call>
```

## What a test can and cannot say

- Before the floor, report no call yet or inconclusive; winner claims are refused. Watching a test and stopping when it looks good finds winners that are not there.
- A winner needs 10 or more successes in all, both arms at the floor, and the probability above.
- No call yet means the counts cannot support a winner. It does not prove the arms are equal.
- The floor is fixed before the test starts. Never extend a test or raise its floor after looking: each extra look raises the chance of a false winner. For a firmer answer, plan a new test.
- Positive replies are for screening and smaller calls only. Audit 50 classified positive replies a month by hand. This scorer uses per-sent counts and a flat prior; even a meetings-per-sent winner does not authorize consequential adoption.
- For consequential adoption, route to approved D1: meetings or matched bookings per assigned eligible person (intention to treat), counted once; Beta(1,1) prior with a sensitivity check; +50% useful lift, adopt at 0.95, drop at 0.05, otherwise no call yet. Require 100 reached and 3 converted per arm, maturity of 28 days per person, one final read, and a cap of 170 assigned per arm or day 56, then inconclusive. Stay within one cell; pooling remains off pending reviewed simulation. This scorer does not implement those gates.
- D2: freeze variant, control, outcome, sample, horizon and pass threshold before one confirmation on fresh, disjoint recipients. Only a passed confirmation permits a D1 winner to become default; failed or inconclusive confirmation keeps control, and a limit breach discards the test. Discovery and confirmation estimates are reported separately. Size confirmation by simulation under the frozen D1 model, cell mix, plausible effects and event/conflict gates; the table above is only a feasibility illustration.
- A rollout is usually smaller than the test gap. If past campaigns for this buyer sat near 2% positive replies, a stronger prior pulls a 500-send gap toward that average. This check uses the flat prior only and does not apply that stronger prior.
- A list test says nothing about copy, and the reverse. A combined test cannot say which change won.

## References

- [Approved D1/D2 contract](https://github.com/JMC-Go-to-market/jmc-architecture/blob/main/docs/programs/2026-12-10-outbound-experiment-loop.md) and [approved read settings](https://github.com/JMC-Go-to-market/jmc-architecture/issues/942#issuecomment-7629555268)
- [reply.md](reply.md): counting positive replies
- [rhythm.md](rhythm.md): where the call goes on Friday
- [fleet.md](fleet.md): sending setup that must stay fixed during a test
