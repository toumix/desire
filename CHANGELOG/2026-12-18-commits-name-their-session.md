**Every agent commit names its session in a trailer** (`AGENTS.md`, `OPERATIONS.md`, `hooks/`) —
`Amp-Thread-ID: <thread URL>` in Amp, the harness's own elsewhere, `Agent-Session:` from a harness
with none. A pushed commit without one is a bug reported in a DESIRE_REPO issue. `hooks/install`
copies `hooks/commit-msg` to `~/.config/desire/` and sets a global git config hook (git 2.54+)
running it, which refuses a commit
authored with AGENT_EMAIL whose trailers name no session. USER, live through Puck on 2026-12-18:
*"can we make sure the next ones do have thread IDs?"*, then *"yeah enforcing it with a git hook
would be great!"*. [Ruling #286](https://github.com/toumix/desire/issues/286).
