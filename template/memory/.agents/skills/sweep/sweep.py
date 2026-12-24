#!/usr/bin/env python3
"""Sweep open PRs and issues for USER signal the pipeline has not acted on:
bodies and threads where USER spoke last, or a TEAM login inside its window on
an item of ours, right after AGENT or tagging AGENT, APPROVE_EMOJI reacts from
USER or, on our posts and items, TEAM, the
issues closed inside the window, MEMORY_REPO's open-PR count, and whether
every open item of a WORK_REPO that needs one has its `WORK/<owner>/<repo>/<number>.md` note in MEMORY_REPO, AGENT's commits GitHub does
not read as verified on the open pull requests of MEMORY_REPO and DESIRE_REPO, and
the commits that reached MEMORY_REPO's default branch inside the window with no
pull request or another author. A
finding is marked 👀 when the pipeline has reacted to say it received it. config.env is the ground truth for
USER, the repos and the emoji, and it sits at the root of this clone;
AGENTS.md's rules say what to do with a finding.

Usage: sweep.py [--since <ISO8601 UTC, e.g. 2026-08-18T00:00:00Z>] <owner/repo>
                [number...]
       # no numbers: every open PR and issue; --since windows the closes,
       # quiets a question the pipeline already 👀'd and counts the other
       # questions older than it on one line
Exit 0 and "clean" on a clean sweep, exit 1 with one line per finding, exit 2
when GitHub could not be read or `WORK/` is on the wrong branch — an incomplete
sweep is neither clean nor a finding, and reading it as clean is how a live 🚀
goes unanswered.
"""
import datetime
import functools
import http.client
import json
import os
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.request

CONFIG = pathlib.Path(__file__).parents[3] / "config.env"
DAY = re.compile(r"\d{4}-\d{2}-\d{2}\b")
FOOTER_LINK = re.compile(r"\[[^\]]*\]\((https://[^\s)]+)\)")


def find_config():
    """`config.env` at the root of the clone this file lives in. This script
    is in MEMORY_REPO because the config is, so there is nothing to search
    for: one is three directories up from the other, in the live repo and in
    the template alike. AGENTS_CONFIG overrides, which is how the tests point
    at one of their own."""
    return pathlib.Path(os.environ.get("AGENTS_CONFIG") or CONFIG)


def config(path):
    """config.env as a dict, so that the pipeline is configured in one place
    and this script hard-codes no repo and no agent. A value is everything
    after the first `=`; WORK_REPOS is a comma-separated list and ADOPTED_PRS
    space-separated `repo:number,number` entries; TEAM a comma-separated
    list of logins, read between TEAM_FROM and TEAM_UNTIL, which must carry
    an offset and come in order, else this raises; AGENT_FOOTERS a
    comma-separated list of the markers that identify an agent-authored post,
    each one current. Blank lines and `#` comments are skipped — the file is
    written by hand and the seed ships commented — while any other line
    carrying no `=` raises rather than parsing to a key nothing will look up,
    and a key the file does not set is absent, so a caller reading it raises
    too."""
    setup = {}
    for line in path.read_text().splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, separator, value = line.partition("=")
        if not separator or not key.strip():
            raise ValueError(f"config.env: no key in {line!r}")
        setup[key.strip()] = value.strip()
    if "WORK_REPOS" in setup:
        setup["WORK_REPOS"] = setup["WORK_REPOS"].split(",")
    if "TEAM" in setup:
        setup["TEAM"] = [login.strip() for login in setup["TEAM"].split(",")
                         if login.strip()]
    bounds = [setup.get(key) for key in ("TEAM_FROM", "TEAM_UNTIL")]
    if all(bounds):
        start, end = (datetime.datetime.fromisoformat(bound) for bound in bounds)
        if start.tzinfo is None or end.tzinfo is None or start > end:
            raise ValueError("config.env: TEAM_FROM and TEAM_UNTIL need an"
                             " offset each, TEAM_FROM first")
    if "AGENT_FOOTERS" in setup:
        setup["AGENT_FOOTERS"] = [
            marker.strip() for marker in setup["AGENT_FOOTERS"].split(",")
            if marker.strip()]
    if "ADOPTED_PRS" in setup:
        setup["ADOPTED_PRS"] = {
            repo: [int(number) for number in numbers.split(",") if number]
            for entry in setup["ADOPTED_PRS"].split()
            for repo, _, numbers in [entry.partition(":")]}
    return setup


class WrongBranch(Exception):
    """`WORK/` cannot be checked from this checkout: see `on_day_branch`."""


@functools.cache
def gh_token():
    """The token `gh` is signed in with, "" when there is no `gh` or it is
    signed out. Some runtimes sign `gh` in and export no variable."""
    try:
        return subprocess.run(
            ["gh", "auth", "token"], capture_output=True, text=True,
            timeout=10, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def token():
    """GITHUB_TOKEN, else GH_TOKEN, else `gh`'s own, else none."""
    return (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
            or gh_token())


def get(repo, path):
    """A GitHub REST resource, every page of a listing. A page holds 100 and
    `discopy/discopy` had 153 open items the day this stopped reading one page:
    the tail is the oldest, so a 🚀 on an old issue was invisible for good.
    Unauthenticated GETs work on public repos but are rate-limited to 60/hr;
    `token` is sent when there is one."""
    results, page = [], 1
    while True:
        request = urllib.request.Request(
            f"https://api.github.com/repos/{repo}/{path}"
            + ("&" if "?" in path else "?") + f"per_page=100&page={page}",
            headers={"User-Agent": "sweep",
                     "Accept": "application/vnd.github+json"})
        if token():
            request.add_header("Authorization", f"Bearer {token()}")
        with urllib.request.urlopen(request) as response:
            items = json.load(response)
        if not isinstance(items, list):  # a single issue, comment or user
            return items
        results += items
        if len(items) < 100:
            return results
        page += 1


def review_comments(repo, number, body):
    """An issue has no review comments, and the item itself says so: GitHub
    numbers issues and pull requests in one space and puts a `pull_request`
    key on the ones that are pulls, which `item` has already read. So the
    pulls/ endpoint is never asked about an issue at all, rather than asked
    and forgiven a 404.

    That distinction used to be the status code, and it is not ours to
    rely on: behind a gateway the same request answers 403, which this
    raises — rate-limited or forbidden is a listing nobody read, and
    swallowing it as no comments is what makes an unreadable thread look
    answered. Reading it as "not a pull request" instead would be the same
    bug wearing the other mask. Asking one fewer request per issue is the
    smaller half of the reason."""
    if "pull_request" not in body:
        return []
    return get(repo, f"pulls/{number}/comments")


def reactors(repo, kind, target, emoji, cache):
    """Who reacted with `emoji` on a body or comment, and when. The counts come
    with the target, so only the ones carrying it cost a request, and the
    listing is cached since both emojis are read off the same one."""
    if not target["reactions"][emoji]:
        return []
    if kind not in cache:
        cache[kind] = get(repo, kind)
    return [reaction for reaction in cache[kind] if reaction["content"] == emoji]


def closed_since(repo, since):
    """The issues closed inside the window, with why and by whom. USER answers
    some questions by closing the issue, which leaves no thread to read and no
    open item to walk. One listing per repo, which carries the closer as well
    as the reason; without a window there is no delta, hence nothing."""
    for issue in get(repo, f"issues?state=closed&since={since}") if since else []:
        if "pull_request" in issue or issue["closed_at"] < since:
            continue
        closer = issue.get("closed_by") or {}
        reason = f" {issue['state_reason']}" if issue["state_reason"] else ""
        yield (f"#{issue['number']} closed{reason} by "
               f"{closer.get('login', 'unknown')}: " + issue["html_url"])


def approvers(repo, kind, target, setup, cache, near=False, scope=True):
    """Who put APPROVE_EMOJI on the target: USER anywhere, a TEAM login inside
    its window on an item of ours or on AGENT's own post, which is where an
    ask sits (`near`). No `since`: a react has no answered state, so a window
    hides a live approval as readily as an old one, and every approval on a
    swept target is reported whatever its age."""
    near = near or agents(target, setup)
    return [login for reaction in reactors(
                repo, kind, target, setup["APPROVE_EMOJI"], cache)
            for login in [reaction["user"]["login"]]
            if login == setup["USER"] or (
                scope and on_team(login, setup) and near
                and in_window(reaction["created_at"], setup))]


def seen(repo, kind, target, setup, cache):
    """" 👀" when the pipeline has reacted to say it received the instruction,
    "" when nothing has: a flag alone cannot tell the two apart. No `since` —
    an old 👀 still says received. Neither USER's 👀 nor TEAM's is the
    pipeline's."""
    return " 👀" if any(
        reaction["user"]["login"] != setup["USER"]
        and not on_team(reaction["user"]["login"], setup)
        for reaction in reactors(repo, kind, target, "eyes", cache)) else ""


def agent_footer(body, setup):
    """Whether `body`'s last line is one of AGENT_FOOTERS.

    Attribution formats belong to the installation's configuration, not this
    script. Keep markers needed to recognise existing agent-authored posts,
    including those made from USER's handle.

    A marker counts as the whole final line (optionally with a model ID), or inside
    the HTTPS target of a Markdown link on that line — which is how a URL token
    matches the footer wrapping it. A link's *label* never counts, however
    exactly it reads: a matching label over an arbitrary destination must not
    silence a thread. Configure a URL token to recognise a linked footer.
    Markers mentioned in prose do not count either.
    """
    line = ((body or "").strip().splitlines() or [""])[-1].strip().strip("_*")
    bare = re.sub(r" \(\w[\w.-]*/\w[\w.:+-]*\)$", "", line).strip("_*")
    targets = FOOTER_LINK.findall(line)
    return any(marker in (line, bare) or any(marker in target for target in targets)
               for marker in setup.get("AGENT_FOOTERS", []) if marker)


def in_window(written, setup, edited=None):
    """Whether `written`, a GitHub timestamp, falls from TEAM_FROM to
    TEAM_UNTIL, both ISO 8601 with their offset, and `edited`, when given, no
    later. A missing or blank bound is no window at all, so TEAM is read only
    while config.env dates it. The window is when the comment was written,
    not when the sweep runs: a request left unanswered at the end still
    reaches USER, while a text changed after the end is not a request."""
    bounds = [setup.get("TEAM_FROM"), setup.get("TEAM_UNTIL")]
    if not all(bounds):
        return False
    start, end = (datetime.datetime.fromisoformat(bound) for bound in bounds)
    first, last = (datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                   for stamp in (written, edited or written))
    return start <= first and last <= end


def on_team(login, setup):
    """Whether `login` is on TEAM, which GitHub's logins are whatever the case."""
    return login.casefold() in {
        member.casefold() for member in setup.get("TEAM", [])}


def now():
    """The time a sweep runs, a function so that the tests can fix it."""
    return datetime.datetime.now(datetime.timezone.utc)


def assistants(setup):
    """The logins OTHERS lists for an assistant, one whose own login is
    empty: `<Name>:<Slack ID>:,<agent login>...`."""
    return {login.casefold() for entry in setup.get("OTHERS", "").split()
            for logins in [entry.split(":", 2)[-1].split(",")]
            if len(entry.split(":", 2)) == 3 and not logins[0]
            for login in logins[1:] if login}


def caveat(login, setup):
    """What a team line must say beside who wrote it: that an assistant asks
    for reversible follow-ups only, and that after TEAM_UNTIL a request is
    reported to USER rather than acted on. Nothing for USER."""
    if login == setup["USER"]:
        return ""
    note = (" (assistant: reversible follow-ups only)"
            if login.casefold() in assistants(setup) else "")
    if now() > datetime.datetime.fromisoformat(setup["TEAM_UNTIL"]):
        note += " (after TEAM_UNTIL: report to USER, do not act)"
    return note


def agents(post, setup):
    """Whether AGENT wrote `post`: from its own account, or from USER's with a
    configured footer."""
    login = post["user"]["login"]
    return login == setup["AGENT"] or (
        login == setup["USER"] and agent_footer(post["body"], setup))


def requester(comment, setup, ours=False, scope=True):
    """Who asked, when `comment` is an instruction this sweep reports: USER
    unless the footer marks the post an agent's, a TEAM login written inside
    the window on an item of ours, right after AGENT (both `ours`) or tagging
    AGENT, and only on an open item of WORK_REPOS (`scope`), `None` for
    anyone else. A TEAM login's footer does not matter: an
    assistant on the list posts with one. An issue with no description has a
    `None` body."""
    login, body = comment["user"]["login"], comment["body"] or ""
    if login == setup["USER"]:
        return None if agent_footer(body, setup) else login
    if not scope or not on_team(login, setup):
        return None
    tag = rf"(?<![\w-])@{re.escape(setup['AGENT'])}(?![\w-])"
    if (ours or re.search(tag, body, re.IGNORECASE)) and in_window(
            comment["created_at"], setup, comment.get("updated_at")):
        return login
    return None


def answered(comment, setup, ours=False, scope=True):
    """Whether this is anything but a request still waiting: see
    `requester`."""
    return requester(comment, setup, ours, scope) is None


def asking(repo, kind, target, setup, since, cache, ours=False, scope=True):
    """The 👀 flag when `target` is a question of USER's still waiting on us,
    `None` when it is not: either somebody answered it, or the pipeline reacted
    👀 to say it is in hand and `since` puts it before the window. Unanswered is
    a condition rather than an event, so the window never hides one on its own —
    a sweep with no `--since` reports every last question, and a 👀 is what
    quiets an old one."""
    if answered(target, setup, ours, scope):
        return None
    flag = seen(repo, kind, target, setup, cache)
    return None if flag and target["created_at"] < since else flag


def memory(repo):
    """MEMORY_REPO holds one open day PR, a PR titled with its date, checked
    whatever the window since it is an invariant rather than a delta. The turn
    that opens a new day's PR merges the previous one first, so two day PRs
    open at once is a turn that skipped the merge, and two under one title is
    a day written twice: both are findings of ours. Every open PR is printed,
    the `OTHERS/` ones included, and the open day PR is named as the one to
    push today's turn to, or to merge before opening today's."""
    open_prs = get(repo, "pulls?state=open")
    print(f"{repo}: {len(open_prs)} open PR(s)"
          + "".join("\n  " + pr["html_url"] for pr in open_prs), file=sys.stderr)
    days = {}
    for pull in open_prs:
        if DAY.match(pull["title"]):
            days.setdefault(pull["title"], []).append(pull)
    for title, pulls in sorted(days.items()):
        for pull in pulls:
            print(f"{repo}: day PR {title!r} on {pull['head']['ref']!r}: push"
                  " today's turn there if it is today's, else merge it before"
                  " opening today's from main", file=sys.stderr)
    findings = [f"{repo}: {len(pulls)} open PRs titled {title!r}, one a day is"
                " the rule — push to one and close the rest: "
                + ", ".join(pull["html_url"] for pull in pulls)
                for title, pulls in days.items() if len(pulls) > 1]
    if len(days) > 1:
        findings.append(f"{repo}: {sum(map(len, days.values()))} day PRs open, "
                        + ", ".join(sorted(days)) + " — close the duplicates"
                        " of a title first, then merge all but the newest,"
                        " oldest first")
    return findings


def authors(commit):
    """A listed commit's author, as GitHub's login and as the name git has."""
    return ((commit["author"] or {}).get("login"),
            commit["commit"]["author"]["name"])


def pushed(repo, setup, since):
    """What reached MEMORY_REPO's default branch inside the window outside the
    rules: a commit pushed with no pull request, and a commit authored by
    neither AGENT nor USER. The branch is walked along first parents, so a
    merge counts from the day it lands and brings its pull request's commits,
    which were written before it. Without a window there is no delta."""
    if not since:
        return []
    listing = get(repo, f"commits?since={since}")
    reached = {commit["sha"]: commit for commit in listing}
    findings, sha = [], listing[0]["sha"] if listing else None
    while sha in reached:
        commit = reached[sha]
        pulls = get(repo, f"commits/{sha}/pulls")
        if not pulls and setup["USER"] not in authors(commit):
            findings.append(f"{repo}: commit {sha[:7]} is on the default branch"
                            f" with no pull request: {commit['html_url']}")
        carried = [commit] + [
            brought for pull in pulls
            for brought in get(repo, f"pulls/{pull['number']}/commits")]
        findings += [
            f"{repo}: commit {brought['sha'][:7]} on the default branch is"
            f" authored by {brought['commit']['author']['name']}, not"
            f" {setup['AGENT']}: {brought['html_url']}"
            for brought in carried
            if {setup["AGENT"], setup["USER"]}.isdisjoint(authors(brought))]
        sha = commit["parents"][0]["sha"] if commit["parents"] else None
    return findings


def item(repo, number, setup, since, cache):
    """What is found on one PR or issue, in two lists: USER's APPROVE_EMOJI on
    the body or on any comment, and every thread where USER spoke last, each
    with the time USER wrote it so that `fold` can count the old ones. GitHub
    splits comments across two endpoints, review comments threaded by
    in_reply_to_id and the conversation tab flat; both are swept, and so are
    the bodies. A body USER
    wrote is the thread when nothing else was said on it, which is the shape a
    standing order arrives in; once anyone comments, that thread's last word
    answers for it and the body would only report it twice. `asking` decides
    which of the two are still waiting on us; a TEAM login's last word counts
    as USER's does, within `requester`'s limits, and so does a reply right
    after AGENT's, which is how a teammate answers an ask of ours."""
    findings, waiting, threads = [], [], {}
    body = get(repo, f"issues/{number}")
    scope = (repo in setup.get("WORK_REPOS", [])
             and body.get("state", "open") == "open")
    ours = (body["user"]["login"] == setup["AGENT"]
            or number in setup.get("ADOPTED_PRS", {}).get(repo, []))
    kind = f"issues/{number}/reactions"
    for login in approvers(repo, kind, body, setup, cache, ours, scope):
        findings.append(
            f"#{number} {setup['APPROVE_EMOJI']} from {login} on the"
            f" body: {body['html_url']}" + caveat(login, setup)
            + seen(repo, kind, body, setup, cache))
    comments = [(comment, comment.get("in_reply_to_id", comment["id"]), "pulls")
                for comment in review_comments(repo, number, body)]
    comments += [(comment, number, "issues")
                 for comment in get(repo, f"issues/{number}/comments")]
    for comment, thread, endpoint in comments:
        threads.setdefault((endpoint, thread), []).append(comment)
        kind = f"{endpoint}/comments/{comment['id']}/reactions"
        for login in approvers(repo, kind, comment, setup, cache, ours, scope):
            findings.append(
                f"#{number} {setup['APPROVE_EMOJI']} from {login}:"
                f" {comment['html_url']}" + caveat(login, setup)
                + seen(repo, kind, comment, setup, cache))
    for (endpoint, _), thread in threads.items():
        asked = thread[-1]  # both endpoints list oldest first
        before = thread[-2] if len(thread) > 1 else body
        near = ours or agents(before, setup)
        kind = f"{endpoint}/comments/{asked['id']}/reactions"
        flag = asking(repo, kind, asked, setup, since, cache, near, scope)
        if flag is not None:
            who = requester(asked, setup, near, scope)
            waiting.append((asked["created_at"], (
                f"#{number} unanswered {who} comment of"
                f" {asked['created_at'][:10]}: {asked['html_url']}"
                + caveat(who, setup) + flag)))
    kind = f"issues/{number}/reactions"
    flag = None if threads else asking(
        repo, kind, body, setup, since, cache, ours, scope)
    if flag is not None:
        who = requester(body, setup, ours, scope)
        waiting.append((body["created_at"], (
            f"#{number} unanswered {who}"
            f" {'pull request' if 'pull_request' in body else 'issue'} of"
            f" {body['created_at'][:10]}: {body['html_url']}"
            + caveat(who, setup) + flag)))
    return findings, waiting


def fold(repo, waiting, since):
    """The unanswered lines of a sweep, those USER wrote before the window as
    one count with the newest of their dates. An old question that never got a
    👀 is printed by every sweep, and a new one landing on an old item would be
    one more undated line among them; the count and its date move when one
    does. `waiting` pairs the time USER wrote with the line. Without a window
    nothing is older than it, so every line prints."""
    older = sorted(written for written, _ in waiting if written < since)
    return [line for written, line in waiting if written >= since] + ([
        f"{repo}: {len(older)} older unanswered, newest {older[-1][:10]} —"
        " run with no --since to list them"] if older else [])


def unsigned(repo, setup):
    """AGENT's commits on an open pull request that GitHub does not read as
    verified, with GitHub's reason. A signature is checked by GitHub alone,
    after the push, so an unsigned commit looks like any other from the clone
    that made it."""
    return [
        f"{repo}#{pull['number']}: commit {commit['sha'][:7]} of"
        f" {setup['AGENT']}'s reads {commit['commit']['verification']['reason']}"
        f" on GitHub, not verified: {commit['html_url']}"
        for pull in get(repo, "pulls?state=open")
        for commit in get(repo, f"pulls/{pull['number']}/commits")
        if not commit["commit"]["verification"]["verified"]
        and setup["AGENT"] in authors(commit)]


def notes(have, want):
    """The two ways `WORK/` and the live open items disagree: an item nobody
    wrote a note for, and a note whose item is merged or closed. Pure, because
    it is the whole rule — the board's queue drifted for a week precisely
    because no test could be written against a paragraph of prose."""
    return sorted(want - have), sorted(have - want)


def stale(read, updated):
    """The notes whose item moved after the note was last read, by whole days:
    a note read on the morning its head is pushed to is current, one carrying
    last week's date over a head that moved yesterday is not. `read` maps a
    number to the date its note states, `updated` to the item's `updated_at`.
    A note with no readable date is stale by construction — it cannot say when
    it was true."""
    return sorted(number for number, day in read.items()
                  if number in updated
                  and (day is None or day < updated[number][:10]))


READ = re.compile(r"\bread (\d{4}-\d{2}-\d{2})")


CITE = re.compile(r"([\w./-]*)#(\d+)")


def cited(texts, repo=None, bare=True):
    """Every `#<number>` an existing note mentions, bare or qualified by the
    note's own `repo`, as `discopy#803` or `discopy/discopy#803`. Forming a
    view on one item pulls in what it references, which is how an issue earns
    a note without a human deciding it has: a note that says a head waits on a
    ruling names the issue, and that issue is then in play. A number
    qualified by another repository, `desire#162`, `rel-int/optyx#16` or
    `other/discopy#803`, is that repository's item; a slash alone is a list,
    `#21/#23`. With `bare` false, another WORK_REPO shares the name, so only
    `#<number>` and `owner/name#<number>` are the note's own."""
    own = {"", repo} | ({repo.split("/")[-1]} if bare else set()) if repo else {""}
    return {int(number) for text in texts
            for prefix, number in CITE.findall(text)
            if prefix.strip("/") in own}


def required(repo, items, texts, setup):
    """The open items that must carry a note: our own pull requests — AGENT
    opened it or ADOPTED_PRS lists it — and every open item an existing note
    cites. Someone else's pull request earns a note by colliding with ours or
    by an agent working on it, never by merely being open."""
    adopted = setup.get("ADOPTED_PRS", {}).get(repo, [])
    ours = {item["number"] for item in items if "pull_request" in item and (
        item["user"]["login"] == setup["AGENT"] or item["number"] in adopted)}
    name = repo.split("/")[-1]
    bare = [r.split("/")[-1] for r in setup.get("WORK_REPOS", [])].count(name) <= 1
    return ours | (cited(texts, repo, bare) & {item["number"] for item in items})


def memory_clone():
    """Where MEMORY_REPO is checked out: the directory holding the `config.env`
    we are configured by, since that file lives at its root — normally the
    clone this script is in. `None` when it carries no `WORK/`, so a sweep run
    against a memory repo that has no notes yet still sweeps, cannot check
    them, and says so rather than reporting every item as missing one."""
    root = find_config().parent
    return root if (root / "WORK").is_dir() else None


def checked_out(root):
    """The branch `root` is on, "" on a detached HEAD, `None` when `root` is
    not a git checkout. A `git` that cannot be run raises, so a checkout
    nobody could read is an incomplete sweep and never one with no branch."""
    if not (root / ".git").exists():
        return None
    return subprocess.run(
        ["git", "-C", str(root), "symbolic-ref", "--short", "-q", "HEAD"],
        capture_output=True, text=True, timeout=10).stdout.strip()


def on_day_branch(root, setup):
    """Raise `WrongBranch` when MEMORY_REPO has an open day PR and `root` is on
    another branch. `WORK/` is read from the checkout, and a day's notes are on
    its day PR's branch until the next day opens: read from `main`, every note
    written today is missing and every note deleted today has outlived its
    item."""
    branches = sorted(
        pull["head"]["ref"]
        for pull in get(setup["MEMORY_REPO"], "pulls?state=open")
        if DAY.match(pull["title"]))
    here = checked_out(root)
    if branches and here is not None and here not in branches:
        raise WrongBranch(
            f"WORK/ is read from {root}, on {here or 'a detached HEAD'!r},"
            f" and the day's notes are on {branches[-1]!r}: check out"
            f" {branches[-1]} first")


def uncharted(repo, setup, cache):
    """What `WORK/<owner>/<repo>/` and the repo's open items say about each other.

    A note is **required** for each of our own open pull requests and for
    every open item an existing note cites — forming a view on one item is
    what pulls in what it references. Every other open item is printed as
    context and does not make the sweep dirty: a note that only restated
    GitHub would be a copy of it, and copies go stale.

    Three findings: an item with no note, a note whose item is closed, and a
    note older than the item it describes."""
    if repo not in setup["WORK_REPOS"]:
        return []  # the rule binds where the work happens
    root = memory_clone()
    if root is None:
        print(f"{repo}: MEMORY_REPO carries no WORK/, notes unchecked",
              file=sys.stderr)
        return []
    on_day_branch(root, setup)
    directory = root / "WORK" / repo
    files = {int(note.stem): note for note in directory.glob("*.md")
             if note.stem.isdigit()} if directory.is_dir() else {}
    texts = {number: note.read_text() for number, note in files.items()}
    read = {number: (READ.search(text).group(1) if READ.search(text) else None)
            for number, text in texts.items()}
    items = get(repo, "issues?state=open")
    updated = {item["number"]: item["updated_at"] for item in items}
    want = required(repo, items, texts.values(), setup)
    unread = sorted(set(updated) - want - set(files))
    if unread:
        print(f"{repo}: {len(unread)} open item(s) nobody has a note on, none"
              " of them ours or cited by one: "
              + ", ".join(f"#{number}" for number in unread), file=sys.stderr)
    missing, _ = notes(set(files), want)
    _, orphan = notes(set(files), set(updated))  # open at all, not required
    link = f"https://github.com/{repo}/issues/"
    return [f"{repo}#{number} has no WORK/{repo}/{number}.md, so nothing says"
            f" where it stands: {link}{number}" for number in missing
            ] + [f"{repo}: WORK/{repo}/{number}.md outlived its item, which is"
                 f" closed — delete it: {link}{number}" for number in orphan
            ] + [f"{repo}: WORK/{repo}/{number}.md was read {read[number]} and"
                 f" {number} moved since, so it may be stale: {link}{number}"
                 for number in stale(read, updated)]


def sweep(repo, numbers, since, setup):
    """One line per finding, empty when the sweep is clean."""
    cache, findings, waiting, whole = {}, [], [], not numbers
    if repo == setup["MEMORY_REPO"] and whole:
        findings += memory(repo) + pushed(repo, setup, since)
    if whole:
        findings += uncharted(repo, setup, cache)
        if repo in (setup["MEMORY_REPO"], setup["DESIRE_REPO"]):
            findings += unsigned(repo, setup)
        findings += closed_since(repo, since)
        numbers = sorted({
            issue["number"] for issue in get(repo, "issues?state=open")})
    for number in numbers:
        found, asked = item(repo, number, setup, since, cache)
        findings += found
        waiting += asked
    return findings + fold(repo, waiting, since if whole else "")


def main(arguments):
    since = ""  # ISO 8601 UTC sorts lexicographically, so "" is the epoch
    if arguments and arguments[0] == "--since":
        _, since, *arguments = arguments
    try:
        findings = sweep(arguments[0], [int(n) for n in arguments[1:]], since,
                         config(find_config()))
    except WrongBranch as error:
        print(f"{arguments[0]}: {error}, the sweep is incomplete",
              file=sys.stderr)
        return 2
    except (OSError, http.client.HTTPException,
            subprocess.SubprocessError, ValueError) as error:
        print(f"{arguments[0]}: unreadable (GitHub or a local file), the sweep is incomplete and"
              f" says nothing about this repo: {error}", file=sys.stderr)
        return 2
    print("\n".join(findings) if findings else "clean", file=sys.stderr)
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
