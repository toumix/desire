**`config.env` lists others by name, Slack member ID and handles** (`AGENTS.md`,
`OPERATIONS.md`, `template/memory/config.env`, `template/memory/AGENTS.md`): an eleventh config
value, `OTHERS` (named after MEMORY_REPO's `OTHERS/` folder), one entry per person or assistant, `<Name>:<Slack member ID>:<login>[,<agent
login>...]`. The name is one word and unique. The Slack field holds the member ID, never the display
name, blank when no account matched with confidence, and an agent tags with `<@ID>`. The own login
comes first, empty for an assistant with no human account, then the agents'. A name is looked up
there before anyone is tagged. The template carries placeholders only.
It replaces USER's 08-30 ruling, recorded only in MEMORY_REPO, that memory records handles only and
never writes down a real name: real names belong in the private `config.env`. USER, live on
2026-12-18: *"update config.env to include a list of collaborators with their given names and their
handles"*. Ruling: #284.
