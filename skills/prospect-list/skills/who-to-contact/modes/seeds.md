# Seeds: from known-good customers to a qualified company list

Builds the company list that signals attach to. You start from companies you already know are a good fit, sweep several different searches for lookalikes, judge every row on evidence, and stop when a new search adds almost nothing. The scorer checks the recorded sweep. It does not run the searches, and it does not judge fit.

What a pass shows is limited. The record is consistent, every kept company has evidence, the sweep re-found the seeds you held back, and the last lane stopped adding companies. It does not show the searches happened as written, or that no part of the market was missed. Two held-out seeds can both be found while a whole segment is absent. Say so when you report the list.

Companies, not people. People come later, in the main skill.

## Contents

- Activation
- Step 1: pick the seeds and hold some back
- Step 2: fingerprint the seeds
- Step 3: run the lanes
- Step 4: judge every row
- Step 5: write the draft and score it
- Reading the result
- What this mode will not do

## Activation

- "Build a company list from my best customers", "find companies like these"
- "I only have a title filter and it misses companies", "is my list wide enough"
- `/prospect-list:who-to-contact seeds`

## Step 1: pick the seeds and hold some back

Ask for about ten companies the operator already knows are a good fit. Five is the default floor. For each, write the domain and one line on why it fits: the buyer, the size, the motion. A seed with no reason teaches the search nothing.

Then hold back at least two seeds. Never use them in a search, in any lane: not as an input, not in the description of what was searched, not by name. They are a check. If the sweep misses them, it is too narrow. If it finds them, that is a good sign, not proof: they are two companies, and they only stand for the parts of the market they come from. Hold back seeds that differ from each other, so the check covers more than one kind of customer. Choose the holdout before the first search so nobody picks it after seeing the results.

Give each held-out seed a `name` (the company name, required) and any other names it goes by in `aliases`. The scorer catches those names in a lane's search text as whole words, spaced, hyphenated or joined ("Acme Health", "acme-health", "AcmeHealth", but not "Acme Healthcare"), with or without a trailing legal form such as Inc. or Ltd, and any host of the company, also when URL-encoded. It cannot catch a description that points at the company without naming it; keep those out by hand. If a held-out company's name is a common word that ordinary searches use ("Remote"), set `generic_name: true` on that seed: its name is then not matched, its hosts still are, and the report says the name check is off by choice.

If a holdout is missed and you change the lanes or the filter to find it, that holdout has now shaped the search. Move it into the inputs, hold back two different seeds, and note the swap in the report.

Also collect `exclude`: existing customers, competitors, and anyone on a do-not-contact list. Seeds and excluded companies are never kept, even when a lane finds them. A held-out seed that is also a customer still counts for recall.

Every host counts as its base domain: app.acme.example, sales.acme.example and acme.example are one company for duplicates, exclusions, holdouts and leaks (acme.co.uk keeps its three labels). If a host is a platform whose subdomains are separate companies, list it in `shared_hosts`. Some country domains cannot be read offline (is held.school-board.nz a company, or a school under school-board.nz? is app.me.ai part of me.ai?). The scorer knows a short list of country suffixes such as co.uk and com.au; for any other host with three or more labels under a country code it refuses and asks you to list the company domain in `company_domains`. A declaration only settles a boundary the scorer cannot read; one that would split a subdomain off its company (app.acme.example, or app.customer.de when customer.de is already in the record) is refused. If a lane searches a parent or neighbour of a declared held-out seed (customer.de or sales.customer.de for app.customer.de), the scorer cannot tell whether it is the same company and refuses: declare it in `company_domains` if it is a separate company, or take it out and rerun the lane.

## Step 2: fingerprint the seeds

Look at the remaining seeds (not the holdout) and write down how they describe themselves: the industry words on their own sites, the keywords they use, what their one-line descriptions share, the tools they list, the roles they hire. Use the tools the operator already has: a data source they pay for, a directory, a search engine, their own CRM export. Name none here; the method does not depend on one.

The fingerprint is a short list of ways to describe the same company. Operators who start from one title filter miss companies that do not label themselves the way the filter expects. The fingerprint is how you find those.

## Step 3: run the lanes

Turn the fingerprint into several lanes. A lane is one way of searching, different from the others:

- by how companies describe themselves (the words on the site, the category)
- by what they use (the same tools or stack)
- by what they do this quarter (the same role being hired, the same kind of announcement)
- by who looks like the seeds (similar-company search from one or two seeds)

Before the first lane, write the lane plan: which lanes you will run and which part of the market each one covers. Run every planned lane. A narrow lane can come back dry while a planned lane would still add many companies, so the dry check means something only after the plan has run.

For each lane write down: its name, what was searched (`searched`), which inputs were used (`inputs`), and every company it returned, by domain (`found`). The scorer counts the rows and the new rows (companies no earlier lane found) from `found`, in lane order. Never type the counts. Record a lane that returned nothing with an empty `found`: it is kept as history but does not count toward the floor, and the last lane must return companies. Three lanes that return companies is the default floor. Keep adding lanes until the last one comes back dry.

Never put a holdout seed in a lane's search, not even inside a phrase like "companies like X".

## Step 4: judge every row

Give every company one `fit`: `yes`, `no` or `unsure`. A cheap classifier or a quick read of the site is fine for this. The scorer does not check the judgment. It checks that a `yes` carries evidence:

- `url`: the page where you saw it
- `quote`: the words on that page that show fit (at least three words, copied, not paraphrased)

If you cannot point to the page, the row is not a `yes`. Mark it `unsure` and leave it out of the count. An `unsure` row is never kept. A company found by two lanes is one row. Every company in any lane's `found` needs a row, and every row must be in some lane's `found`.

A seed or an excluded company that comes back is judged like any other (a held-out seed must be judged `yes` to count for recall), but it is not kept.

## Step 5: write the draft and score it

Write `gtm/seeds.json` (create `gtm/` if missing). Use [examples/seeds-good.json](../examples/seeds-good.json) as the shape.

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/score_seeds.py --file gtm/seeds.json
```

Settable defaults, all at the top of the file: `min_seeds` (5), `min_lanes` (3), `dry_share` (0.10), `min_why_words` (3), `min_evidence_words` (3). They are defaults, not industry facts. Lower or raise them if your market needs it, and say so in the report.

## Reading the result

| Result | Exit | What it means | What to do |
| --- | --- | --- | --- |
| a qualified company list | 0 | The record is consistent, kept companies have evidence, the holdout was re-found and the last lane is dry. Not proof that no segment was missed. | Go to the `Next:` line. |
| a sweep that is too narrow | 1 | A held-out seed was not found, or was judged `no` or `unsure`. | Keep this run's result. Widen the lanes or loosen the filter, then move the missed seed into the inputs and hold out two fresh seeds before rerunning (Step 1). Never report recall on a holdout the search was tuned to find. |
| keep sweeping | 1 | The last lane still added 10% or more new companies. | Run another lane that searches a different way. |
| a sweep that is not ready | 1 | Missing evidence, a duplicate, a found company with no judgment, a holdout in a search, or no holdout. | Fix each `- what is wrong → what to change` line. |

If a held-out seed was judged `no`, the filter is wrong: a known-good company failed it. Loosen the filter, then rejudge the rows, and hold out fresh seeds for the next run (Step 1).

## What this mode will not do

- It does not search for you, buy data or call any service. You run the lanes with what you have.
- It does not pick people. After a pass, run the row-level ICP check with `/qualify-before-enrich:qualify-before-enrich`, then name people with the main skill.
- It does not send anything. A human acts.
- It ships no company lists or datasets. The list is yours, written to `gtm/seeds.json`.
