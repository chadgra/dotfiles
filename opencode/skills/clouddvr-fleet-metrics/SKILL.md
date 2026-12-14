---
name: clouddvr-fleet-metrics
description: >
  Weekly CloudDVR fleet metrics from Memfault (project chad-s-dvr-sandbox) for
  the alpha2_testers customer group, compared by firmware version and camera
  type (DBC350, ODC400, IDC350), and
  saved as a Slack draft for Chad Grant. Covers upload volume per camera-month,
  footage loss (Spool A/B), rejected segments, grant failures, connectivity,
  PRD coverage and latency, and upload stalls. Use this whenever the user asks
  for CloudDVR / Cloud DVR metrics, the Memfault dashboard numbers, alpha or
  beta rollout health, "how is 2.33 doing", a version-vs-version comparison, or
  numbers to pass to management, even if they don't say "Memfault".
---

# CloudDVR fleet metrics

Compare a **baseline** firmware (the build most cameras ran before) with a
**target** firmware (the build being rolled out), per camera type. Only
cameras whose `customer_group` attribute is `alpha2_testers` are counted. The script
does the pull and the math. Your job is to choose the windows, read the
result, write the takeaways, and save the Slack draft.

Read `skill://memfault` for auth and API background if something fails.

## Inputs to settle first

| Input | How to choose | Example |
|---|---|---|
| Baseline version and window | The previous alpha, over a stable window before the target upgrade started. Keep it fixed week to week so numbers stay comparable. Start after the Oct 1-2 spike: about 235 cameras reported on 2.31 only on those days. | `2.31.1.171`, 2026-10-03 to 2026-10-26 |
| Target version | The build in rollout. Ask if unclear. | `2.33.1.313` |
| Target window | Steady state only (see below). Default: last 7 days. | 2026-11-04 to now |

If the user gave these in an earlier week, reuse them and say so. Ask only when
the target build changed or no baseline is known.

## Run

```bash
python3 ~/.config/opencode/skills/clouddvr-fleet-metrics/scripts/clouddvr_metrics.py \
  --baseline 2.31.1.171 --baseline-start 2026-10-03 --baseline-end 2026-10-26 \
  --target 2.33.1.313 --target-start 2026-11-04 \
  --out /tmp/clouddvr-metrics
```

- Needs `MEMFAULT_ORG_TOKEN` in the shell environment. The Python eval kernel
  does not inherit it, so run the script through `bash`.
- It reads the `customer_group` attribute of every device seen since the
  earliest window start (about 700 devices, one call each), then pulls reports
  only for the matching devices. Run it with `async`. Reports are cached in
  `<out>/cache` for 6 hours, so re-runs with other windows are fast.
- `--customer-group alpha2_testers` is the default. Use `--customer-group ''`
  for the whole project. The filter uses the current attribute value, so a
  camera that joined the group after the baseline window still counts in it.
- Version flags are prefixes: `2.33.1.313` matches `2.33.1.313.30d4f55`.
- Outputs: `report.md` (all rows, daily upload share, unhealthy cameras,
  stalls), `slack.md` (Slack text with a takeaways placeholder),
  `metrics.json` (everything, including per-camera values).

## Check steady state before you trust the target numbers

`report.md` has a table of the share of target camera-hours that uploaded, by
day. After an upgrade, cameras can capture for days without uploading while the
platform side comes up (Oct 27 to Nov 3 for 2.33). Those days make upload
volume, coverage, and Spool B loss look bad for reasons that are not firmware.
If early days are well below ~85%, re-run with `--target-start` set to the
first steady day and tell the user which window you used.

## How the numbers are computed (and why)

- **Unit trap.** cloud-dvr statsd gauges are averages of 5-minute report
  windows. An hourly `*_bytes` or `*_count` value is one window's worth, not
  an hourly total (12x low). The script only uses `*_per_second` rates, or
  ratios of two gauges with the same scale. Keep it that way if you edit it.
- **Cameras** is the mean number of distinct cameras that report per day. A
  count of every camera seen in the window overcounts batches that report
  only briefly. That count is in `report.md` as "Cameras seen (any day)".
- **Upload volume** is footage segments (`ferry_segment_bits_per_second`),
  per camera, then the median.
- **Enrolled cameras only.** Cameras that never uploaded in any pulled report
  (lab racks not enrolled in CloudDVR) are left out. Their count is at the end
  of the report. A camera that uploaded before but uploads nothing in the
  window stays in: it shows as a stall and is left out of the upload median.
- **PRD rows** (coverage, late > 2 min, bytes kept) use healthy cameras only.
  Unhealthy = upload failures > 5% of segments (weak uplink) or more than 24
  cloud-dvr crashes per day (crash loop). These cameras are listed so the user
  can decide whether to call them out. Coverage and latency metrics exist from
  2.33 on, so the baseline columns are empty for them.
- **Same-camera ratio** is the median of each camera's target/baseline upload,
  over cameras healthy in both windows. It is the fairest version comparison,
  because the camera mix differs between windows.
- **Crash rates are noisy.** One crash-looping camera can move the fleet
  number a lot. They are in `report.md`, not in the Slack table. Do not put
  them in front of management without checking `per_camera` in `metrics.json`.

## Write the takeaways

Read `report.md` and replace the takeaways placeholder in `slack.md` with
2 to 4 bullets. Lead with what changed the most between versions, then any PRD
target that is missed (use :warning:), then sample-size limits (a camera type
with fewer than 5 cameras is "too few to draw conclusions"). Mention upload
stalls if a camera stalled in the target window. Stalls report no failure
counters, so the dashboard does not show them. Give one fact per bullet.

Show the user the finished Slack text and the notable findings from
`report.md` before you make the draft.

## Slack draft

Save the draft in Chad's DM with himself: `slack_send_message_draft` with
`channel_id: U07SPB9GSEA`. He copies it to the target channel himself. Never
use `slack_send_message` for this.

- Slack does not render markdown tables, so the tables stay in code blocks.
  Check that a wide value (for example `114-172`) has not pushed a column out
  of line.
- Only one draft can exist per channel. If the call fails because a draft
  exists, ask Chad to send or delete it, then retry.
- Report the returned channel link.
