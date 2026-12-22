# List — score and clean an existing send list

Scores a send list the operator already has (CSV or JSONL) across 6 axes, names the rows to remove, and says what to change. A second step cleans the `first_name` and `company` merge fields so the email reads like a person wrote it (see Clean the names). Run before any campaign: bad lists kill reply rates more than bad copy. Choosing who to contact is the prospect-list pack (`/prospect-list:who-to-contact`), not this mode.

## Contents

- Activation
- Inputs
- Scoring (6 axes, 100 total)
- Output
- What gets flagged automatically
- Clean the names
- Implementation
- References

## Activation

Loaded by:
- `rhythm` mode — Monday's list refresh
- User invocation: "Score my list", "Check list quality", "Clean my prospect list"

## Inputs

The skill accepts:

- **CSV** with at minimum: `email`, optional `first_name`, `last_name`,
  `role`, `company`, `signal`, `signal_date` (YYYY-MM-DD), `linkedin_url`,
  `stage`, `industry`
- **JSONL** with same fields

Use the operator's existing private input path. Do not create a sample or export a CSV automatically. For Jay, creating any CSV requires his explicit approval after inspecting the exact contents.

If `brand-config.json` is loaded, the skill cross-references
`icp.segment`, `icp.role_targets`, `icp.exclusion_criteria`, and
`psp.signal_anchors` for scoring.

## Scoring (6 axes, 100 total)

| Axis | Max | What it catches |
|---|---|---|
| Dedup | 20 | Exact-match emails, near-duplicate same-company-same-person rows |
| Role-fit | 25 | Role title matches `brand-config.icp.role_targets` or known equivalents |
| Signal freshness | 20 | Signal age — fresh (≤14d) > recent (15-30d) > stale (>30d) |
| Email validity | 15 | Heuristic checks — RFC-shaped, no plus-extensions for B2B, no free-email domains, no role-account emails (info@, sales@) |
| Exclusion match | 10 | Row matches any `brand-config.icp.exclusion_criteria` → fail |
| Company-stage match | 10 | Company stage (from signal or heuristic) matches ICP segment |

## Output

Illustrative output format only: these are fictional formatting examples, not research findings or a prospect dataset. The free-mail entry is an operator-supplied placeholder.

```markdown
# List Quality Score — <file>

## Overall: <0-100>/100

| Axis | Score | Issues |
|---|---|---|
| Dedup | <0-20>/20 | <N> duplicate rows |
| Role-fit | <0-25>/25 | <N> rows outside ICP role targets |
| Signal freshness | <0-20>/20 | <N> stale signals (>30d) |
| Email validity | <0-15>/15 | <N> invalid / free-email / role-account |
| Exclusion match | <0-10>/10 | <N> rows hit exclusion criteria |
| Company-stage match | <0-10>/10 | <N> wrong-stage companies |

## Rows to remove (<N> total)

| Row | Email | Reason |
|---|---|---|
| 12 | `<operator-supplied free-mail address>` | Free-email domain (B2B) |
| 14 | info@organization.example | Role-account email |
| 22 | person@organization.example (Engineering Manager) | Role outside ICP (target: VP+) |
| 27 | person@another.example | Signal stale (45 days) |
| ... |

## Fix recommendations (in order)

1. Remove the 12 free-email + role-account rows (immediate)
2. Re-pull signals for the 8 stale rows (today)
3. Tighten role-fit list — 14 rows are "Engineering Manager" / "Director"
   while ICP targets VP+. Consider adding "Director" if the ICP has
   shifted, or excluding these rows.
4. Run `deliverability` mode on the sending domain before this
   list ships.

## Send-volume recommendation

With cleaning, the deliverable list is: <N - removed> rows.

Given warm-up state (`<warm_up_status>`), recommended weekly send
volume: <X> per day across <M> mailboxes = <X*M> per day = <X*M*5>
per week.

## Send the cleaned list

With `--write`, the script writes `<file>.cleaned.csv` and
`<file>.removed.csv` (with a `removal_reason` column) next to the input.
Ask before writing. The operator reviews both before importing into
Smartlead / Instantly / etc.
```

## What gets flagged automatically

### Dedup
- Same email → duplicate (keep the first row, remove the rest)
- Same `linkedin_url` → duplicate (remove all but most-recent signal)
- Same `first_name + last_name + company` → near-duplicate (warn,
  don't auto-remove — might be father/son etc.)

### Role-fit
- Compare each `role` against `brand-config.icp.role_targets`
- Apply role-equivalent map (built-in):
  - "Demand Gen Lead" ↔ "Head of Demand Generation" ↔ "VP Demand Gen"
  - "CRO" ↔ "Chief Revenue Officer" ↔ "VP Revenue"
  - etc.
- Rows where role doesn't match any target → flag with severity

### Signal freshness
- Compare `signal_date` to today
- Score:
  - 0-7 days = full score
  - 8-14 days = full score
  - 15-30 days = half score + warn
  - >30 days = zero score + recommend removal

### Email validity heuristics
- RFC-shape (`@`, `.`, no spaces)
- Free-email domains (gmail.com, yahoo.com, outlook.com, hotmail.com,
  proton.me, icloud.com, aol.com, gmx.com)
- Role-account patterns (info@, sales@, support@, hello@, contact@,
  marketing@, hr@, jobs@, careers@, admin@)
- Plus-extension addresses (person+marketing@organization.example) — flag as warn

### Exclusion match
- Each row scored against each `exclusion_criteria` entry
- Examples: "Pre-PMF (<$2M ARR)", "Enterprise-only ACV >$100k",
  "Government/regulated industries"
- Matches whole words from each criterion (text in parentheses is ignored)
  against the row's `company`, `industry`, `stage`, `segment`, `notes`,
  `signal`, and `tags` columns

### Company-stage match
- Read the row's `stage` column (Seed, Series A-F, Growth, Public)
- Match against the stage named in `icp.segment` ("Series-B SaaS" → Series B)
- Out-of-stage rows are a warning, not an automatic removal
- Out-of-stage rows flagged

## Clean the names

"Hi DR MATTHEW," and "the team at ACME HOLDINGS, LLC" read as a mail merge. After the list is scored, and before the first touch is written, run `clean_names.py` on the same file. It is a separate script from `score_list.py` because it does not score or remove rows: it fixes two columns and holds what it cannot fix.

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/clean_names.py --file gtm/send-list.csv --json
# --write adds gtm/send-list.names.jsonl: your fields plus first_name_clean, company_clean, name_status
# --acronym-max 4 keeps ALL CAPS company words of up to 4 letters as acronyms (default 3)
```

It reads `first_name` and `company` when those columns exist, and uses `last_name` only as a clue. Every row gets the original, the cleaned value, and `ok` or `hold` with a reason. The email address and original field whitespace are preserved exactly. JSONL values must be strings or null; null becomes an empty field. Other value types and invalid Unicode are bad input (exit 2), without echoing the input. Header names are trimmed and lowercased. Duplicate normalized headers or JSON keys are bad input (exit 2) before any row is reported or written, including exact duplicate JSON keys. With `--write`, input columns `first_name_clean`, `company_clean`, `name_status` and `name_hold_reason` are reserved: any collision exits 2 before reporting or writing. Rename existing annotations before writing. The destination must not exist, including as a directory or symlink. A complete file is published only after writing succeeds; failures exit 2 before the success report.

**First name** (rules, in order):
- Normalizes canonical Unicode equivalents to NFC for cleaning. Combining marks are accepted within letter sequences, including decomposed accents and names such as दीपक. Originals stay unchanged.
- Strips honorifics (Dr, Mr, Mrs, Ms, Prof, ...) and post-nominals (Jr, Sr, II, III, PhD, MD, MBA, CPA, ...). Supported credentials accept dotted spellings such as M.Sc., B.Sc., R.N. and P.E.; "Jane Quill, M.Sc." gives "Jane" when `last_name` confirms "Quill". Internal dots in personal suffixes stay distinct: J.R. is initials, not Jr.
- Takes the given name when every extra word is accounted for by an exact `last_name` match or a recognized trailing credential or generational suffix. Without a separate surname, unconfirmed surname or middle words hold, including "Mary Ann Smith". Reads "Last, First" ("Smith, John" gives "John"). Checks every comma component with the company legal-suffix matcher, including dotted suffixes, and checks the whole field for roles and company words, including hyphenated components such as "Co-Founder" and "Sales-Team", before choosing a comma component. An exact matching `last_name` exempts surname tokens in a supported surname position, so "John Sales" with `last_name` "Sales" gives "John". Roles elsewhere and company legal suffixes still hold; without surname confirmation, role words still hold. Given names such as "Jean-Luc" stay supported. A title before the comma conflicts with that order and holds unless `last_name` confirms the surname after the comma. Only trailing comma-separated credentials are removed: "Smith, John, PhD" gives "John", but "John, Jr., Smith" holds because its order is unclear.
- With a non-empty separate `last_name`, two name-shaped given words, plus any particles between them, are kept as the whole compound given name (maximum default 2 given words, settable with `--compound-max-words`; a third word such as "Mary Ann Smithson" holds). "Mary Ann" with surname "Smith", "Anna Maria" with "Rossi", "Jose Luis" with "Garcia" and "Maria del Carmen" with "Quill" stay whole. Titles, credentials and generational suffixes are stripped first, then an exact confirmed surname tail is removed before applying the compound rules. "Mary Ann Smith" with `last_name` "Smith" gives "Mary Ann". Each word must contain letters, hyphens or apostrophes; no word may equal the surname. Particles such as de, del, della, da, das, do, dos, di, la, le, van, von, der, den, bin, ben, ibn and al stay lowercase only between other words. One single-word role and department vocabulary rejects any compound containing a role word, so "Executive Assistant", "Customer Service" and "Talent Acquisition" hold even with a separate surname. Without a surname, unaccounted extra words still hold, including "Mary Ann". A single given name and a confirmed surname still work. Also holds department phrases "Customer Success", "Human Resources" and "Business Development" before selecting a given name, including case and hyphen variants. The same vocabulary holds standalone role and department labels with or without a surname, including "Finance", "Operations", "Recruiting" and "Procurement". Confirmed surnames remain exempt in supported surname positions.
- Fixes ALL CAPS and all lower case. Mixed case is left alone ("McDonald", "DeShawn"). Mc, O', D', and hyphenated names are cased by rule. Straight and curly apostrophes can occur together; each component gets the same casing and Mac uncertainty checks.
- Holds: a bare initial or separated initials such as "J-P" and "J’P" ("Jean-Luc" and "O’Neil" remain supported), a title with no name, a role or company ("Sales Team", "Acme Inc"), digits or symbols, a placeholder (N/A), two cased letters in one case (could be initials; uncased names such as 민수, طه and 李 are kept), a Mac prefix in one case (MacDonald or Mackenzie: the source does not say), a name that starts with a particle ("de la Cruz"), unless an explicit matching `last_name` settles the given name ("Al Smith" with `last_name` "Smith"), and an empty result.

**Company name:**
- Strips legal suffixes with their punctuation (Inc, LLC, Ltd, Limited, Corp, Corporation, Co, GmbH, AG, SA, SAS, BV, NV, Pty Ltd, PLC, and a few more). Suffixes also match after an unspaced comma ("Acme,Inc.") and across dotted letters ("Acme S. A."). Suffix text inside a word or at the tail of a larger spaced dotted acronym stays, so "Acme R. O. S. A." is not stripped as a legal suffix, while standalone "Acme S. A." loses its suffix. The final punctuation guard still holds a retained dotted acronym ending in a period. Attached or spaced ampersand and plus connectors before Co are normalized and kept, including after removing a further legal suffix: "Smith&Co Ltd" gives "Smith & Co" and "Smith+Co LLC" gives "Smith + Co". "Holdings" and "Group" stay. Holds when stripping leaves only function words, such as "The Limited" becoming "The". Holds if the stripped result has unbalanced parentheses, so "Acme (India Pvt. Ltd.)" needs manual review rather than producing "Acme (India".
- Drops a tagline after ` | `, ` - ` or `: `. Keeps the first component even when empty, so a tagline alone cannot become the company name.
- Fixes ALL CAPS only. Mixed case ("QuillWorks") and all lower case are left as the source has them. Unicode words of up to `--acronym-max` letters stay as acronyms. ASCII words with no vowel (HSBC) stay up to twice that limit (default 6 letters); the same flag sets both limits. Longer words and non-ASCII words above the short-acronym limit get normal Unicode case, so "ÉLAN FOODS" becomes "Élan Foods" and "БЕРЕГ ГРУПП" becomes "Берег Групп". Words with a digit or `&` (3M, AT&T) stay as acronyms. A name that is only an acronym stays.
- Applies the acronym limit separately to hyphen components, retaining the hyphens: "ABC-TECH LLC" becomes "ABC-Tech" and "ACME-USA LLC" becomes "Acme-USA" at the default limit. Uncertain Mac components still hold.
- Uses the first-name casing rules for company words that need normal case: Mc, O', O’, D' and hyphens are preserved; a Mac prefix with uncertain personal-name casing holds. Ordinary company words "MACHINE" and "MACHINERY" become "Machine" and "Machinery"; personal-name fields keep the Mac hold. Interior punctuation stays while letters are cased, so "ACME (EUROPE) FOODS LLC" becomes "Acme (Europe) Foods". A cleaned company ending in a connector or punctuation holds, including a period, except a balanced closing bracket: "Acme (Europe) LLC" becomes "Acme (Europe)", while "Acme (Europe" holds. Known mixed case stays as supplied.
- Holds: a bare domain, a name that becomes empty, a placeholder (checked again after tagline and suffix removal), and a person's name (a leading title with any number of name words, or a trailing personal credential at any name length, checked before and after suffix removal, or the contact's own name). The own-name comparison removes titles and credentials on both sides and avoids counting `last_name` twice when `first_name` already contains it, including "Last, First". When `last_name` and a supported given-name token are available, matching given-name and surname endpoints hold even if middle names or initials differ in either field. "Jane A. Quill" holds for Jane Quill, and "Jane Quill" holds for Jane Ann Quill. This conservative company hold still applies when unaccounted middle words hold the greeting itself. Extra words after the surname keep a company such as "Jane Quill Foods" distinct from "Jane Quill".
- Dotted credentials hold just like undotted ones: "Jane Quill, M.Sc." holds even for a different contact. Company ordinals II, III and IV stay when a legal suffix is removed or a commercial word is present (capital, fund, funds, group, holdings, solutions, technologies, consulting, services, foods, company). "Acme Capital II" stays; "Acme Capital III LLC" becomes "Acme Capital III". Other credentials still hold, and matching the contact's own name still holds.
- Brands beginning with an honorific remain on hold for a person to review, even when the source is a valid brand name. There is no brand exception list. Fix the merge field by hand or omit it.

Known limits, stated plainly: in an ALL CAPS company name a short real word ("NEW YORK CO") is treated as an acronym, so read the cleaned values before sending. A person's name that carries none of those signs is not detected as one. The script does not know which spelling a company uses on its own site.

Holds print as `- row N (field "original"): reason → fix by hand or drop the merge field`. Exit 1 when any row holds, 0 when none do, 2 on bad input. Every bad-input response ends on stderr with a sanitized `Next:` line directing the operator to check input, arguments and output destination with `--help`. Fix the held rows by hand or drop the merge field for them; never send a held value. Nothing is dropped and nothing is guessed.

## Implementation

Backed by `score_list.py` (Python 3.8+, stdlib only, no network).

```bash
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/score_list.py \
    --file gtm/send-list.csv \
    --brand-config brand-config.json \
    --json
# add --write to produce gtm/send-list.cleaned.csv + gtm/send-list.removed.csv
```

Every row to remove carries a `fix` (text: `- row N: email — reason →
fix`). Exit 1 ends with "Next: fix the lines above and run this again."
Exit 0 ends with `Next: /cold-email:cold-email write`.

Bundled prospect datasets are not distributed. See `examples/README.md` for the input contract; use only the operator's own private input.

How the script scores:

- Each axis earns its points in proportion to the rows that pass it.
  An axis with nothing to judge (no brand-config, no `signal_date` or
  `stage` column) is `n/a` and left out — never counted as a pass.
- The overall score is half the axis points and half the share of rows
  that survive cleaning, so a list where most rows fail *something*
  cannot score well.
- Exit 0 at 75+, 1 below, 2 on bad input.
- Signal freshness uses today's date; pass `--today YYYY-MM-DD` to
  re-score against a fixed date.

What the script does **not** do: stage inference from free-text signals,
external enrichment, or SMTP mailbox verification. Say so when those
matter for the decision.

## References

- `brand-config.json` — ICP, exclusion, role targets, PSP signal anchors
- [rhythm.md](rhythm.md) — Monday's caller
- `${CLAUDE_PLUGIN_ROOT}/scripts/score_list.py` — the scorer
- `${CLAUDE_PLUGIN_ROOT}/scripts/clean_names.py` — the name cleaner
- Send-volume math: warm-up rows in [deliverability.md](deliverability.md)
