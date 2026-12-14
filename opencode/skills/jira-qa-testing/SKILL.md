---
name: jira-qa-testing
description: >
  Write QA test instructions into the "Testing" tab of a Vivint VID Jira ticket
  for camera firmware work that has merged, and set the ticket's Fixed Build to
  the firmware version QA should install. Finds the ticket's MR, reads the change,
  works out how QA can see it (app, cloud-dvr-stats, camera shell), and gets the
  build version from the MR pipeline. Also works on an Epic: one short test
  plan in the epic that covers all its child tickets. Use this whenever the
  user asks to add testing info, test steps, QA instructions, test direction,
  or a fixed build to a ticket or epic, or says something like "write up how
  QA should test VID-12345", even if they don't name the Testing tab.
---

# QA test instructions for a Jira ticket

The reader is a QA tester. They can use the Vivint app and SSH to a camera, and
they can run the commands you give them. They do not know the code. One good
test case is usually enough; add a second only for a separate visible behavior.

## Write scope

Write only to the ticket or epic that the user named. On that ticket, change
only the Testing field (`customfield_16979`) and the Fixed Build field
(`customfield_16989`).

You will read many other tickets: child tickets, parents, duplicates, linked
work items, and tickets named in MRs or comments. Read them, but do not change
them in any way. That includes fields, comments, worklogs, transitions, links,
and attachments. If one of them looks wrong or incomplete (for example, an
empty Testing field or a wrong Fixed Build), tell the user in your report. Do
not fix it.

Change another ticket only when the user explicitly asks you to change that
ticket.

## Fixed IDs

| What | Value |
|---|---|
| Jira cloudId | `vivint.atlassian.net` |
| Testing tab field | `customfield_16979` ("Test Direction & Development Work Summary") |
| Fixed Build field | `customfield_16989` |
| GitLab project | `vivint/camera/camera-build` |

## Workflow

1. **Read the ticket.** `getJiraIssue` with
   `fields: ["summary","description","status","customfield_16979","customfield_16989","parent"]`
   and `responseContentFormat: "markdown"`. If the Testing field holds real
   content (not the empty template below), the user may have edited it by
   hand. Ask before you overwrite it, and keep their edits.
2. **Find the change.** `git log --all --format='%h %ad %s' --date=short -i --grep=<KEY>`
   gives the commits and the merge. `list_merge_requests` with
   `search: "<KEY>"` and `state: "merged"` gives the MR. Read the MR description
   (`get_merge_request`). It usually states the before and after behavior.
   Read the diff of the merge to confirm it.
3. **Work out what QA can observe.** Read the code that the change touches, and
   find how a tester can see the result:
   - In the app: live view, cloud playback, timeline gaps, clips.
   - For Cloud DVR: `cloud-dvr-stats` (block view), `--live`, `--trace`,
     `--describe`. The metric names are in `cdvr-stats/src/registry.rs`. The
     derived rows (`distill_reduction`, `distill_quiet_share`, ...) are in
     `derived_ratios` in `cdvr-stats/src/lib.rs`.
   - Logs: `journalctl -u <service>`.
   - Config: overrides go in `/mnt/media/etc/<service>/config.toml`. Check the
     shipped default on the target branch, not on your local checkout.
4. **Check every number against the code.** A pass/fail threshold must match
   what the code really does. For example, a size cap that is checked once per
   sweep lets the measured maximum go a little above the cap. In that case, say
   "near X, a little above is OK" and set the fail line clearly above that
   (write down your choice for the user to check). When behavior that looks
   wrong is expected, put it under the expected result and explain why. Then
   QA does not file it as a bug.
5. **Get the build version** (see below) and set Fixed Build.
6. **Write both fields in one `editJiraIssue` call**, with
   `contentFormat: "markdown"`.
7. **Report to the user:** what you wrote, the version and the pipeline it came
   from, and anything you inferred but did not observe (for example, how the
   app shows the result).

## Build version

The version does not come from git. `scripts/gitlab/get_release_version.sh`
gets `MAJOR.MINOR.PATCH.REVISION` from a build server for each pipeline, and
then adds the short SHA of the commit that was built. Pipelines on feature
branches (for example `feature/cloud_dvr`) are manual and skip the firmware
builds. So the build QA can install comes from the **MR pipeline**, which
builds GitLab's merge-result commit (`refs/merge-requests/<iid>/merge`), and
not the merge commit itself.

1. `get_merge_request` with `include: ["pipelines"]`.
2. Take the newest pipeline with `ref: refs/merge-requests/<iid>/merge` and
   `status: SUCCESS`. Make sure it ran after the MR's last commit, so it
   contains the whole change.
3. `get_pipeline` with `include: ["jobs"]`, and find the `start-build` job.
4. `get_job` with `include: ["log"]`. The log has a line
   `RELEASE_VERSION=2.31.3.3.879d445`.
5. Set Fixed Build to `v<RELEASE_VERSION> or greater`, for example
   `v2.31.3.3.879d445 or greater`.

If the MR targets a feature branch, tell the user that "or greater" only holds
for builds of that branch. A master build with a higher number does not contain
the change until the branch merges.

## Testing field format

Use the team template. Put only the main change in the summary. Leave out
secondary changes, and do not put the build or MR numbers in the text; the
build goes in Fixed Build.

```markdown
# Summary of changes

<2-4 sentences in plain words: what was wrong or missing, and what the camera
does now. Give the real numbers from the ticket if it has them.>

# Tests

**Preconditions:**

* <setup that applies to every case: feature enabled, SSH access, router access>

### Case 1: <the behavior being verified>

**Precondition**

* <state before step 1, for example: restart the service so counters start at zero>

1. <one action per step; put commands inline: run `cloud-dvr-stats --live` on the camera>
2. ...

**Expected result**

* <what to see, step by step, with the field or row names exactly as printed>
* <expected behavior that could look like a bug, and why>

**Fail if:** <the specific observations that are bugs>. Send <which output/logs> with the bug.

**Record:** camera model, `cat /etc/version`, <the outputs to attach>.
```

The empty template that a new ticket has looks like this. Treat it as empty:

```
# Summary of changes

\[Provide the summary of changes\]

# Tests

**Preconditions: Please add and preconditions ...
```

### Writing rules

- Simplified Technical English: short sentences, active voice, one action per
  step, the same word for the same thing every time.
- Put commands inline in numbered steps. A fenced code block inside a numbered
  list makes Jira restart the numbering at 1, and then a reference such as
  "step 5" points to the wrong step. Use a fenced block only in the
  preconditions, or for a command that is too long to put inline.
- Use metric, row, and log names exactly as the tool prints them, so QA can
  search for them.
- Give times ("wait 15 minutes"), not "wait a while".
- Do not say something is seen in the app unless you know it is. If you
  inferred it from the code, tell the user so that they can check it.

## Epic mode

Use this mode when the ticket is an Epic (`issuetype.name` is `Epic`) and the
user wants one test plan in the epic, not one per child ticket. Write only to
the epic (see "Write scope").

1. **List the children.** `searchJiraIssuesUsingJql` with
   `jql: "parent = <EPIC>"` and the same fields as step 1 of the workflow.
2. **Sort each child.**
   - It has a merged MR: do steps 2-4 of the workflow for it.
   - It already has a filled Testing field: reuse those cases, but shorten them
     and check that the names and defaults are still correct on the target
     branch.
   - It has no commits and no MR: read its comments and `resolution`. A
     `Duplicate` child is covered by the case of the ticket it duplicates. Say
     so in the summary and do not write a separate case.
3. **Keep it short.** One case for each visible behavior across the whole
   epic, not one for each child. Leave out fixes that have no camera behavior
   (test tools, code-checker warnings), and name them in the summary.
   Put the child key(s) in each case title, for example
   `### Case 2: <behavior> (VID-12345)`.
4. **Summary:** one bullet for each child: key, then one or two sentences.
5. **Fixed Build:** use the newest MR among the children. Make sure that its
   pipeline built on top of the other children's merges (for example
   `git merge-base --is-ancestor <other merge> <newest merge>`). Then one
   build covers the whole epic.
6. Write both fields to the epic in one `editJiraIssue` call, as in the
   workflow. If a case changes files on the camera, add a step that restores
   them.
