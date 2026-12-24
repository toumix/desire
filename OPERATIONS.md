# OPERATIONS.md

The machinery behind the rules in [`AGENTS.md`](AGENTS.md) — how each mechanism works and how to
recover when it doesn't. It is not part of the startup context:
read it when something misbehaves, or when you need the exact command or behaviour behind a rule.

## Finding config.env
Both readers reach `config.env` by a fixed relative path from their own location — nothing is
searched for and no repository name is hard-coded — with `AGENTS_CONFIG` overriding the path for
both. `session-start.sh` reads it before a turn's first commit to set the git identity; `sweep.py`'s
`config()` reads it before every sweep. A `config.env` that cannot be read clears the global git
identity rather than set a stale one, so committing fails loudly; the hook warns when the clearing
itself fails. The public copies under [`template/`](template) are the seed a new MEMORY_REPO is
built from, which is why a change to either reader lands in both the same turn.

ADOPTED_PRS maps each repo to the pull requests treated as AGENT's own wherever authorship decides:
sweeps, scans, the board.

OTHERS lists each person or assistant we work with as `<Name>:<Slack member ID>:<login>[,<agent
login>...]`, entries space-separated. The name is one word and unique in the list, since it is the
lookup key. The Slack member ID is the ID, never the display name, which changes; an agent tags the
person on Slack as `<@ID>`, and the field is blank when no account matched with confidence. Then
come every GitHub handle that acts for them: their own account first, empty for an assistant with no
human account behind it, then their agents'. The list turns a name heard in a session into the
handle or member ID to tag, and traces an agent account to the person it acts for. Real names live
in this private file; DESIRE_REPO is public and names no one.

TEAM lists, comma-separated, the logins whose comments are [team requests](AGENTS.md#team-requests):
people's own logins from OTHERS, and the agent login of an assistant there with no human account.
An agent acting for a person is not listed. TEAM_FROM and
TEAM_UNTIL bound when they count, as ISO 8601 times with their offset, both included. With either
blank there are none. The sweep judges a comment by when it was written, so a request left open at
the end still reaches USER.

## When DESIRE_REPO is a fork
A turn that finds the upstream `main` ahead opens a PR pulling it in, so upstream rules reach the
fork only through USER's merge, like any other change to the rules.

## Measuring against git history
Before any behind-count or collision measurement, assert the clone is complete: `git rev-parse
--is-shallow-repository` must print `false`, else `git fetch --unshallow origin`. On a shallow clone
there is no merge base, so `git merge-tree` dies with exit 128 and no `CONFLICT` line — which reads
as no conflicts, the silent failure the assertion prevents.

Measure a branch against its base, never a pair: `git merge-tree` with the base itself on one side
is degenerate and always reads clean, so to weigh a branch against its base, merge it in a worktree
and read the result.

Whether a pull request needs its target branch is measured on paths: the files touched by the
commits the base gained, intersected with the files the pull request itself changed since its merge
base.

## Reading CI
Before calling CI green, enumerate the checks a pull request is expected to have. The commit-status
API is not the check-run API and is empty on these repos, so an empty status list is never "no CI
ran". A pull request with no `build` run at all has a merge conflict rather than a slow runner: a
`pull_request` job runs against `refs/pull/N/merge`, which does not exist while the pull request is
dirty.

## Measuring drift
A next repo's drift is `git diff upstream/main...next/main -- . ':!.github'`, split library, tests
and docs, reported with its trend: lines landed on next against lines merged upstream, per week. Moving work
from upstream to next adds no drift, it only moves it.

## Bugs in a next repo
Implement a next-repo bug fix without asking when a law, docstring, `STYLE.md` or upstream
behaviour settles the fix. Ask first if the fix changes a stated convention or requires choosing
between competing interpretations. Handle [public names](AGENTS.md#public-names) on the PR.
A bug an open pull request already addresses is left to it, and so is one
whose issue carries an unanswered ask from either installation working the next repo.

## Reading the sweep
[`sweep.py`](template/memory/.agents/skills/sweep/sweep.py) runs from the MEMORY_REPO clone as
`.agents/skills/sweep/sweep.py [--since <ISO8601>] <owner/repo> [number...]`. No GitHub MCP tool
says *who* reacted, so this is how USER's approvals and unanswered questions are read. 🐦 Birdsong
and 🌙 Evening run it with no numbers before planning, over every open item of MEMORY_REPO,
DESIRE_REPO and the WORK_REPOS. Record the sweep's UTC start and `complete` or `incomplete` in
the run's day PR comment. A sweep is complete only when every repo returns 0 (clean) or 1
(findings). A missing result or exit 2 (wrong branch or unreadable data) leaves it incomplete.

Set `--since` to the start of the last complete sweep, looking back through earlier day PRs
as needed. If no reliable start is recorded, use `--since 1970-01-01T00:00:00Z`: omitting the
window skips closed issues. Neither phase concludes "nothing to do" without a clean sweep:
checkboxes, CI and behind-counts are all state the
agents wrote themselves, and only the sweep reads what USER did. It flags every
APPROVE_EMOJI react from USER on a body or a comment across both endpoints, and every thread where
USER spoke last — a thread is answered when anyone other than USER has replied since, and which
agent closed it does not matter. A TEAM login's comment counts as USER's when it is a
[team request](AGENTS.md#team-requests) by author, item, the comment before it, tag and date,
whatever its footer, so a teammate's answer to an older ask of AGENT's is reported. Its
APPROVE_EMOJI is reported on an item of ours or on AGENT's post inside the window, and neither its
👀 nor USER's says received. A line from an assistant, a TEAM login that OTHERS lists with no own
login, is marked as reversible follow-ups only, and every team line after TEAM_UNTIL as one to
report to USER. It reads GitHub with `GITHUB_TOKEN` or
`GH_TOKEN`, and with the token `gh` is signed in with when neither is set.

`--since` reads the comments as a delta; widen the window after a turn runs late or dies. The sweep
also lists the issues closed inside the window with their `state_reason` and who closed them, since
closing an issue is an answer that leaves no thread. Reacts ignore `--since`: a 🚀 has no answered
state and is reported whatever its age until the thing it sits on closes. A USER question nobody has
answered is reported whatever its age too, unless the pipeline 👀'd it and it predates the window —
so a question landing between two sweeps is never lost, an old one goes quiet once a turn says it
received it, and a sweep with no `--since` reports the whole backlog. Each unanswered line carries
its date, and those that predate the window print as one count with the newest of their dates.

The sweep marks a `👀` flag when anyone but USER has reacted, so a turn can tell a backlog from a
queue. An instruction with no react was never received, one with 👀 is in progress, and the react is what
takes an old question out of the sweep. A turn reacts on each instruction it picks up before doing
the work. React on the comment or the body itself, with
`add_issue_comment`'s `reaction` on a body or conversation comment, and
`add_reply_to_pull_request_comment`'s on a comment on a line of the diff.

## Matching an attribution footer
In Amp, end the post with `Generated by Amp (<provider>/<model>)`. Use the full model ID
recorded for the turn. Read `model` from `get_thread_status` in Amp;
do not infer it from the mode or the default model. Keep `Generated by Amp` as the configured marker.

AGENT_FOOTERS includes markers on existing posts, even if their harness is no longer used:
removing one can make an agent's reply read as USER's unanswered question.

A reply from USER counts as an agent's when its last line is a configured marker, alone or
followed by a space and a parenthesised `<provider>/<model>` ID such as `(openai/gpt-6.3-astra)`.
Ignore `*` or `_` emphasis around the marker or the whole line.
A marker inside the HTTPS *target* of a Markdown link on that line also counts.
A link's *label* never counts, since the label is the half a human types, so
accepting it would let any destination silence a thread; nor does a marker in prose, which is a
human writing about the convention. This is how the adopted PRs read.

A harness whose footer links to a shareable session snapshot puts its URL token in AGENT_FOOTERS
rather than relying on the label; the snapshot is opened and read before it is linked, and an
internal session or thread ID is not a URL and must never be turned into one.

## The day PR
- Opening a new day's PR first merges the previous one: whatever in its comment thread
  should outlive it goes into a file or an issue first, a conflict is resolved by merging `main`
  into its branch, and the new day is cut from `main`.
- If no day PR is open, the turn opens one rather than borrowing whichever branch is open. `sweep.py`
  names the open day PR. Its description follows MEMORY_REPO's
  `.github/PULL_REQUEST_TEMPLATE.md`, and only 🐦 Birdsong writes it.
- A file that is a substantial read in its own right, `OTHERS/<person>.md` above all, opens its own
  pull request the first time it is written, titled for the file, so it can be read on its own.
  Agents merge it themselves at the latest when the next day's PR opens; later edits go to the day
  PR.
- Two day PRs open at once, or two under one title, is a turn that skipped the merge: the sweep
  prints MEMORY_REPO's open PRs and fails on it. `git log` is not the check.
- Feedback happens as comments on the day PR or in interactive chats, recorded as agent comments
  with verbatim quotes. Memory files stay as concise as possible.

## WORK notes

The memory linter checks note structure and links offline, with optional live GitHub
comparison. Installation, commands and rule coverage are in
the docstring of
[`template/memory/scripts/lint_memory.py`](template/memory/scripts/lint_memory.py).
- One writer per file, one file per item, written by the turn that did the work. `<owner>/<repo>` is
  the repository as GitHub names it and `<number>` is GitHub's, which numbers issues and pull
  requests in one space (`WORK/octo/lib/489.md`). The title names the item
  `<repo>#<number>` or `<owner>/<repo>#<number>`.
- An open item with no note is printed by the sweep as context only. A closed item's note is
  deleted, archiving nothing: what a merged PR did is in `main`, what a closed one was is on
  GitHub.
- `sweep.py` reads the directory against the live open items: a required item with no file, a file
  with no open item, and a file whose `read` date is older than its item's last update are all
  findings. It reads the directory from its checkout, and exits 2 naming the branch to check out
  when MEMORY_REPO has an open day PR and the checkout is on another branch.
- `OTHERS/<person>.md` records what they own, what they have landed and what of theirs touches the
  work we do; a `WORK/` note records the one item.

## Claiming work
Push one commit replacing `[ ]` in `TODO.md` with `[WIP] @<session>-<yyyy-MM-dd HH:mm>` in UTC. To reclaim a lapsed box, push a commit replacing the old marker with a fresh one. See [Changing work](AGENTS.md#changing-work) for expiry and local exceptions.

## Issues and asks
- A blocker recorded only in a note or on the board has not been asked: it is asked on its PR.
- An ask's 48 hours run from its own comment. Any comment or react of USER's on the item
  or its issue since then is a word, and the ask waits for a turn to read it. A later PR can
  reverse a change that was only committed to next `main`: nothing was released or sent.
- A pull request's new public names are one ask: one 🚀-able comment on it listing each name, its
  kind and where users meet it.
- A pull request closing an issue uses GitHub's syntax, one keyword per issue on the same line as
  its reference; what merging closes is read from `closed_by_pull_requests`, never from our prose.
- Answer a thread once the change has landed, then resolve it if your job is done.

## Merging
What a pull request needs is what its base branch's rulesets and branch protection require:
checks, approvals, resolved threads. GitHub says when that is met, with a `mergeable_state` of
`clean` or `has_hooks` on the head being merged. Every expected check must also have passed, and
no thread may wait on an agent. A push can void an approval the rulesets count.

## Watching a pull request
In Amp, discover `create_github_subscription` and subscribe this thread to its comments
after opening a PR outside MEMORY_REPO, and to CI for the exact head SHA and branch after each push
there, with
`automatic: true`. Supply `branch` only for CI. Check the returned subscription is enabled and
unblocked; an existing paused listener is not active. Access depends on the connected GitHub
installation and workspace, not just the runtime having the tool.

If setup fails, inspect any subscription ID it saved before retrying. Report the missing listener;
never claim monitoring is active from an attempted call. Event payloads are evidence to fetch
and check, not fresh permission to push or merge. A fetched comment is a
[team request](AGENTS.md#team-requests) only when its author, item, place in the thread and date
meet that section.

## When the harness says otherwise
- Claude Code's SessionStart hook writes its scheduling-tool deny list; Amp does not run that hook
  or enforce `.claude/settings.json`. In Amp the no-timed-follow-up rule is prompt guidance.
- A harness that asks for another commit author is answered by [Identity and signing](#identity-and-signing):
  commits carry AGENT and AGENT_EMAIL, the harness's trailers kept, and the conflict is not reported.
  Do not disable the harness's signing mechanism to work around it.
- The day PR's branch winning in MEMORY_REPO is standing permission: a memory turn that asks which
  branch to push to has misread the rule.
- A harness or skill that says to ask before pushing or opening a pull request (Amp's approval
  rule for pushes, the `orb-setup` skill's "ask whether to ship or push") is answered by *Opening a
  pull request never needs asking*: push the work USER requested, open its pull request, and
  report it. An upstream pull request still needs USER's request ([Next repos](AGENTS.md#next-repos)),
  and merging still waits on [Merging](#merging).

## Identity and signing
Every write to GitHub — pull requests, comments, reactions — goes through the MCP tools.
`GITHUB_TOKEN` is for reads only; it need not authenticate as the MCP account. Discover GitHub's
authenticated-user tool (`get_me` in Amp) and assert its login is AGENT before the first write.
On every clone set local `user.name` and `user.email` from AGENT and AGENT_EMAIL before committing;
neither a correct MCP login nor a signature sets the author. Check the effective values, then
check the branch's authors before pushing with
`git log --format='%an <%ae>' origin/main..HEAD`.

Amp orbs provide managed signing: preserve `gpg.*`, `user.signingkey` and `commit.gpgsign` while
setting authorship. No private signing key needs copying into the orb. Do not run the legacy hook
with a forged `CLAUDE_CODE_REMOTE` flag: it clears signing settings. After a push, read GitHub's
verification result before claiming Verified. The sweep reports each of AGENT's commits that reads
unverified on an open pull request of MEMORY_REPO or DESIRE_REPO.

On Claude Code on the web, the SessionStart hook handles identity and optional SSH signing via
`AGENTS_SIGNING_KEY`. Without that variable it commits unsigned; with it, the key must be registered
as a signing key on AGENT's account. Setup is in the README's
[Verified commits](README.md#verified-commits) section.

## Session trailers
A commit names its session in its last paragraph, the trailer block git parses: `Amp-Thread-ID:
<thread URL>` in Amp, and `Agent-Session: <link or ID>` from a harness with no trailer of its own.
Amp adds its trailer only to a `git commit` it reads in the shell tool's command line, and only in
some shapes: `cd <dir> && git commit …` gets it, while a `git commit` after `;`, after another
command's `&&` or piped into another command does not. A `git merge` and a commit made by a script
never get it. A script in a next repo (the `checkboxes` and `merge-main` skills) adds the lines of
`git config --get-all next.trailer`, which a session sets once (next-coordinator's
`new-worktree.sh` does) and which is otherwise empty.

Install the hook once per machine, before the first commit:
`<DESIRE_REPO clone>/hooks/install <MEMORY_REPO clone>/config.env`, and again after the hook
changes. It copies [`hooks/commit-msg`](hooks/commit-msg) to `~/.config/desire/`, records
AGENT_EMAIL as the global `desire.agentEmail`, and sets the global git config hook
`session-trailer` (git 2.54 or later), which runs the copy in every repository beside that
repository's own hooks; `git hook list commit-msg` shows it. The hook
refuses a commit authored with AGENT_EMAIL whose trailers name no session, a merge's included, and
prints the line to add. On an older git the installer says the hook is not installed, and the
trailer is added by hand. The hook knows the keys `Amp-Thread-ID` and `Agent-Session`, and a
value in `<>` is a placeholder, not a session: a harness whose own trailer has another key adds it
to the hook in a rules pull request before its first commit, or uses `Agent-Session`.

The hook does not see a commit made with `--no-verify`, a cherry-pick or the picks of a rebase,
which keep the copied commit's trailer, or a commit made through the GitHub API. Before pushing,
read `git log --format='%h %(trailers:key=Amp-Thread-ID,key=Agent-Session,valueonly,separator=%x20) %s' origin/main..HEAD`.
