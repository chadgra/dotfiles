---
name: gitlab-mr-review
description: Interactively review someone else's GitLab MR with AI assistance. Fetches the MR, summarizes the change and answers questions about it, points out what deserves a manual read, then walks through issues one at a time — you decide post/skip/edit for each. Posts approved inline comments directly to GitLab via the API. Trigger with "review MR <number>", "help me review MR <number>", or "look at MR <number>". When the MR is the user's own, hand off to gitlab-mr-self-review instead. Works on gitlab.com. Uses GITLAB_TOKEN, or the GitLab MCP server when the token is missing or expired.
---

# GitLab MR Review

Orchestrates a full interactive MR review: fetch → orient → analyze → post.

## How to invoke

Say something like:
- "Review MR 1234"
- "Help me review MR 42"
- "Let's look at MR 99 in myorg/myrepo"

You can optionally provide a project path if you're not in the repo's directory:
- "Review MR 12 in vivint/camera-build"

## Before starting: pick the mode

Run the mode check in `gitlab-mr-fetch` ("Auth and project setup"). A missing,
expired, or revoked token is not a stop: the review runs in MCP mode, and
`gitlab-mr-fetch` and `gitlab-mr-comment` use their MCP fallback sections. Tell
the user once that the token failed, so they can renew it.

## Phase 1: Fetch

Invoke the `gitlab-mr-fetch` skill with the MR IID (and optional project path if provided).

This builds the context block: MR metadata, diff, full file contents, SHAs (base/head/start), and existing inline comments. All subsequent phases depend on this context staying in the conversation.

If the fetch reports that the MR author is the token user, this is the user's
own MR. Say so and switch to `gitlab-mr-self-review`. Its findings end in
fixes, code comments, description notes, and thread replies. Posting reviewer
comments on your own MR does not apply there. Stay in this skill only if the
user asks for a reviewer-style pass anyway.

## Phase 2: Orient

Do not go straight into the issue loop. Before any findings, give the user a
read on the change and let them drive the conversation. Present, in this order:

1. **Header block** — title, author, source → target branch, state/draft, base
   and head SHAs, commit count, file count, and total +/-.
2. **What it does** — a few short paragraphs, grouped by the independent
   changes in the MR rather than by file. Name the key symbols and files.
3. **Verified against the repo** — the claims you checked and found true. Read
   the surrounding code, not just the diff: follow the functions the change
   calls, find the other callers, and check any cross-language twin the MR
   claims to mirror. Cite file and line.
4. **Worth your eyes, ranked** — a numbered list, highest risk first, of what
   benefits from a human read. Each entry: file and line, what the concern is,
   and what specifically the user is better placed to judge than you are.
   Blast radius the repo can't show you (other consumers, other products,
   deployed devices) belongs at the top; cosmetic and doc inconsistencies at
   the bottom.

Then stop and invite questions. Stay in this phase for as long as the user
wants — answer from the repo, pull more context, check claims, re-read files.
**Never advance to Phase 3 on your own.** The user moves on explicitly
("let's do the review flow", "start posting", "move on to the normal flow").

## Phase 3: Analyze

Once the user asks to move on, invoke `gitlab-mr-analyze`.

This walks through findings one at a time. You respond with `post`, `skip`, or `edit` for each. On `post` or `edit`, Phase 4 fires automatically.

The Phase 2 list is the starting point, not the final list: an MR often changes
between orientation and analysis, so re-fetch first (see `gitlab-mr-analyze`)
and drop any finding the author has already fixed or already answered inline.

## Phase 4: Comment (automatic per approved comment)

The analyze phase invokes `gitlab-mr-comment` for each approved finding — you don't need to trigger this manually during a normal review.

You can also invoke `gitlab-mr-comment` directly at any time if you want to post a comment outside the review flow:
> "Post an inline comment on src/foo.rs line 42 saying 'This needs error handling'"

## Full flow

```
1. gitlab-mr-fetch  → builds context (metadata, diff, SHAs, existing comments)
2. orient           → summary + Q&A + ranked manual-review list
                      stays here until the user says to move on
3. gitlab-mr-analyze → re-fetch (the MR may have moved), then issue loop:
     for each finding:
       present issue → wait → post/skip/edit
       on post/edit → gitlab-mr-comment → confirm → next issue
4. summary + optional overall verdict (approve / request changes / comment-only)
```

## Tips

- You can ask questions about any issue before deciding — just ask and the issue will be re-presented after the answer
- `skip` is always safe if you're uncertain — you can review the diff yourself after
- If a comment fails to post, you'll be offered retry or skip — the review continues regardless
- Orientation is not a summary you skim past — ask about anything in it, including "is that actually true?", and the claim gets re-checked against the repo
- A long-running review is normal: if you come back later, say so and the MR is re-fetched before the issue loop starts
- Run from inside the repo directory for automatic project path detection; use "in org/repo" to override
