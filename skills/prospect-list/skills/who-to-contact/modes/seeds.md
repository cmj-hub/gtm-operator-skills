# Seeds: from known-good customers to a qualified company list

Builds the company list that signals attach to. You start from companies you already know are a good fit, sweep several different searches for lookalikes, judge every row on evidence, and stop when a new search adds almost nothing. The scorer checks the sweep. It does not run the searches, and it does not judge fit.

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

Then hold back at least two seeds. Never use them as a search input, in any lane. They are the test. If the sweep finds them anyway, it is wide enough to find companies you do not know about. If it misses them, it is too narrow. Choose the holdout before the first search so nobody picks it after seeing the results.

Also collect `exclude`: existing customers, competitors, and anyone on a do-not-contact list. Kept companies are checked against it.

## Step 2: fingerprint the seeds

Look at the remaining seeds (not the holdout) and write down how they describe themselves: the industry words on their own sites, the keywords they use, what their one-line descriptions share, the tools they list, the roles they hire. Use the tools the operator already has: a data source they pay for, a directory, a search engine, their own CRM export. Name none here; the method does not depend on one.

The fingerprint is a short list of ways to describe the same company. Operators who start from one title filter miss companies that do not label themselves the way the filter expects. The fingerprint is how you find those.

## Step 3: run the lanes

Turn the fingerprint into several lanes. A lane is one way of searching, different from the others:

- by how companies describe themselves (the words on the site, the category)
- by what they use (the same tools or stack)
- by what they do this quarter (the same role being hired, the same kind of announcement)
- by who looks like the seeds (similar-company search from one or two seeds)

For each lane write down: its name, what was searched, which inputs were used, how many rows came back, and how many of those no earlier lane had (`new_rows`). Three lanes is the default floor. Keep adding lanes until one comes back dry.

Never put a holdout seed in a lane's inputs, not even inside a phrase like "companies like X".

## Step 4: judge every row

Give every company one `fit`: `yes`, `no` or `unsure`. A cheap classifier or a quick read of the site is fine for this. The scorer does not check the judgment. It checks that a `yes` carries evidence:

- `url`: the page where you saw it
- `quote`: the words on that page that show fit (at least three words, copied, not paraphrased)

If you cannot point to the page, the row is not a `yes`. Mark it `unsure` and leave it out of the count. An `unsure` row is never kept. A company found by two lanes is one row that lists both lanes.

Drop anyone on `exclude` from the kept list.

## Step 5: write the draft and score it

Write `gtm/seeds.json` (create `gtm/` if missing). Use [examples/seeds-good.json](../examples/seeds-good.json) as the shape.

```bash
python3 ${CLAUDE_SKILL_DIR}/scripts/score_seeds.py --file gtm/seeds.json
```

Settable defaults, all at the top of the file: `min_seeds` (5), `min_lanes` (3), `dry_share` (0.10). They are defaults, not industry facts. Lower or raise them if your market needs it, and say so in the report.

## Reading the result

| Result | Exit | What it means | What to do |
| --- | --- | --- | --- |
| a qualified company list | 0 | Seeds, holdout, evidence and a dry last lane all check out. | Go to the `Next:` line. |
| a sweep that is too narrow | 1 | A held-out seed was not found, or was judged `no` or `unsure`. | Widen the lanes or loosen the filter. The scorer names the held-out seed it missed. Do not move the holdout. |
| keep sweeping | 1 | The last lane still added 10% or more new rows. | Run another lane that searches a different way. |
| a sweep that is not ready | 1 | Missing evidence, a duplicate, an excluded company kept, or no holdout. | Fix each `- what is wrong → what to change` line. |

If a held-out seed was judged `no`, the filter is wrong: a known-good company failed it. Loosen the filter, then rejudge the rows.

## What this mode will not do

- It does not search for you, buy data or call any service. You run the lanes with what you have.
- It does not pick people. After a pass, run the row-level ICP check with `/qualify-before-enrich:qualify-before-enrich`, then name people with the main skill.
- It does not send anything. A human acts.
- It ships no company lists or datasets. The list is yours, written to `gtm/seeds.json`.
