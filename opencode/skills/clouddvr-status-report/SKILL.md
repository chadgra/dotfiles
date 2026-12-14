---
name: clouddvr-status-report
description: >
  Build Chad Grant's weekly CloudDVR camera-team status update for the
  #team-emb-camera-dev-status Slack channel and save it as a Slack draft (never
  send it). Gathers one week of status from Slack, GitLab MRs, and Jira. Use this
  whenever the user asks for a CloudDVR / Cloud DVR status report, weekly update,
  dev-status post, or "my update for today", even if they don't name the channel.
---

# CloudDVR weekly status report

Produce one report that covers the **last 7 days** for the whole CloudDVR camera
firmware team, then save it as a Slack draft so Chad can review it before he
sends it. Never call `slack_send_message` for this report. Chad reviews and
sends it himself.

## Fixed IDs

| What | Value |
|---|---|
| Chad's Slack user | `U07SPB9GSEA` |
| Report channel `#team-emb-camera-dev-status` | `C0BH8RQT4CV` |
| Camera team channel `#project-cloud-dvr-ecd` (main source) | `C0BBATBHQMU` |
| Cross-team channel `#project-cloud-dvr` | `C0B7XRXNDFH` |
| Leads channel `#project-cloud-dvr-leads` | `C0BH98R0CKC` |
| Alpha tester bug channel `#cloud-dvr-alpha-bug-reports` | `C0C5ADJQHPY` |
| GitLab project | `vivint/camera/camera-build` (CloudDVR MRs target `feature/cloud_dvr`) |
| Jira cloudId | `vivint.atlassian.net` |
| Top camera epic | `ISW-69` (Cloud DVR - Camera Firmware); child epics are the Alpha 1 / Alpha 2 / Beta / bugs epics |

Channel IDs can change if a channel is recreated. If one returns
`channel_not_found`, look it up again with `slack_search_channels`.

## Workflow

Compute `SINCE` = today minus 7 days (YYYY-MM-DD). Run the independent reads in
parallel.

1. **Format reference.** Search `in:<#C0BH8RQT4CV> from:<@U07SPB9GSEA>`, sort by
   timestamp, and take the last 2 to 3 reports. Match their structure and tone.
   The previous report's "Next" items are the checklist: for each one, find out
   whether it moved to Done, is still in progress, or was dropped.
2. **Slack.** Read `C0BBATBHQMU` with `oldest` = SINCE as a Unix timestamp. The
   camera team discusses most work there. Then search
   `after:<SINCE-1day>` for `CloudDVR`, `dvr`, and `from:<@U07SPB9GSEA>`. Open
   threads that involve decisions, rollouts, or blockers with
   `slack_read_thread`.
3. **GitLab.** Use `list_merge_requests` on `vivint/camera/camera-build` with
   `search: "dvr"` and `state: "all"`. Keep only MRs that target
   `feature/cloud_dvr`, or that are clearly CloudDVR work for Bobcat. The list
   does not return dates, so call `get_merge_request` on each candidate and read
   `createdAt` and `mergedAt`. MRs merged in the window go to Done. MRs that
   are open and active go to "in review".
4. **Jira.** JQL, with `fields` limited to
   `["summary","status","assignee","updated","parent"]`:
   - `parent in (<ISW-69 child epics>) AND updated >= "SINCE"`. Get the child
     epics first with `parent = ISW-69`.
   - `project = VID AND updated >= "SINCE" AND (text ~ "Cloud DVR" OR text ~ "CloudDVR")`
     to find platform and app dependencies and new bug tickets.
   - Children of the current Alpha bugs epic, to find camera-side bugs.
5. **Confluence** (optional). If a design discussion is a main item, use
   `searchConfluenceUsingCql` or `search` to find the current page, so the
   report reflects its real state.

### Large tool results

Jira and GitLab results often get larger than the inline limit and are moved to
an `artifact://N` reference. Inside `eval`, read them in bounded chunks:
`read('artifact://N:raw:1-3000')`, then `3001-6000`, and so on. Join the
chunks, then parse them with `json.JSONDecoder().raw_decode`. An unbounded
`:raw` read is blocked.

## What to include

The report is for camera **embedded firmware** work done by the team:

- Include camera firmware features, fixes, releases, tests and tooling, design
  work the camera team owns, and camera-side bugs.
- Include work from other teams only when it is a **dependency or risk** for
  the camera work, for example "platform ticket VID-XXXX still unassigned".
- Exclude program, QA, product, or app tasks that the camera team does not own,
  for example feature-flag rollouts, tester list management, or QA support
  chores.
- Do not use individual names. Do not add a team roster line, because team
  membership changes. When a name carries meaning (for example someone is out
  of office), restate it as a team fact ("team availability next week").
- Add Jira and MR links wherever they exist. Use the ticket first, then the MR:
  `([VID-73881](https://vivint.atlassian.net/browse/VID-73881), [!2037](https://gitlab.com/vivint/camera/camera-build/-/merge_requests/2037))`.
- Work already reported as Done in an earlier report must not appear again as
  Done.

## Report format

Title: `CloudDVR M/D/YY`. Sections are **Done**, **Next**, and **Risks**. Add
**Demos** only if a demo is planned. Use nested bullets, short noun phrases,
and one item per line. Group open MRs under a "MRs in review" sub-list in Done.

```
CloudDVR 10/2/26
- Done
    - Alpha 1 FW (2.31.1.171) passed QA and pushed to Alpha ODC400/DBC350 cameras 10/1 ([VID-73840](https://vivint.atlassian.net/browse/VID-73840))
    - MRs in review:
        - Sort segment metadata batches into sequence order, fixes ~8s playback gaps ([VID-73881](https://vivint.atlassian.net/browse/VID-73881), [!2037](https://gitlab.com/vivint/camera/camera-build/-/merge_requests/2037))
- Next
    - Pre-signed prefix URL grants ([VID-73429](https://vivint.atlassian.net/browse/VID-73429))
- Risks
    - Cloud/Edge DVR selection needs camera, platform, and app work; platform ticket ([VID-73873](https://vivint.atlassian.net/browse/VID-73873)) still unassigned
```

`slack_send_message_draft` takes **standard markdown**: `-` bullets, 4-space
nesting, and `[text](url)` links. Do not use Slack `<url|text>` syntax in the
draft.

## Review, then draft

1. Show the report in chat and list anything you could not confirm, for
   example a carried-over Next item that has no activity, or a status you
   inferred. Also list Jira tickets whose status looks stale against GitLab
   (for example "In Code Review" while the MR is merged). Chad may want to
   clean these up.
2. When Chad approves, call `slack_send_message_draft` with
   `channel_id: C0BH8RQT4CV`. If it returns `draft_already_exists`, tell Chad
   to send or delete the existing draft in that channel and then retry. Do not
   work around it.
3. Report the returned channel link. Remind Chad that the draft is not sent.

## When Atlassian tools are missing

If no `mcp__atlassian_*` tools are mounted, the `atlassian` MCP server
(`https://mcp.atlassian.com/v1/mcp`) usually has an expired token. The omp log
shows `HTTP 401 invalid_token`. Ask Chad to run `/mcp reauth atlassian`. Chad
works on a remote machine, so the browser redirect to
`http://localhost:3000/callback?...` fails on his side. When he pastes the
redirect URL, confirm that omp is still listening (`ss -ltnp 'sport = :3000'`)
and send the URL to it with `curl -sS '<url>'`. A response that contains
`"ok":true` means the sign-in worked. The tools then appear as
`xd://mcp__atlassian_*`.
