---
name: gitlab-mr-fetch
description: "Fetch all context needed to review a GitLab MR: metadata, diff, base/head/start SHAs, existing inline comments, changed file list, and whether the MR is the user's own. For an own MR it also fetches the open threads with their full bodies, the merge and conflict state, the failed pipeline jobs, and the state of the local checkout. Use this skill when starting a GitLab MR review or self-review, or when you need to understand what changed in an MR. Works on gitlab.com. Uses GITLAB_TOKEN with the REST API; falls back to the GitLab MCP server when the token is missing, expired, or revoked."
---

# GitLab MR Fetch

Collect everything needed to review a GitLab MR. This skill produces a structured context block used by the analyze and comment phases.

## Auth and project setup

Pick the mode once, at the start. Check that the token works, not only that it
is set: an expired token is still set.

```bash
if [ -n "$GITLAB_TOKEN" ] && [ "$(curl --silent --output /dev/null --write-out '%{http_code}' \
     --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" https://gitlab.com/api/v4/user)" = 200 ]; then
  echo "GitLab mode: REST"
else
  echo "GitLab mode: MCP (GITLAB_TOKEN missing, expired, or revoked)"
fi

REMOTE_URL=$(git remote get-url origin)
PROJECT_PATH=$(echo "$REMOTE_URL" \
  | sed 's|.*gitlab\.com[:/]||' \
  | sed 's|\.git$||')
PROJECT_PATH_ENCODED=$(echo "$PROJECT_PATH" | sed 's|/|%2F|g')

# MR_IID is the merge request number from the URL or user request (e.g., "MR 42" → MR_IID=42)
# Do NOT use the internal numeric 'id' field from the API — use 'iid' (the project-scoped number)
MR_IID=<number provided by user>
```

If the user provides a project path explicitly (e.g., "review MR 42 in myorg/myrepo"), use that instead of auto-detecting.

In **REST mode**, follow the steps below. In **MCP mode**, do not stop: use
[MCP fallback](#mcp-fallback) for each step, and tell the user once that the
token failed and should be renewed. Every skill that builds on this one
(`gitlab-mr-comment`, `-review`, `-analyze`, `-self-review`) uses the same mode.

## Step 1: Fetch MR metadata and SHAs

```bash
MR_JSON=$(curl --silent \
  --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" \
  "https://gitlab.com/api/v4/projects/${PROJECT_PATH_ENCODED}/merge_requests/${MR_IID}")

echo "$MR_JSON" | python3 -c "
import json,sys
mr = json.load(sys.stdin)
print('Title:', mr['title'])
print('Author:', mr['author']['name'])
print('Source branch:', mr['source_branch'])
print('Target branch:', mr['target_branch'])
print('State:', mr['state'])
print('Base SHA:', mr['diff_refs']['base_sha'])
print('Head SHA:', mr['diff_refs']['head_sha'])
print('Start SHA:', mr['diff_refs']['start_sha'])
print('Description:', mr.get('description','(none)')[:500])
"
```

Extract and hold in context:
- `BASE_SHA` = `mr.diff_refs.base_sha`
- `HEAD_SHA` = `mr.diff_refs.head_sha`
- `START_SHA` = `mr.diff_refs.start_sha` (use for `start_sha` in comment position — do NOT assume it equals base_sha)

## ⚠️ Token identity check

After fetching the MR, verify that the token resolves to a real user (not a project bot):

```bash
TOKEN_USER=$(curl --silent \
  --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" \
  "https://gitlab.com/api/v4/user" \
  | python3 -c "import json,sys; u=json.load(sys.stdin); print(u.get('username','unknown'), '| bot:', u.get('bot', False))")
echo "Posting comments as: $TOKEN_USER"
```

If the output shows `bot: True`, stop and warn the user:

> "⚠️ Your GITLAB_TOKEN is a project access token (bot), not a personal access token. Comments will be posted under the bot's name, not yours. To fix this: go to https://gitlab.com/-/user_settings/personal_access_tokens, create a token with `api` scope, and set it as GITLAB_TOKEN."

Ask the user if they want to continue anyway or stop to fix the token first.

### Is this the user's own MR?

Compare the token user with the MR author:

```bash
MR_AUTHOR=$(echo "$MR_JSON" | python3 -c "import json,sys; print(json.load(sys.stdin)['author']['username'])")
ME=$(curl --silent --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" "https://gitlab.com/api/v4/user" \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['username'])")
[ "$MR_AUTHOR" = "$ME" ] && echo "OWN MR: use gitlab-mr-self-review"
```

On your own MR, also run the **author-side extras** below.

## Step 2: Fetch the diff

```bash
glab mr diff "${MR_IID}" 2>/dev/null \
  || curl --silent \
       --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" \
       "https://gitlab.com/api/v4/projects/${PROJECT_PATH_ENCODED}/merge_requests/${MR_IID}/diffs" \
     | python3 -c "
import json,sys
diffs = json.load(sys.stdin)
for d in diffs:
    print(f'--- a/{d[\"old_path\"]}')
    print(f'+++ b/{d[\"new_path\"]}')
    print(d['diff'])
"
```

## Step 3: Fetch existing inline comments

Collect the set of already-commented `(file, line)` pairs so the analyze phase can skip them:

```bash
curl --silent \
  --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" \
  "https://gitlab.com/api/v4/projects/${PROJECT_PATH_ENCODED}/merge_requests/${MR_IID}/discussions" \
| python3 -c "
import json,sys
discussions = json.load(sys.stdin)
commented = set()
for d in discussions:
    for note in d.get('notes', []):
        pos = note.get('position')
        if pos:
            path = pos.get('new_path') or pos.get('old_path')
            line = pos.get('new_line') or pos.get('old_line')
            if path and line:
                commented.add(f'{path}:{line}')
                print(f'  Already commented: {path}:{line}')
if not commented:
    print('  No existing inline comments.')
"
```

## Step 4: Read full file context for changed files

Get the changed file list from the API (reusing auth from above):

```bash
CHANGED_FILES=$(curl --silent \
  --header "PRIVATE-TOKEN: ${GITLAB_TOKEN}" \
  "https://gitlab.com/api/v4/projects/${PROJECT_PATH_ENCODED}/merge_requests/${MR_IID}/diffs" \
  | python3 -c "
import json,sys
diffs = json.load(sys.stdin)
for d in diffs:
    print(d['new_path'])
")

for f in $CHANGED_FILES; do
  if [ -f "$f" ]; then
    echo "=== $f ==="
    cat "$f"
    echo ""
  else
    echo "=== $f (not in local checkout — using diff only) ==="
  fi
done
```

Note: for very large files, use judgment about whether to include full content or just the diff. Full content helps with understanding context but can flood the conversation.

## Author-side extras (own MR)

`gitlab-mr-self-review` needs more than the reviewer flow: the full body of
every open thread, the merge state, the pipeline, and the local checkout.

```bash
API="https://gitlab.com/api/v4/projects/${PROJECT_PATH_ENCODED}"
H="PRIVATE-TOKEN: ${GITLAB_TOKEN}"

# Unresolved threads, with every note: id, author, position, body.
curl --silent --header "$H" "${API}/merge_requests/${MR_IID}/discussions?per_page=100" \
| python3 -c "
import json,sys
for d in json.load(sys.stdin):
    notes = [n for n in d['notes'] if not n['system']]
    if not notes or notes[0].get('resolved'):
        continue
    p = notes[0].get('position') or {}
    print('=====', d['id'], p.get('new_path') or p.get('old_path') or '(general)', p.get('new_line') or p.get('old_line') or '')
    for n in notes:
        print('--', n['author']['username'], n['created_at']); print(n['body'])
"

# Merge state: conflicts, unresolved threads, pipeline still running.
echo "$MR_JSON" | python3 -c "
import json,sys; m=json.load(sys.stdin)
print('merge:', m.get('detailed_merge_status'), '| conflicts:', m.get('has_conflicts'))
print('pipeline:', (m.get('head_pipeline') or {}).get('status'), (m.get('head_pipeline') or {}).get('web_url'))
"

# Failed jobs of the head pipeline, then the tail of each log.
PIPELINE_ID=$(echo "$MR_JSON" | python3 -c "import json,sys; print((json.load(sys.stdin).get('head_pipeline') or {}).get('id',''))")
[ -n "$PIPELINE_ID" ] && curl --silent --header "$H" "${API}/pipelines/${PIPELINE_ID}/jobs?scope%5B%5D=failed&per_page=100" \
  | python3 -c "import json,sys; [print(j['id'], j['stage'], j['name']) for j in json.load(sys.stdin)]"
# For each failed job id:
#   curl --silent --header "$H" "${API}/jobs/<JOB_ID>/trace" | tail -80

# Local checkout against the MR.
git rev-parse --abbrev-ref HEAD; git rev-parse HEAD   # compare with HEAD_SHA
git status --short
git fetch -q origin "$(echo "$MR_JSON" | python3 -c "import json,sys; print(json.load(sys.stdin)['target_branch'])")"
```

Add these lines to the context block: `Own MR: yes`, the merge state, the
failed jobs, the number of open threads, and whether the local `HEAD` matches
`HEAD_SHA`.

## MCP fallback

Use the tools of the GitLab MCP server (`vibe`). In omp they run as bash
commands named `mcp__vibe_<tool>`; run `<command> --help` before first use.
Pass `project_id` as the project path (for example `vivint/camera/camera-build`)
and `merge_request_iid` as the MR number. The MCP acts as the signed-in user,
never as a bot, so skip the bot check.

| REST step | MCP call |
|---|---|
| Step 1: metadata | `get_merge_request`. Fields: `title`, `author.username`, `sourceBranch`, `targetBranch`, `state`, `draft`, `diffHeadSha`, `detailedMergeStatus`, `conflicts`. It returns no `diff_refs`; see SHAs below. |
| Token identity, own MR | `get_user` with `me: true`. Compare `username` with `author.username`. |
| Step 2: diff | Local git (see SHAs below): `git diff "$BASE_SHA" "$HEAD_SHA"`. Without a local clone: `get_merge_request` with `include: [diffs]`, `detail: full_patch` (alone, paginate with `diffs_first`/`diffs_after`). |
| Step 3: existing inline comments | `get_merge_request` with `include: [notes]`, `notes_first: 100` (paginate). Each note has `position.newPath`/`newLine` (or `oldPath`/`oldLine`), `system`, and `discussion.{id,resolved}`. |
| Step 4: file context | Local checkout as in Step 4, or `get_repository_file` at `diffHeadSha`. |
| Pipeline | `get_merge_request` with `include: [pipelines]`, `pipelines_first: 1`; its id is `gid://gitlab/Ci::Pipeline/<N>`. Then `get_pipeline` with `id` (the project path, not `project_id`), `pipeline_id: <N>`, `include: [jobs]`, `job_status: failed`. |
| Failed job log tail | `get_job` with `id` (project path), `job_id`, `include: [log]`, `from: end`, `byte_limit: 8000`. |
| Real name of a user | `get_user` with `username`. |

**SHAs.** `create_diff_note` fills in the position SHAs itself, so MCP mode
needs them only to build the diff:

```bash
git fetch -q origin "$SOURCE_BRANCH" "$TARGET_BRANCH"
HEAD_SHA=<diffHeadSha>
BASE_SHA=$(git merge-base "origin/$TARGET_BRANCH" "$HEAD_SHA")
```

`BASE_SHA` from `merge-base` can differ from GitLab's when the target moved
after the MR's last push. The diff is still the MR's change.

## Output: context block

After running all steps, present a summary context block:

```
=== MR CONTEXT ===
Project:        <org/repo>
MR IID:         <number>  ← project-scoped number visible in the URL (iid), not the internal API id
Title:          <title>
Author:         <name>
Source branch:  <branch>
Target branch:  <branch>
State:          <open/merged/etc>

Base SHA:       <sha>
Head SHA:       <sha>
Start SHA:      <sha>

Changed files:  <N> files
  - <file1>
  - <file2>
  ...

Existing inline comments: <N> (will be skipped in analysis)

Diff and file context loaded. Ready for analysis.
=================
```

This context block stays in the conversation for the analyze and comment phases.
