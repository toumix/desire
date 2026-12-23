**The sweep asks GitHub again before it gives up a repo** (`template/memory/.agents/skills/sweep/`)
— a 429, a 403 that names a rate limit, a 5xx and a dropped connection are retried three times,
after `Retry-After` or 30, 60 and 120 s, then the sweep exits 2. Ruling: #265.
