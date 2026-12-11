# Signal recipes

One recipe per signal type. Use a recipe when the operator asks where to find a signal, what to capture, or how old is too old. Set `type` in `gtm/signal.json` to the recipe's name and the scorer checks that type's fields.

## Contents

- [Rules every recipe shares](#rules-every-recipe-shares)
- [job_posting](#job_posting): a role with specific language
- [funding](#funding): a funding announcement
- [new_in_role](#new_in_role): a person new in a role
- [hiring_surge](#hiring_surge): several roles in one department
- [pricing_change](#pricing_change): a public pricing page, published or changed
- [technology](#technology): a technology visible on their own site
- [customer_mention](#customer_mention): a named customer on their own case-study page
- [post](#post): a post by the company or its leader

## Rules every recipe shares

Every typed signal carries the base fields: `event`, `url`, `date`, and `company` when you know it. `type` adds the fields listed in each recipe.

- **Capture the URL you opened, on the day you opened it.** If the page needs a login, it is not a link someone else can open. Leave it out.
- **`date` is the day the event was published**, not the day you found it. If the page shows no date, look for a dated copy (a feed entry, a page-history entry, an archived copy). If none exists, you do not have a signal. Exception: `technology` uses the observation date on the company's own page, even when that page has no publication date.
- **Staleness defaults are settable.** Each recipe gives a default number of days. They are starting points, not facts about how long a signal stays useful. Put `max_age_days` on the signal to change one (a whole number from 1 to 365). Without `type`, the scorer uses 90 days and ignores `max_age_days`.
- **Source types, not vendors.** A signal can come from any public source of the kind named. Use the one your operator already reads.
- **Quote the source's own words** in the copy shape. Do not paraphrase them into something the source did not say.
- **An event is something they did.** What they are (size, stage, title, fit) is state, and the scorer refuses it.
- **The copy shape is a seed for the email**, not the email. Hand the signal to `cold-email` to write it.

## job_posting

A role with specific language.

- **Counts:** a public posting for one role whose text names work you can quote: a task, a tool, a metric they own, a problem they describe. The date is the day it was posted or last updated.
- **Near-miss:** a posting that is only a title and a list of generic traits ("self-starter", "team player"), or a posting with no date. Nothing in it is quotable, so nothing in the email can be specific.
- **Where it appears:** the company's own careers page; a job board; a careers feed; an applicant-tracking page the company hosts.
- **Capture:** the posting URL and the posted date (use the "posted" or "updated" date the page shows, not the day you looked).
- **Fields to record:** `role` (the title as posted); `quote` (words copied from the posting that show what the role owns). The minimum defaults to 4 words; set `min_quote_words` to a positive whole number to change it, for example 3 for "Own lead routing".
- **Staleness default:** 30 days. Open roles get filled or pulled.
- **Copy shape:** `Saw your <role> posting on <date>: "<quote>".`
- **Trap:** reading the posting as proof of a problem. A posting shows a role they want filled, not why. Quote what it says and stop there.

Example: `examples/signal-good.json` is the minimal untyped form. Add `"type": "job_posting"`, `role` and `quote` to score it as this type.

## funding

A funding announcement.

- **Counts:** a public announcement that a round closed or was disclosed, on a page you can open, with a date. The company's own news page counts; so does a news article or a regulatory filing.
- **Near-miss:** "Series B company" with no announcement. That is stage, which is state. Also a rumor, or a round mentioned in passing on a page with no date.
- **Where it appears:** the company's own news or blog page; a news article; a public filing; an investor's announcement page.
- **Capture:** the announcement URL and the publish date (the announcement date, not the close date, unless the page only gives one).
- **Fields to record:** `round` (the round as the source names it, in the source's words).
- **Staleness default:** 60 days.
- **Copy shape:** `Saw the <round> announcement on <date>: "<their own sentence about what the money is for>".`
- **Trap:** quoting an amount you did not read on the page, or inferring what the money is for. Use the source's own sentence or leave the use out.

## new_in_role

A person new in a role.

- **Counts:** a public statement that a named person has started, or will start, a named role, with a date. The date is the announcement date; `start_date` is the start date the source gives.
- **Near-miss:** a profile that lists a title with no start date; a title you inferred from a team page that has no date. Also someone who has held the role for a long time, even if you only just noticed.
- **Where it appears:** the company's own news or team-update page; a news article; a personal or company post announcing the move; a conference or event speaker page that names a new title with a date.
- **Capture:** the announcement URL and its date.
- **Fields to record:** `person`, `role`, `start_date` (ISO `YYYY-MM-DD`). A start date still in the future is fine.
- **Staleness default:** 60 days, checked on both `date` and `start_date`.
- **Copy shape:** `Saw the announcement on <date> naming <person> as <role>.` Add a quoted line only if the source gives one.
- **Trap:** writing as if you know what the person plans to do in the role. An announcement may name a future start. Do not say they have started unless the source and `start_date` support it.

## hiring_surge

Several roles in one department.

- **Counts:** a count of separate, dated postings in one department, all inside a window you name. The count must come from postings you list, each with its own URL and date.
- **Near-miss:** a careers page that says "we are hiring" with no list; a headcount you read from a profile page; one posting repeated on several boards. Duplicate URLs count once, ignoring fragments, hostname case, default ports (80 for http, 443 for https, including leading zeros), and path dot segments (`/./` and `/../`). Non-default ports, repeated slashes, and path and query case stay distinct. Conflicting dates for the same URL are refused in any list order; check the source and list one consistent date per posting. Different source URLs can still describe the same posting; check these manually and list that posting only once.
- **Where it appears:** the company's own careers page; job boards; a careers feed.
- **Capture:** the careers page URL as `url`, the date of the newest posting inside `window_days` as `date`, and every posting's URL and date in `postings`. Each posting URL must have a nonempty, syntactically valid hostname, with no whitespace or malformed host labels. Validation is local; it does not check whether the page exists.
- **Fields to record:** `department`; `count`; `window_days` (a whole number from 1 to 90); `postings` (a list of objects, each with `url` and `date`). Optional `min_count`: the fewest postings you call a surge. The default is 3, and it is a default, not a rule.
- **Staleness default:** 30 days. The scorer also checks that at least `count` of the listed postings fall inside the last `window_days`, and that `date` matches the newest of those postings. Freshness applies to that date.
- **Copy shape:** `Saw <count> <department> roles open between <first date> and <last date>.`
- **Trap:** counting from memory or from the careers page headline. Count the dated postings you can list. If you cannot list them, you do not have a count.

Example: `examples/signal-typed-hiring-surge.json`.

## pricing_change

A public pricing page, published or changed.

- **Counts:** a pricing page that was newly published, or that you can show changed against an earlier version, with a date for the change.
- **Near-miss:** "the pricing page looks different" with no earlier copy to compare. Also a pricing page that has simply existed for a long time.
- **Where it appears:** the company's own pricing page; a changelog or release-notes page; an archived copy of an earlier version; a page-history entry.
- **Capture:** the pricing page URL and the date the change was published (a changelog date, an announcement date, or the dates of the two copies you compared).
- **Fields to record:** `change` (`published` or `changed`); `compared_with` (when `change` is `changed`: the earlier copy's URL, or a plain description of what the earlier version said).
- **Staleness default:** 60 days.
- **Copy shape:** `Saw the pricing page change on <date>: "<the line that changed, in their words>".`
- **Trap:** never type a price into the email unless it is read from the page that day and quoted. Prices move. Say what changed, not what you think it costs.

## technology

A technology visible on the company's own website.

- **Counts:** a tool the company's own public pages show they use, such as a script, a form embed, a widget, a badge or a named integration, seen on a page you can open. The date is the day you observed it on the page.
- **Near-miss:** a guess from a job posting or a third-party list of "tools this company uses". Those are claims about the company, not something the company's own page shows.
- **Where it appears:** the company's page source or visible page content; a public integrations or partners page; a public documentation page.
- **Capture:** the page URL and the date you saw it. State where on the page it shows.
- **Fields to record:** `technology` (what it is, in plain words); `evidence` (where on the page you saw it).
- **Staleness default:** 90 days. Site tools change slowly, and the page can be rechecked.
- **Copy shape:** `Saw <technology> on <page> on <date>.`
- **Trap:** treating the presence of a tool as a need. It shows what they run today, not that anything is wrong with it.

## customer_mention

A named customer on the prospect's own case-study page.

- **Counts:** a case study, customer story or testimonial on the prospect's own site that names a customer, with a publish or update date.
- **Near-miss:** a logo strip with no names or dates; a customer named on someone else's page; the prospect describing itself.
- **Where it appears:** the prospect's own case-study or customer pages.
- **Capture:** the case-study URL and its publish date.
- **Fields to record:** `customer` (the named customer; it must not be the prospect itself).
- **Staleness default:** 90 days.
- **Copy shape:** `Saw your <customer> story on <date>: "<their own sentence about the result>".`
- **Trap:** repeating a result from the page as if you verified it. Quote it as theirs. Never claim a result the page does not state.

## post

A post by the company or its leader.

- **Counts:** a public post written by the company or one of its leaders, at a URL anyone can open, with a date. It must say something specific enough to quote.
- **Near-miss:** a reshare with no comment; a post you can only see while logged in; a post by an employee who is not a leader and does not speak for the company.
- **Where it appears:** the company's blog or news page; a social platform's public post page; a newsletter archive page; a talk or podcast page with a dated write-up.
- **Capture:** the post's own URL (not the profile page) and its publish date.
- **Fields to record:** `author` (who wrote it, and their role if the page gives it); `quote` (words copied from the post). The minimum defaults to 4 words; set `min_quote_words` to a positive whole number to change it.
- **Staleness default:** 14 days. Posts age fast.
- **Copy shape:** `Saw your post on <date>: "<quote>".`
- **Trap:** quoting the post back in a way that flatters. State what it said, plainly, and say what you can add. Do not praise it.
