# Tune: check the fit question on 10 rows before it runs on 1,000

Many fit calls cannot be made from ICP fields alone: "is this a deposit-taking bank, not a lender or a vendor?" So the operator writes a yes/no fit question and a cheap classifier answers it for every row. If a question kept missing 2 rows in 10 at that rate, a 1,000-row list would carry about 200 wrong calls; a small labelled batch shows the problem, not the exact rate. This mode checks the question on small labelled batches first and scales it only after two clean rounds in a row.

Any cheap yes/no classifier works. The scorer does not call one and does not care which one answered. It only checks that the answers agree with the operator's labels.

## Contents

- Activation
- Step 1: write the question
- Step 2: pick 10 rows
- Step 3: run it and get labels
- Step 4: score
- Step 5: fix the question from the disagreements
- When it is ready
- References

## Activation

- "Tune the fit question", "check my yes/no question before I run it on the list"
- "The classifier keeps getting it wrong", "is this question good enough to scale"
- A list needs a fit call the ICP fields cannot make

## Step 1: write the question

Ask one thing at a time:

1. Ask one yes/no question about one company. Set `question.one_condition: true` once you have checked it asks one thing. Treat any `Check:` lines as prompts to re-read, not refusals. Label agreement across rounds is the real test. The scorer refuses only a question it can see is open-ended: after any leading context ("Based on its website,"), one that opens with what, which, how or an instruction such as describe or list (an instruction that asks for a yes or no, such as "Tell me whether ..." or "Give a yes/no answer: is ...?", is fine), or one that asks someone to describe the company. Wording it cannot place passes with a `Check:` line.
2. What makes the answer yes? Write it as a description a stranger could apply.
3. What makes the answer no? Name the lookalikes: the near misses the classifier will confuse with yes.

Write `gtm/fit-tune.json` with `question.text`, `question.yes`, `question.no`, `question.one_condition` and `question.version` (`v1`). Bump the version every time the text or either description changes, then read the question again before setting `one_condition` to true. Rounds that use `question_version` require a matching current `question.version`. Alternatively, each round can record the tested text in `question`; it must match the current `question.text`. The final two rounds may mix these reference forms in either order when both identify the current question. Stale versions or text still refuse. If both fields are supplied, the scorer also checks the explicit text in each of the final two rounds, even when the version matches. Earlier rounds may retain older wording. See [examples/fit-tune-ready.json](../examples/fit-tune-ready.json).

## Step 2: pick 10 rows

Take 10 companies from the list that no earlier round used. Mix them:

- about 4 likely yes
- about 4 likely no, including at least one lookalike
- about 2 borderline

A batch of only likely yeses cannot show false positives. By default, the scorer needs at least 2 `no` and 2 `yes` labels across the last two rounds together; set `min_per_label` to change this minimum. Supply bare ASCII hostnames (use punycode for internationalized names), with no URL scheme, path, port or user information. Invalid hostnames exit 2 without echoing input. Domain comparisons ignore letter case and a trailing root dot. Never reuse a company from the round before: a question tuned to the same 10 rows proves nothing.

## Step 3: run it and get labels

1. Run the question on the 10 rows with whatever cheap classifier the operator already uses. Record each answer as `yes`, `no` or `unsure`, and the probability if the classifier gives one. Do not guess a missing answer; use `unsure`.
2. Ask the operator for labels one batch at a time. Use fresh companies each round: the scorer treats `www.acme.example` and `acme.example` as the same domain, and any other subdomain as its own. Show the 10 domains only, not the classifier's answers, so the labels stay independent. Ask for `yes` or `no` per company. If the operator cannot tell, leave the label empty and swap in another company.
3. Add the round to `gtm/fit-tune.json`: `question_version`, then each row with `domain`, `answer`, `label` and the optional `probability`.

Do not label rows yourself. The operator's label is the ground truth.

## Step 4: score

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/score_tune.py --file gtm/fit-tune.json
```

It prints each round's labelled count and agreement, and each disagreement as `- <domain>: answered X, labelled Y → tighten the yes/no description for this case`. An `unsure` answer counts as a disagreement. Exit 1 lists what is missing before the question may scale. Bad input exits 2 with a sanitized error and a final `Next:` line on stderr, including with `--json`; stdout stays empty on bad input. Valid input with `--json` produces one JSON result object, including a `warnings` list (empty when none). Wording checks warn on conjunctions, commas outside numbers and possible relative clauses; they never change the verdict or exit code. A trailing "or not" does not warn. Missing or false `question.one_condition` refuses; a value that is not a boolean is bad input.

Defaults you can set in the file: `min_rows` (10 labelled rows per round) `agreement_floor` (1.0, that is 100%), and `min_per_label` (2 of each label across the last two rounds, a positive whole number). They are defaults, not industry facts. Lower them only on purpose and say why in the report.

## Step 5: fix the question from the disagreements

Read the disagreements together, not one by one.

- Several rows missed for the same reason: add that case to the `no` (or `yes`) description by name.
- One odd row: check the label with the operator before changing the question.
- A lookalike answered yes: write the lookalike into the `no` description.
- A real yes answered no or `unsure`: widen the `yes` description with the missing case.
- If fixing one case would break another, the question is probably two questions. Split it.

Bump `question.version`, then go back to Step 2 with 10 fresh rows. Do not edit labels to make a round pass.

## When it is ready

The scorer passes when the last two rounds each have enough labelled rows and reach the floor, used the same question version (the one now written), cover different companies, and together meet `min_per_label` for both `no` and `yes` (default 2 each). Earlier rounds with disagreements do not block.

On pass, report the tuned question and each round's agreement, then:

```markdown
# Fit question: tuned
- Question: <text>  Version: <v>
- Round agreement: <r1>, <r2>, <r3>
- Next: run it over the full list, then the ICP field check (score) before any paid lookup.
```

Run the question over the full list, then run `score` on `gtm/qualify.json`. No paid lookup happens before both. A passing tune does not promise the question is right on every row, only that it agreed with the operator on two fresh batches. Spot-check a few of the full run's answers with the operator.

## References

- [../SKILL.md](../SKILL.md): the ICP field check this feeds
- [../examples/fit-tune-ready.json](../examples/fit-tune-ready.json): a draft that passes
- [../examples/fit-tune-not-ready.json](../examples/fit-tune-not-ready.json): a draft that refuses
