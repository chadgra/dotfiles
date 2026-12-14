---
name: clouddvr-footage-loss
description: >
  Weekly CloudDVR missing-footage breakdown from Memfault (project chad-s-dvr-sandbox),
  limited to customer cameras by the customer_group attribute (currently alpha2_testers).
  Splits total missing time (offline, reboots, gaps) into specific reasons and says who
  can fix each one: Vivint firmware/cloud, the customer's home network or power, or both.
  Saves a Slack summary as a draft in Chad's DM. Use whenever the user asks about missing
  footage, footage gaps, coverage loss, offline cameras, "is it the customer's network or
  us", outage reasons, or the weekly footage-loss report for CloudDVR / Cloud DVR, even if
  they don't say Memfault.
---

# CloudDVR footage loss

Each second of camera time in the window goes into one bucket: recorded, camera off,
cloud-dvr not running, or a gap. Every non-recorded bucket has a reason and an owner.
The script does the pull and the math. Your job is to pick the window and the group,
read the result, write the takeaways, and save the Slack draft.

For a version-vs-version upload/PRD comparison, use `clouddvr-fleet-metrics` instead.
Read `skill://memfault` for auth and API background if something fails.

## Inputs

| Input | Default | When to change |
|---|---|---|
| `--customer-group` | `alpha2_testers` | The user names another group. `''` means every device; internal QA and dev cameras then dominate the numbers with cameras broken for days. |
| `--start` / `--end` | Last 7 full UTC days (`--end` is exclusive, default today) | The user asks for another week or range. |

If the group returns no devices, the script exits and prints the `customer_group`
values it saw. Show them to the user and ask which one to use. The group probably
changes after alpha2.

## Run

```bash
python3 ~/.config/opencode/skills/clouddvr-footage-loss/scripts/footage_loss.py \
  --customer-group alpha2_testers --out /tmp/clouddvr-footage-loss
```

- Needs `MEMFAULT_ORG_TOKEN` in the shell environment. The Python eval kernel does
  not inherit it, so run the script through `bash`.
- A cold run pulls every report for about 400 devices: 10 to 15 minutes. Run it with
  `async`. Reports are cached in `~/.cache/clouddvr-footage-loss/reports` for 6 hours.
- Outputs in `--out`: `report.md` (full breakdown), `slack.md` (Slack text with a
  takeaways placeholder), `metrics.json`.
- Each run is also saved to `~/.cache/clouddvr-footage-loss/history/`. The next run
  for the same group compares with the most recent earlier window ("Prev" columns).
  A rerun of the same window overwrites its history entry. It doesn't compare with
  itself.

## Owners

| Owner | Meaning |
|---|---|
| Vivint | Firmware or cloud: upload stalls, Spool A drops, cloud-dvr down or crashing, platform rejects, cloud upload failures, crash reboots, firmware-update reboots. |
| Customer | The home: Wi-Fi/LAN outage (router unreachable), ISP outage (router up, internet down), DNS/TCP/TLS upload failures, power loss, user/panel/factory-reset reboots. |
| Shared | The home network triggers it, our behaviour turns it into loss: the camera rebooting itself on network loss (`NetworkConnectivityRestart`), and an uplink too slow for the stream. |
| Unknown | Silent without a reboot record, silent then came back, unexplained gaps. |

## Read before you trust it

These are known limits. Mention the ones that matter for this week's numbers.

- **Left out:** cameras that went silent for over a day and never came back are listed
  at the end of `report.md`, not counted. Memfault can't tell unplugged from hung or
  returned. On customer homes a long list is worth flagging. Cameras flashed to
  non-CloudDVR firmware (now reporting to `pro-cameras`) are left out as "moved".
- **Upload stalls** (recording, nothing uploads, network OK) raise no failure counter,
  so no dashboard shows them. Before you call them firmware bugs, say platform
  enrollment needs checking. `report.md` lists each stalled camera with its last upload.
- **Wi-Fi/LAN:** a failed router ping can also be our Wi-Fi driver.
- **Reboot reason 0** (Unknown) means a power cut or a hang reset by the hardware
  watchdog. It is counted as power loss.
- **Spool B table:** how much network-outage loss a bigger, non-RAM upload buffer would
  have saved. Use it when you suggest improvements.
- `customer_group` is the attribute's value today, applied to the whole window.
- **Cross-check:** "segments never accepted" in `report.md` should be close to the gap
  share. If they differ by more than about 1 percentage point, look before you report.

## Write the takeaways

Read `report.md` and replace `_TAKEAWAYS_` in `slack.md` with 3 to 5 bullets (`• `).
Give one fact per bullet, with numbers:

1. The total and how it moved since the previous run, if there is one.
2. The biggest Vivint-owned reason and the cameras behind it. Give 8-character serials
   when a few cameras hold most of it. Half of all loss often sits on about 10 cameras.
3. The biggest Shared reason and the fix it points to, for example
   "record through network loss instead of rebooting". Mention a camera type that
   stands out.
4. The customer-caused share, so readers see what we can't control.
5. Use :warning: for a new problem, or for left-out cameras on customer homes.

Show the user the finished Slack text and the main findings from `report.md` before
you make the draft.

## Slack draft

Save the draft in Chad's DM with himself: `slack_send_message_draft` with
`channel_id: U07SPB9GSEA` and the text of `slack.md`. He forwards it himself. Never use
`slack_send_message` for this.

- Slack doesn't render markdown tables. The tables stay in code blocks; check that no
  long reason label pushed a column out of line.
- Only one draft can exist per channel. If the call fails because a draft exists, ask
  Chad to send or delete it, then retry.
- Report the returned link.
