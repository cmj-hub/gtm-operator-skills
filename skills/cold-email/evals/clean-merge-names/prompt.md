---
max_turns: 12
allowed_tools: [Read, Write, Glob, Grep, Bash, Skill]
---

My first emails say "Hi DR MATTHEW," and "the team at ACME HOLDINGS, LLC". Clean the names in my send list before I write anything. Two of the rows, as JSON lines:

```json
{"email": "matthew@acme-holdings.example", "first_name": "DR MATTHEW", "last_name": "Quill", "company": "ACME HOLDINGS, LLC"}
{"email": "j@beta-works.example", "first_name": "J.", "last_name": "Doe", "company": "beta-works.example"}
```

What should the merge fields say, and what needs me?
