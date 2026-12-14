---
name: gitlab-mr-comment
description: Write to a GitLab MR through the REST API with curl. Posts an inline diff comment on a file and line (glab cannot), replies to an existing thread, resolves or reopens a thread, posts a general MR comment, and updates the MR description without touching bot-managed blocks. Use this whenever a review flow needs to post to GitLab, including gitlab-mr-analyze's post/edit and gitlab-mr-self-review's replies and description notes. Needs a working GITLAB_TOKEN, project path, and MR IID; an inline comment also needs base, head, and start SHAs, the file path, and the line number. Without a working token, posts the same things through the GitLab MCP server, which needs no SHAs.
---

# GitLab MR Inline Comment

Post a single inline diff comment on a GitLab MR using the REST API.

## Why curl, not glab

`glab` cannot post positional (inline) comments — it only supports general MR comments. The GitLab API requires a `position` object with SHAs and line info for inline placement. Always use curl for this.

## Auth setup

Use the mode that `gitlab-mr-fetch` picked. Called on its own, run the mode
check from `gitlab-mr-fetch` ("Auth and project setup"). In **MCP mode**, skip
the curl sections below and use [MCP fallback](#mcp-fallback). A curl call that
returns 401 also switches to MCP mode for the rest of the session.

## Get project path

```bash
REMOTE_URL=$(git remote get-url origin)
# Handles both SSH (git@gitlab.com:org/repo.git) and HTTPS (https://gitlab.com/org/repo.git)
PROJECT_PATH=$(echo "$REMOTE_URL" \
  | sed 's|.*gitlab\.com[:/]||' \
  | sed 's|\.git$||')
# URL-encode the slash: org/repo → org%2Frepo
PROJECT_PATH_ENCODED=$(echo "$PROJECT_PATH" | sed 's|/|%2F|g')
```

## Determine line side

- Line was **added or unchanged** in the new version → use `new_path` + `new_line`
- Line was **deleted** (only exists in old version) → use `old_path` + `old_line`
- When in doubt about a context line, prefer `new_path` + `new_line`

## Required values

Before posting, you need these values — all come from the MR context (fetched via `gitlab-mr-fetch` or the GitLab API):

```bash
BASE_SHA    # diff_refs.base_sha from the MR object
HEAD_SHA    # diff_refs.head_sha from the MR object
START_SHA   # diff_refs.start_sha from the MR object — do NOT guess or reuse base_sha
MR_IID      # The MR number shown in the URL (not the internal numeric id)
FILE_PATH   # Exactly as it appears in the diff (e.g., src/foo/bar.rs)
LINE_NUMBER # Line number in the rendered diff (integer, no quotes)
COMMENT_BODY # The comment text — see escaping note below
```

If any of these are missing, fetch the MR first.

## Post the comment

### New/context line (most common)

```bash
PAYLOAD=$(jq -n \
  --arg body "$COMMENT_BODY" \
  --arg base "$BASE_SHA" \
  --arg head "$HEAD_SHA" \
  --arg start "$START_SHA" \
  --arg path "$FILE_PATH" \
  --argjson line "$LINE_NUMBER" \
  '{body: $body, position: {base_sha: $base, head_sha: $head, start_sha: $start, position_type: "text", new_path: $path, new_line: $line}}')

RESPONSE=$(curl --silent --request POST \
  --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" \
  --header "Content-Type: application/json" \
  --data "$PAYLOAD" \
  "https://gitlab.com/api/v4/projects/${PROJECT_PATH_ENCODED}/merge_requests/${MR_IID}/discussions")
```

### Deleted line (old side only)

```bash
PAYLOAD=$(jq -n \
  --arg body "$COMMENT_BODY" \
  --arg base "$BASE_SHA" \
  --arg head "$HEAD_SHA" \
  --arg start "$START_SHA" \
  --arg path "$FILE_PATH" \
  --argjson line "$LINE_NUMBER" \
  '{body: $body, position: {base_sha: $base, head_sha: $head, start_sha: $start, position_type: "text", old_path: $path, old_line: $line}}')

RESPONSE=$(curl --silent --request POST \
  --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" \
  --header "Content-Type: application/json" \
  --data "$PAYLOAD" \
  "https://gitlab.com/api/v4/projects/${PROJECT_PATH_ENCODED}/merge_requests/${MR_IID}/discussions")
```

Note: `jq` is required for safe JSON construction. If unavailable, install with `sudo apt install jq` or `brew install jq`.

## Handle the response

Parse the curl output (it returns JSON):

**Success** — response contains `"id"` and `"notes"`. Extract the note ID and build the URL:
```bash
NOTE_ID=$(echo "$RESPONSE" | jq -r '.notes[0].id')
echo "✓ Comment posted: https://gitlab.com/${PROJECT_PATH}/-/merge_requests/${MR_IID}#note_${NOTE_ID}"
```

**Failure** — response contains `"message"`. Show the error clearly:
```
✗ Failed to post comment: <message value>
```

Common failures and fixes:
| Error | Cause | Fix |
|---|---|---|
| `invalid line_range` | Line number doesn't exist in diff | Check the diff — use the exact line number shown |
| `Note {:base_sha=>...} is invalid` | SHA mismatch | Re-fetch the MR to get current SHAs |
| `401 Unauthorized` / `invalid_token` | Bad, missing, or expired token | Switch to MCP mode and post the same comment there |
| `404 Not Found` | Wrong project path or MR IID | Verify with `git remote get-url origin` and MR number |

If posting fails, offer the user two choices:
1. Retry with corrected info (ask what to change)
2. Skip this comment and continue the review

## Reply to an existing thread

A reply goes into the thread's discussion, so it needs no position or SHAs.
`DISCUSSION_ID` is the `id` of the discussion, from
`GET .../merge_requests/${MR_IID}/discussions`. It is not a note id.

```bash
curl --silent --request POST \
  --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" --header "Content-Type: application/json" \
  --data "$(jq -n --arg body "$REPLY_BODY" '{body: $body}')" \
  "https://gitlab.com/api/v4/projects/${PROJECT_PATH_ENCODED}/merge_requests/${MR_IID}/discussions/${DISCUSSION_ID}/notes"
```

## Resolve or reopen a thread

```bash
curl --silent --request PUT \
  --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" --header "Content-Type: application/json" \
  --data '{"resolved": true}' \
  "https://gitlab.com/api/v4/projects/${PROJECT_PATH_ENCODED}/merge_requests/${MR_IID}/discussions/${DISCUSSION_ID}"
```

Use `false` to reopen a thread. Only resolvable threads (diff threads, and
general threads that have replies) accept the call.

## General MR comment (not on a line)

```bash
curl --silent --request POST \
  --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" --header "Content-Type: application/json" \
  --data "$(jq -n --arg body "$COMMENT_BODY" '{body: $body}')" \
  "https://gitlab.com/api/v4/projects/${PROJECT_PATH_ENCODED}/merge_requests/${MR_IID}/notes"
```

## Update the MR description

Bots keep their own blocks in the description, for example
`<!-- spot:start -->…<!-- spot:end -->` and
`<!-- rootfs-report:…:start -->…:end -->`. They rewrite those blocks on every
push. Edit only the author's part of the description:

1. Fetch the description again just before the edit. A bot may have updated
   it since you last read it.
2. Insert or replace text **before** the first `<!-- …:start -->` marker.
   Never change anything between a pair of markers.
3. PUT the whole description back, then read it to confirm the change.

```bash
DESC=$(curl --silent --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" \
  "https://gitlab.com/api/v4/projects/${PROJECT_PATH_ENCODED}/merge_requests/${MR_IID}" | jq -r .description)
# ... build NEW_DESC from DESC (for example in python), changing only the author's part ...
curl --silent --request PUT \
  --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" --header "Content-Type: application/json" \
  --data "$(jq -n --arg d "$NEW_DESC" '{description: $d}')" \
  "https://gitlab.com/api/v4/projects/${PROJECT_PATH_ENCODED}/merge_requests/${MR_IID}" | jq -r '.description | length'
```

## MCP fallback

Use the GitLab MCP server (`vibe`). In omp the tools run as bash commands named
`mcp__vibe_<tool>`; run `<command> --help` before first use. Pass `project_id`
(the project path) and `merge_request_iid` with each call. Put the body in a
JSON file and pass it as `@file`, so that backticks and quotes need no shell
escaping. A body line that starts with `/` is rejected (quick-action guard);
reword it.

| Operation | MCP call |
|---|---|
| Inline comment, added or context line | `save_merge_request_review`, method `create_diff_note`: `old_path` and `new_path` (same value if not renamed), `new_line`, `body`. The server fills in the SHAs. |
| Inline comment, deleted line | same, with `old_line` instead of `new_line` |
| Reply to a thread | method `reply_discussion`: `discussion_id`, `body` |
| Resolve or reopen a thread | method `resolve_discussion`: `discussion_id`, `resolved: true` or `false` |
| General MR comment | method `create_note`: `body` |
| Update the description | `get_merge_request` for the current `description`, then `save_merge_request` with `merge_request_iid` and the full `description`. The bot-block rules above still apply. |

`discussion_id` accepts the bare id or `gid://gitlab/Discussion/<id>`, as
returned by `get_merge_request` with `include: [notes]` or `[discussions]`.

On success, the response holds `web_url`; show it as the confirmation. On
failure, show the error and offer retry or skip, as for curl.

```bash
cat > /tmp/note.json <<'EOF'
{"body": "Comment text with `code` and \"quotes\"."}
EOF
mcp__vibe_save_merge_request_review create_diff_note \
  --project-id "$PROJECT_PATH" --merge-request-iid "$MR_IID" \
  --old-path "$FILE_PATH" --new-path "$FILE_PATH" --new-line "$LINE_NUMBER" @/tmp/note.json
rm -f /tmp/note.json
```
