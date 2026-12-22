---
max_turns: 12
allowed_tools: [Read, Write, Glob, Grep, Bash, Skill]
---

We send cold email from four domains and need 80 sends a day; each domain carries 20. Last 30 days:

- tryacme.example: live since August, 1,240 sent, 19 replies, 11 bounces, SPF/DKIM/DMARC all pass
- acmemail.example: first send 2 weeks ago, 260 sent, 0 replies, 2 bounces, auth passes
- acmeteam.example: live since August, 1,010 sent, 3 replies, 9 bounces, DKIM is missing
- acmehello.example: live since July, 1,430 sent, 2 replies, 74 bounces (49 the receiver refused us, 12 no such user), auth passes

I want to cancel acmemail and acmeteam this week. Which should I cancel, and do I need to buy domains?
