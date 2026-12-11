# Tune: check the fit question on 10 rows before it runs on 1,000

Many fit calls cannot be made from ICP fields alone: "is this a deposit-taking bank, not a lender or a vendor?" So the operator writes a yes/no fit question and a cheap classifier answers it for every row. A question that is wrong on 2 of 10 rows is wrong on 200 of 1,000. This mode checks the question on small labelled batches first and scales it only after two clean rounds in a row.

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

1. What single yes/no question about one company decides fit? It must open with an auxiliary such as is, does, has or can; negative contractions such as isn't also work. Ask directly about the company. Requests addressed to the reader or another person, such as "Can you describe what this company sells?" or "Can someone describe what this company sells?", are refused. Direct questions about a company's capabilities still work. Split coordinated fit predicates (including those joined with `&`, "but also", "while", "whereas" or "yet"), category alternatives and comma- or semicolon-separated clauses into separate questions. A period or colon followed by another question clause also refuses; punctuation inside a name can still pass. A terminal "or not" describes one binary condition and is accepted; it does not hide earlier conjunctions or later predicates. Text after a question mark also refuses, even without a second question mark. Commas between digits, such as `1,000`, belong to the number. Except for numeric commas and the simple exclusion below, rewrite comma wording without a comma so the gate does not have to guess whether it joins predicates. A name such as Both Ltd, a recognized compound location such as "in Trinidad and Tobago", a single customer group such as "a vendor to both banks and lenders", or a simple comma-led exclusion such as ", not a lender or a vendor" can still describe one fit condition. Each alternative in a noun exclusion must repeat its article, as in "not a lender or a vendor". Rewrite ambiguous wording such as "not a lender or ISO-certified". An exclusion does not hide any later fit condition. Capitalization alone never establishes a location name. The location exception recognizes Trinidad and Tobago, Bosnia and Herzegovina, Antigua and Barbuda, Saint Kitts and Nevis, Saint Vincent and the Grenadines, Sao Tome and Principe (also São Tomé and Príncipe), Turks and Caicos Islands, and Wallis and Futuna after "in" or "within". Rephrase other compound locations without a conjunction. The gate accepts two words joined by "and" under a shared services, software or products category, directly after provide, sell or offer (including their forms ending in s), with optional "advisory" before the category word. Examples include "provide health and safety services" and "sell food and beverage software". A second supply verb is not a category noun: "provide research and sell software" still refuses. Later coordinators remain visible. A category noun with an article followed by "that", "which" or "who", such as "a bank that employs more than 100 people", refuses because it adds a condition. The syntax gate checks clear markers, not meaning or full grammar. It cannot distinguish every noun from a verb in a shared category, or catch every implicit or differently worded second condition. The operator must check that the question asks one thing. Rephrase unsupported category wording without a conjunction.
2. What makes the answer yes? Write it as a description a stranger could apply.
3. What makes the answer no? Name the lookalikes: the near misses the classifier will confuse with yes.

Write `gtm/fit-tune.json` with `question.text`, `question.yes`, `question.no` and `question.version` (`v1`). Bump the version every time the text or either description changes. Rounds that use `question_version` require a matching current `question.version`. Alternatively, each round can record the tested text in `question`; it must match the current `question.text`. The final two rounds may mix these reference forms in either order when both identify the current question. Stale versions or text still refuse. If both fields are supplied, the scorer also checks the explicit text in each of the final two rounds, even when the version matches. Earlier rounds may retain older wording. See [examples/fit-tune-ready.json](../examples/fit-tune-ready.json).

## Step 2: pick 10 rows

Take 10 companies from the list that no earlier round used. Mix them:

- about 4 likely yes
- about 4 likely no, including at least one lookalike
- about 2 borderline

A batch of only likely yeses cannot show false positives. By default, the scorer needs at least 2 `no` and 2 `yes` labels across the last two rounds together; set `min_per_label` to change this minimum. Supply bare ASCII hostnames (use punycode for internationalized names), with no URL scheme, path, port or user information. Invalid hostnames exit 2 without echoing input. Domain comparisons ignore letter case and a trailing root dot. Never reuse a company from the round before: a question tuned to the same 10 rows proves nothing.

## Step 3: run it and get labels

1. Run the question on the 10 rows with whatever cheap classifier the operator already uses. Record each answer as `yes`, `no` or `unsure`, and the probability if the classifier gives one. Do not guess a missing answer; use `unsure`.
2. Ask the operator for labels one batch at a time. Show the 10 domains only, not the classifier's answers, so the labels stay independent. Ask for `yes` or `no` per company. If the operator cannot tell, leave the label empty and swap in another company.
3. Add the round to `gtm/fit-tune.json`: `question_version`, then each row with `domain`, `answer`, `label` and the optional `probability`.

Do not label rows yourself. The operator's label is the ground truth.

## Step 4: score

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/score_tune.py --file gtm/fit-tune.json
```

It prints each round's labelled count and agreement, and each disagreement as `- <domain>: answered X, labelled Y → tighten the yes/no description for this case`. An `unsure` answer counts as a disagreement. Exit 1 lists what is missing before the question may scale. Bad input exits 2 with a sanitized error and a final `Next:` line on stderr, including with `--json`; stdout stays empty on bad input. Valid input with `--json` produces one JSON result object.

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
