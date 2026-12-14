---
name: gitlab-mr-self-review
description: Review your own GitLab MR before teammates and AI reviewers (such as Spot) do. Predict what they will flag, then walk the findings one at a time and, for each, fix it, explain it in a code comment, explain it in the MR description, reply on its thread, skip it, or follow other instructions. Also works through open review threads on your own MR, from bots or people. Verify each claim, check any suggested patch, apply it or a better fix, reply, and resolve the thread. Then rebase if needed, run the project's checks, commit, push, and update the description. Use this whenever the user wants to self-review, pre-review, harden, or "get ahead of reviewers" on their own MR, or asks to handle, answer, or address comments on their MR. This includes "review my MR 123", "there are new comments on my MR", or "Kent left a comment, take a look". Uses GITLAB_TOKEN, or the GitLab MCP server when the token is missing or expired.
---

# GitLab MR Self-Review

This is the author's side of `gitlab-mr-review`. The goal is fewer review round
trips. Each finding a reviewer would raise gets one of two outcomes:

- **Fixed.**
- **Answered** where that reviewer looks first: a code comment, the MR
  description, or a reply on the thread.

A reviewer who sees the reason next to the code does not open a thread. An AI
reviewer that reads the description raises fewer false findings.

## When this applies

- `gitlab-mr-fetch` finds that the MR author is the signed-in user (token user,
  or the MCP's `get_user` with `me: true`).
  `gitlab-mr-review` hands off to this skill then.
- The user says the MR is theirs.
- The user asks to respond to comments on their MR. The loop below is the same.
  The findings come from the open threads.

## Phase 1: Fetch

Run `gitlab-mr-fetch`, including its **author-side extras**:

- unresolved discussions with their full bodies
- merge status
- the latest pipeline and its failed jobs
- the state of the local checkout

Report these before anything else:

- **Local checkout:** is the checkout on the source branch? Does `HEAD` equal
  `head_sha`? Are there uncommitted changes, and whose are they?
- **Target branch:** did it move? Does GitLab report conflicts
  (`detailed_merge_status`, `has_conflicts`)?
- **Pipeline:** which jobs failed? Read the tail of each failed job's log.

## Phase 2: Orient

Follow `gitlab-mr-review` Phase 2: header, what the change does, and what you
verified in the repo. Then rank the list by **what a reviewer is likely to
comment on**, not only by risk. Stop for questions.

The user can answer the whole list at once, for example "1: explain in the
description, 2: fix, 3: not a concern because…". Take that as the decisions,
and go to Phase 4 only for items the user left open. Otherwise start the loop.

## Phase 3: Build the finding list

The list has two sources, merged into one ranked list.

**A. Open threads.** Each unresolved discussion is one finding. Read the code
it points at and the code that calls it. Decide whether the finding is
**real**, **not real**, or **partly real**. If the reviewer suggests a patch,
check that patch on its own terms:

- Is it correct?
- What else does it change? For example, ordering, or a timer that no longer
  runs.
- Does it compile against the current code? The branch may have moved since
  the comment.
- Is there a smaller or more general fix?

Applying a correct patch as written is the normal outcome. Credit the reviewer.

**B. Predicted findings.** Read the diff the way the reviewers will. These
questions catch what human and AI reviewers usually raise:

- **Claims:** is each claim in the diff, the comments, and the description
  true? This includes API names, test counts, and "same as X" statements. AI
  reviewers often claim an API does not exist. Confirm against the locked
  dependency version, so the reply can cite it.
- **Failure paths:** does each error or fallback path keep the metrics, logs,
  and state that the success path keeps?
- **Retries and backoff:** does every automatic path honor the same backoff?
  Look in particular at paths that reset state, such as a resync, a restart,
  or a refusal.
- **Queues and data:** is any queue unbounded? What is lost when a queue is
  full? Is that loss already accepted elsewhere?
- **Measurement:** does a signal count work in progress, for example a batch
  in flight or an item not yet reclaimed? Compare each threshold with the
  sampling interval and the size of one unit of work.
- **Defaults and rollout:** does the change turn a feature on by default? Is
  there a remote off switch? How many devices or users does it reach?
- **Contracts:** were metrics, config keys, or APIs removed or renamed? Who
  consumed them?
- **Shared code:** does the change alter behavior for other products that use
  the same crate or library?
- **Stale text:** do docs or comments, in this file or in others, still
  describe the old behavior? Grep for the old wording.
- **Duplication:** are there copied literals or blocks that want one
  constructor or helper?
- **Tests:** are new branches, error paths, and named edge cases covered?
- **Target branch:** do recent commits on the target touch the same files?
  Text can merge cleanly while the meaning conflicts, for example a new field,
  parameter, or mode that the change must respect.
- **Hygiene:** is there lockfile or submodule drift? Are there formatter or
  lint issues that the pipeline checks, including docs formatters? Did any
  pipeline job fail?

Each predicted finding cites `file:line` evidence from the repository, not from
the diff alone. Drop findings you cannot support with evidence. A speculative
finding costs the user a decision and gains nothing.

## Phase 4: Walk the findings one at a time

Present each finding in this format:

```
--- Finding N of ~M ---   [predicted | Spot thread | <reviewer> thread]
File: <path>:<line>        (thread <short discussion id>, if any)
Concern: <one sentence: what a reviewer says, or what the reviewer said>
Verdict: real | not real | partly — <evidence, file:line>
Recommended: <action> — <why, one line>

<draft: the fix plan or patch, the code comment, the description bullet, or the reply>

[fix] [explain-code] [explain-mr] [reply] [skip] — or tell me what to do instead
```

Wait for the answer. A question gets an answer, then the same finding again.

| Answer | What to do |
|---|---|
| `fix` | Edit the working tree now. Fix the root cause, and include the affected tests, docs, and callers. Draft the thread reply ("Fixed in `<sha>`: …") and post it after the push. Run checks once in Phase 5, unless one quick check is needed to settle the fix. |
| `explain-code` | Add a comment at the site that explains why the code stays as it is. Follow the repo's comment conventions. |
| `explain-mr` | Add a bullet to the description's `## Known limitations / out of scope` section. Create the section if it is missing. |
| `reply` | Thread findings only. Post an evidence-based reply: refute with `file:line`, or acknowledge and name the follow-up. Then apply the resolve policy. |
| `skip` | Record it and move on. |
| anything else | Follow the instruction. Show the result, and present the finding again if it is not settled. |

**Where an explanation belongs.** A code comment holds facts that stay true as
long as the code does: why the code is this way, and its invariants. The
description holds facts about this change at this time: the rollout stage,
other MRs, and data that is true only today, such as "no dashboard uses the old
metric". A thread reply answers one finding. Facts in the wrong place either go
stale in the code or are lost in a closed MR.

**Resolve policy.** Resolve a thread after you reply when the finding is fixed
or is clearly not real. On a human's thread where the reply is a judgment call,
leave the thread open unless the user says to resolve it.

Keep a ledger of each finding, its action, and its artifacts: the files
touched, the replies to post, and the description bullets.

## Phase 5: Apply

Do these in order.

1. **Rebase**, when the target branch moved and there are conflicts, or when
   the user asks.
   - Fetch the target, then list its new commits that touch the MR's files.
     Read them before you resolve anything. The resolution must keep the
     intent of both sides.
   - After each resolved conflict, re-check the area around it. A new field or
     parameter from the target can need wiring the conflict did not show, for
     example new struct initializers in tests.
   - `git rebase --continue` can fail with "You must edit all merge conflicts"
     when no conflict remains. That means there are unstaged changes, often a
     lockfile that a background build or the IDE rewrote. Save that file
     outside the repo, restore it, and continue.
   - After the rebase, run `git submodule update <path>` for each clean
     submodule that `git submodule status` marks with `+`. Leave the
     submodules that the repo says to ignore.
2. **Check**, once, after the last edit:
   - the pipeline's own pre-merge checks. If AGENTS.md names one script that
     runs them all (in camera-build, `scripts/check-mr.sh`: both code checks,
     docs, and the Jira check), run that script. Otherwise run each check job
     from the CI config: the jobs in the stage before the build, with the
     versions and config that CI uses.
   - the tests of the changed packages and of their callers
   - If a check fails, fix the cause and run the checks again. A job that
     failed in the pipeline is not fixed until the same check passes here.
3. **Commit** one logical change per commit.
   - Commit only lines from this session. Leave out submodule pointers and
     other people's work.
   - Credit a reviewer by their real name. Look it up with
     `GET /users?username=<username>` (MCP mode: `get_user` with `username`).
     Do not guess the name from the username.
4. **Push.** Ask first, unless the user already said to push in this session.
   Use `--force-with-lease` after a rebase.
5. **Post**, using `gitlab-mr-comment`:
   - the thread replies, with the commit SHA of each fix
   - resolve the threads according to the policy above
   - update the description: the Known limitations bullets, and numbers that
     changed, such as test counts
6. **Confirm** that `detailed_merge_status` shows no conflict and that a new
   pipeline started.

## Summary

End with a table:

| # | Finding | Source | Action | Where |
|---|---|---|---|---|

Then list the commits pushed, the checks run and their results, and what is
still unverified, for example tests that need a device or a bench.
