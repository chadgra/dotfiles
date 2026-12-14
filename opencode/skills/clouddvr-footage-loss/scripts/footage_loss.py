#!/usr/bin/env python3
"""Where CloudDVR footage goes missing, and who can fix it (Memfault project chad-s-dvr-sandbox).

Every second of camera time in the window lands in one bucket:
  recorded    playable footage
  off         no heartbeat: camera not running (cause from the reboot that ended it)
  not running camera up, cloud-dvr service down
  gap         cloud-dvr up, footage lost (cause from cloud-dvr's loss counters + network probes)
Each cause has an owner: Vivint (firmware/cloud), Customer (home power/Wi-Fi/ISP),
Shared (customer network triggers it, our behaviour turns it into loss), Unknown.

Writes report.md, slack.md (takeaways placeholder) and metrics.json to --out, and keeps a
copy of metrics.json in <cache>/history so the next run can show last week's numbers.
"""
import argparse, collections, glob, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

ORG = "https://api.memfault.com/api/v0/organizations/vivint/projects/"
PROJECT, PROD = "chad-s-dvr-sandbox", "pro-cameras"
P = "statsd/gauge/measurement_cloud_dvr_"
G = "statsd/gauge/"
KEEP_PREFIX = ("operational_", "connectivity_", P, "statsd/count/event_cloud_dvr_")
KEEP = {"uptime/uptime", G + "measurement_connected_ap_rssi_dBm"} | {
    G + k + "_online_percentage" for k in (
        "ping_gateway", "ping_internet", "dns_internet", "packetloss_internet", "latency_internet",
        "has_ip4_address", "cloud-dvr.service", "fs_rw_mnt_sdcard0")}
NET_OK = 0.99          # probe online share below this = the probe saw an outage in the window
CACHE_MAX_AGE_H = 6
SPOOL_B_S = 300        # Pro default spool_b_max_secs (tmpfs)

# cause -> owner. Order is the display order for ties.
CAUSES = {
    "Self-reboot on network loss": "Shared",
    "Upload stalled (network OK)": "Vivint",
    "Spool A drop (distill stall)": "Vivint",
    "cloud-dvr not running": "Vivint",
    "Wi-Fi/LAN outage": "Customer",
    "ISP outage (router up)": "Customer",
    "Upload failed: DNS/TCP/TLS": "Customer",
    "Upload failed: cloud": "Vivint",
    "Upload failed: local read": "Vivint",
    "Uplink too slow": "Shared",
    "Platform rejected / metadata dropped": "Vivint",
    "Capture write failure": "Vivint",
    "cloud-dvr crash restart": "Vivint",
    "Power loss / hard reset": "Customer",
    "User/panel/factory reboot": "Customer",
    "Crash/recovery reboot": "Vivint",
    "Firmware update reboot": "Vivint",
    "Generic reboot (UserReset)": "Unknown",
    "Silent, came back later": "Unknown",
    "Silent, no reboot recorded": "Unknown",
    "Unexplained gap": "Unknown",
}
OWNERS = ["Vivint", "Shared", "Customer", "Unknown"]


# --- Memfault ---------------------------------------------------------------------------------
def session():
    s = requests.Session()
    if os.environ.get("MEMFAULT_ORG_TOKEN"):
        s.headers["Authorization"] = "Bearer " + os.environ["MEMFAULT_ORG_TOKEN"]
    elif os.environ.get("MEMFAULT_EMAIL") and os.environ.get("MEMFAULT_API_KEY"):
        s.auth = (os.environ["MEMFAULT_EMAIL"], os.environ["MEMFAULT_API_KEY"])
    else:
        sys.exit("Set MEMFAULT_ORG_TOKEN, or MEMFAULT_EMAIL and MEMFAULT_API_KEY")
    return s


def get(s, url, ok404=False, **params):
    """GET with backoff on 429 (the API rate-limits at ~16 parallel calls)."""
    for attempt in range(10):
        r = s.get(url, params=params, timeout=120)
        if r.status_code == 404 and ok404:
            return None
        if r.status_code != 429:
            r.raise_for_status()
            return r.json()
        time.sleep(5 * (attempt + 1))
    r.raise_for_status()


def ts(x):
    return datetime.fromisoformat(x.replace("Z", "+00:00"))


def fetch_devices(s, base):
    devs, page = [], 1
    while True:
        j = get(s, base + "/devices", per_page=100, page=page)
        devs += j["data"]
        if page >= j["paging"]["page_count"]:
            return devs
        page += 1


def customer_group(s, base, serial):
    for a in get(s, f"{base}/devices/{serial}/attributes")["data"]:
        if a.get("string_key") == "customer_group":
            return (a.get("state") or {}).get("value")


def fetch_reports(s, base, serial, since, cache_dir):
    """Every report from ``since`` to now (later reports show whether a silent camera came back)."""
    fn = os.path.join(cache_dir, serial + ".json")
    if os.path.exists(fn) and time.time() - os.path.getmtime(fn) < CACHE_MAX_AGE_H * 3600:
        cached = json.load(open(fn))
        if cached["since"] <= since.isoformat():
            return cached["reports"]
    out, cursor = [], None
    while True:
        j = get(s, base + "/reports", device_serial=serial, **({"cursor": cursor} if cursor else {}))
        for r in j["data"]:
            out.append({"t": r["report_type"], "ts": r["captured_date"],
                        "v": (r.get("software_version") or {}).get("version") or "",
                        "m": {k: v for k, v in r["metrics"].items()
                              if v is not None and (k in KEEP or k.startswith(KEEP_PREFIX))}})
        cursor = (j.get("metadata") or {}).get("cursor")
        if not cursor or not j["data"] or ts(j["data"][-1]["captured_date"]) < since:
            break
    json.dump({"since": since.isoformat(), "reports": out}, open(fn, "w"))
    return out


def fetch_reboots(s, base, serial, since):
    out, page = [], 1
    while True:
        j = get(s, f"{base}/devices/{serial}/reboots", per_page=100, page=page)
        new = [(ts(r["time"]), str(r["reason"])) for r in j["data"] if ts(r["time"]) >= since]
        out += new
        if len(new) < len(j["data"]) or page >= j["paging"]["page_count"]:
            return sorted(out)
        page += 1


# --- classification ---------------------------------------------------------------------------
def reboot_cause(reason):
    # Numeric reasons are Memfault's standard codes: 0 Unknown, 2 UserReset, 3 FirmwareUpdate,
    # 8 SoftwareReset, 32768 UnknownError. memfaultd records Unknown when nothing wrote a reason
    # before the reset: a power cut, or a hang the hardware watchdog reset.
    if reason in ("0", "4", "7", "32771"):
        return "Power loss / hard reset"
    if reason == "NetworkConnectivityRestart":
        return "Self-reboot on network loss"
    if reason in ("3", "FirmwareUpdate", "PlatformRequest", "DvrCodecChange"):
        return "Firmware update reboot"
    if reason == "2":
        return "Generic reboot (UserReset)"
    if reason in ("UserRequestUi", "UserRequestUI", "PanelRequest", "UserRequestInternal", "FactoryReset", "FactoryResetStageReboot"):
        return "User/panel/factory reboot"
    return "Crash/recovery reboot"


def net_class(m):
    """Where the network broke during a heartbeat window; None if the probes saw nothing."""
    g = lambda k: m.get(G + k + "_online_percentage", 1.0)
    # Not wpa_supplicant: it reads 0 on ODC400s whose gateway and internet probes are healthy.
    if min(g("ping_gateway"), g("has_ip4_address")) < NET_OK:
        return "Wi-Fi/LAN outage"
    if min(g("ping_internet"), g("dns_internet")) < NET_OK:
        return "ISP outage (router up)"
    return None


def analyze_device(dev, reports, rb, W0, W1):
    hbs = sorted((r for r in reports if r["t"] == "heartbeat" and W0 <= ts(r["ts"]) < W1), key=lambda r: r["ts"])
    if not hbs:
        return None
    base = {"serial": dev["device_serial"], "hw": dev["hardware_version"]["name"].split("-")[0],
            "hw_full": dev["hardware_version"]["name"]}
    if not any(r["m"].get(P + "ferry_segment_count_per_second", 0) > 0 for r in reports):
        return {**base, "status": "never uploaded"}
    if not any(P + "service_uptime_seconds" in r["m"] or G + "cloud-dvr.service_online_percentage" in r["m"] for r in hbs):
        return {**base, "status": "cloud-dvr absent"}
    b = collections.Counter()
    reasons = collections.Counter()

    # Off time. A heartbeat covers the time since the previous one. memfaultd flushes one at a clean
    # shutdown and a reboot is stamped at boot, so off = boot - last heartbeat. An unclean reset loses
    # the partial heartbeat: the camera died somewhere in between, so half counts as off and half is
    # left out of the budget. connectivity_expected_time_ms is not the window: after a boot it starts
    # ~10 min late.
    win = []
    prev = max(W0, ts(hbs[0]["ts"]) - timedelta(milliseconds=hbs[0]["m"].get("connectivity_expected_time_ms", 3600e3)))
    for r in hbs:
        t = ts(r["ts"])
        boots = [x for x in rb if prev < x[0] <= t]
        if boots:
            down = (boots[0][0] - prev).total_seconds()
            off = down if down <= 180 else down / 2
            b[reboot_cause(boots[0][1])] += off
            reasons[boots[0][1]] += off
            start = boots[0][0]
        else:
            span = (t - prev).total_seconds()
            exp = r["m"].get("connectivity_expected_time_ms", 3600e3) / 1000
            if span > exp + 300:  # silent without a reboot: memfaultd lost it or the camera was off
                b["Silent, no reboot recorded"] += span - exp
                start = t - timedelta(seconds=exp)
            else:
                start = prev
        win.append((r, (t - start).total_seconds()))
        prev = t
    tail = (W1 - prev).total_seconds()
    if tail > 2 * 3600:
        if tail > 86400 and not any(ts(r["ts"]) >= W1 for r in reports):
            # Silent for a day and never back: unplugged, removed, returned, or flashed to other firmware.
            return {**base, "status": "gone", "last": hbs[-1]["ts"][:16], "dark_h": tail / 3600}
        b["Silent, came back later"] += tail

    # Running time. Counters say how much footage was lost and why. index_footage_gap is measured when
    # the hole closes (maybe hours later, or never if it is still open), so it is only used per camera,
    # for the loss no counter covers: cloud-dvr crash/restart holes.
    episodes, ep, restarts, run_total, gap_measured = [], None, 0, 0.0, 0.0
    for r, dur in win:
        m = r["m"]
        on = m.get(G + "cloud-dvr.service_online_percentage")
        if on is None:  # camera-monitor did not report; fall back to whether cloud-dvr published
            on = 1.0 if P + "service_uptime_seconds" in m else 0.0
        b["cloud-dvr not running"] += dur * (1 - on)
        run = dur * on
        run_total += run
        gap_measured += min(run, m.get(P + "index_footage_gap_seconds_per_day", 0) * run / 86400)
        restarts += m.get("operational_crashes_cloud-dvr", 0) + m.get("statsd/count/event_cloud_dvr_service_start", 0)
        b["_connected_ms"] += m.get("connectivity_connected_time_ms", 0)
        b["_expected_ms"] += m.get("connectivity_expected_time_ms", 0)
        rssi = m.get(G + "measurement_connected_ap_rssi_dBm")
        if rssi and rssi < 0:
            b["_rssi_sum"] += rssi * dur
            b["_rssi_dur"] += dur

        rate = lambda k: m.get(P + k + "_count_per_second", 0.0)
        write = rate("capture_segment_write")
        seg_s = lambda c: run * c / write if write else 0.0  # segments -> seconds of footage
        b["_seg_written"] += write * run
        b["_seg_accepted"] += rate("index_segment_accepted") * run
        comp = collections.Counter()
        out_bps, cap_bps = m.get(P + "distill_bytes_out_bits_per_second", 0), m.get(P + "capture_segment_write_bits_per_second", 0)
        sb = run * m.get(P + "ferry_spool_b_dropped_bits_per_second", 0) / out_bps if out_bps else 0.0
        net = net_class(m)
        if sb:
            uploading = m.get(P + "ferry_segment_bits_per_second", 0) > 0
            comp[net or ("Uplink too slow" if uploading else "Upload stalled (network OK)")] += sb
        if sb and net:  # outage episodes only: a bigger spool cannot help a stalled uploader
            if ep is None:
                ep = [0.0]
                episodes.append(ep)
            ep[0] += sb
        else:
            ep = None
        if cap_bps:
            comp["Spool A drop (distill stall)"] += run * m.get(P + "distill_spool_a_dropped_bits_per_second", 0) / cap_bps
        comp["Capture write failure"] += seg_s(rate("capture_write_failure"))
        fails = rate("ferry_segment_failure")
        if fails:
            parts = {"transport": rate("ferry_failure_transport"),
                     "cloud": rate("ferry_failure_grant") + rate("ferry_failure_http_client") + rate("ferry_failure_http_server"),
                     "local": rate("ferry_failure_local_read")}
            tot = sum(parts.values()) or 1
            comp[net or "Upload failed: DNS/TCP/TLS"] += seg_s(fails) * parts["transport"] / tot
            comp["Upload failed: cloud"] += seg_s(fails) * parts["cloud"] / tot
            comp["Upload failed: local read"] += seg_s(fails) * parts["local"] / tot
        # segment_unreported is not loss: those records are re-sent and accepted later.
        comp["Platform rejected / metadata dropped"] += seg_s(rate("index_segment_rejected") + rate("index_spool_c_dropped"))
        lost = sum(comp.values())
        if lost > run:  # rates are 5-min averages; never lose more than the window held
            for k in comp:
                comp[k] *= run / lost
            lost = run
        b["_counted"] += lost
        b.update(comp)
    rest = gap_measured - b["_counted"]
    if rest > 0:
        b["cloud-dvr crash restart" if restarts else "Unexplained gap"] += rest
    b["recorded"] = max(0.0, run_total - b["_counted"] - max(0.0, rest))
    last_up = max((r["ts"] for r in reports if r["m"].get(P + "ferry_segment_count_per_second", 0) > 0), default=None)
    return {**base, "status": "in service", "b": dict(b), "episodes": [e[0] for e in episodes],
            "reasons": dict(reasons), "last_upload": last_up}


def ncr_probe_split(reports, rb, W0, W1):
    """For each NetworkConnectivityRestart: did the probes see an outage in the heartbeat before it?"""
    hbs = sorted((r for r in reports if r["t"] == "heartbeat"), key=lambda r: r["ts"])
    out = collections.Counter()
    for t, reason in rb:
        if reason != "NetworkConnectivityRestart" or not W0 <= t < W1:
            continue
        before = [r for r in hbs if ts(r["ts"]) <= t]
        if before:
            out[net_class(before[-1]["m"]) or "probes OK"] += 1
    return out


# --- aggregation ------------------------------------------------------------------------------
def aggregate(cams):
    tot = collections.Counter()
    for c in cams:
        tot.update(c["b"])
    budget = tot["recorded"] + sum(tot[k] for k in CAUSES)
    missing = budget - tot["recorded"]
    owners = collections.Counter()
    for k in CAUSES:
        owners[CAUSES[k]] += tot[k]
    return {
        "cameras": len(cams), "camera_hours": budget / 3600, "missing_h": missing / 3600,
        "recorded_pct": 100 * tot["recorded"] / budget if budget else None,
        "missing_pct": 100 * missing / budget if budget else None,
        "causes": {k: {"h": tot[k] / 3600, "cameras": sum(1 for c in cams if c["b"].get(k, 0) > 60)} for k in CAUSES if tot[k] > 0},
        "owners": {o: owners[o] / 3600 for o in OWNERS},
        "connected_pct": 100 * tot["_connected_ms"] / tot["_expected_ms"] if tot["_expected_ms"] else None,
        "never_accepted_pct": 100 * (1 - tot["_seg_accepted"] / tot["_seg_written"]) if tot["_seg_written"] else None,
    }


def pct(x, of):
    if not of:
        return "-"
    v = 100 * x / of
    return f"{v:.2f}%" if v < 10 else f"{v:.1f}%"  # camera-time shares are fractions of a percent


def delta(now, prev, unit="pp"):
    return "" if prev is None or now is None else f"{now - prev:+.2f}{unit}"


def render(res, prev):
    A, grp = res["all"], res["customer_group"] or "all devices"
    miss = A["missing_h"]
    pA = prev["all"] if prev else None
    L = [f"# CloudDVR missing footage: {grp}, {res['start']} to {res['end_incl']}", ""]
    L.append(f"Cameras: {A['cameras']} in service, {A['camera_hours']:,.0f} camera-hours. "
             f"Left out: {len(res['gone'])} silent 1+ day and never back, {len(res['moved'])} moved to non-CloudDVR firmware, "
             f"{res['skipped']} never uploaded or never ran cloud-dvr.")
    L.append("")
    L.append(f"**Recorded {A['recorded_pct']:.2f}%, missing {A['missing_pct']:.2f}% ({miss:,.0f} camera-hours).**"
             + (f" Previous run ({prev['start']} to {prev['end_incl']}): missing {pA['missing_pct']:.2f}%." if pA else ""))
    L.append(f"Cross-check: {A['never_accepted_pct']:.2f}% of recorded segments never accepted by the platform. "
             f"Memfault connectivity {A['connected_pct']:.2f}%.")
    L += ["", "## Who can fix it", "", "| Owner | Camera-hours | % of missing | % of camera time |", "|---|---|---|---|"]
    for o in OWNERS:
        L.append(f"| {o} | {A['owners'][o]:,.1f} | {pct(A['owners'][o], miss)} | {pct(A['owners'][o], A['camera_hours'])} |")
    L += ["", "## By reason", "", "| Reason | Owner | Camera-hours | % of missing | % of camera time | Cameras | Prev % of time |",
          "|---|---|---|---|---|---|---|"]
    for k, v in sorted(A["causes"].items(), key=lambda kv: -kv[1]["h"]):
        pv = pA["causes"].get(k, {"h": 0})["h"] if pA else None
        L.append(f"| {k} | {CAUSES[k]} | {v['h']:,.1f} | {pct(v['h'], miss)} | {pct(v['h'], A['camera_hours'])} | {v['cameras']} | "
                 f"{pct(pv, pA['camera_hours']) if pA else '-'} |")
    hws = sorted(res["by_hw"])
    L += ["", "## By camera type (% of camera time)", "", "| Reason | " + " | ".join(hws) + " |", "|---|" + "---|" * len(hws)]
    for k in sorted(A["causes"], key=lambda k: -A["causes"][k]["h"]):
        L.append(f"| {k} | " + " | ".join(pct(res["by_hw"][hw]["causes"].get(k, {"h": 0})["h"], res["by_hw"][hw]["camera_hours"]) for hw in hws) + " |")
    L.append("| **Missing total** | " + " | ".join(f"{res['by_hw'][hw]['missing_pct']:.2f}%" for hw in hws) + " |")
    L.append("| **Cameras** | " + " | ".join(str(res["by_hw"][hw]["cameras"]) for hw in hws) + " |")

    L += ["", "## Worst cameras", "", f"{res['half_n']} of {A['cameras']} cameras hold half of all missing time.", "",
          "| Camera | Type | Missing h | Top reason | Last upload | RSSI avg |", "|---|---|---|---|---|---|"]
    for w in res["worst"]:
        L.append(f"| `{w['serial'][:8]}` | {w['hw']} | {w['missing_h']:.1f} | {w['top']} | {w['last_upload'] or '-'} | {w['rssi'] or '-'} |")

    L += ["", "## Upload stalls (recording, nothing uploads, network OK)", "",
          "No failure counter rises during a stall, so no dashboard shows it. Check platform enrollment first, then the uploader.", "",
          "| Camera | Type | Stalled h | Last upload |", "|---|---|---|---|"]
    L += [f"| `{x['serial'][:8]}` | {x['hw']} | {x['h']:.1f} | {x['last_upload'] or 'never'} |" for x in res["stalls"]] or ["| none | | | |"]

    n = res["ncr"]
    L += ["", "## Self-reboots on network loss (NetworkConnectivityRestart)", "",
          f"{n['reboots']} reboots on {n['cameras']} cameras. Probe state in the heartbeat before the reboot: "
          + ", ".join(f"{k} {v}" for k, v in n["probe_split"].most_common()) + "."]

    e = res["episodes"]
    L += ["", "## Network outages vs Spool B size", "",
          f"{e['count']} outages shed {e['h']:.1f} h of footage past the {SPOOL_B_S} s tmpfs Spool B.", "",
          "| Extra buffer | Footage saved (h) | % of outage loss |", "|---|---|---|"]
    L += [f"| {lab} | {h:.1f} | {pct(h, e['h'])} |" for lab, h in e["saved"]]

    L += ["", "## Wi-Fi signal vs network-caused loss", "", "| Avg RSSI | Cameras | Network loss h / camera-day |", "|---|---|---|"]
    L += [f"| {lab} | {n_} | {v:.3f} |" for lab, n_, v in res["rssi"]]

    L += ["", "## Reboots in window", "", "| Reason | Reboots | Cameras | Off camera-hours | Bucket |", "|---|---|---|---|---|"]
    L += [f"| {k} | {v['n']} | {v['cameras']} | {v['off_h']:.1f} | {reboot_cause(k)} |" for k, v in res["reboots"]]

    L += ["", "## Left out: silent 1+ day and never back", "", "| Camera | Type | Last heartbeat | Silent h in window |", "|---|---|---|---|"]
    L += [f"| `{g['serial'][:8]}` | {g['hw_full']} | {g['last']} | {g['dark_h']:.0f} |" for g in res["gone"]] or ["| none | | | |"]
    if res["moved"]:
        L += ["", "Moved to non-CloudDVR firmware (now reporting to pro-cameras): " + ", ".join(f"`{m[:8]}`" for m in res["moved"]) + "."]
    L += ["", "## Method and limits", "",
          "- Gap causes come from cloud-dvr counters (Spool A/B drops, failed writes/uploads, rejects) converted to seconds with the "
          "capture/distill rate. Measured index_footage_gap beyond the counters goes to cloud-dvr restarts.",
          "- Network outages are split by the camera's probes: router ping or IPv4 lost = Wi-Fi/LAN; router fine but internet ping/DNS lost = ISP. "
          "A failed router ping can also be our Wi-Fi driver.",
          "- Reboot reason 0 (Unknown) is a power cut or a hang reset by the hardware watchdog; Memfault cannot tell them apart.",
          f"- customer_group is the attribute's value today, applied to the whole window."]
    report = "\n".join(L) + "\n"

    # Slack: no markdown tables, so tables go in code blocks with padded columns.
    def tbl(rows, widths):
        return "\n".join("".join(str(c).ljust(w) for c, w in zip(r, widths)).rstrip() for r in rows)
    own = [("Owner", "Hours", "% missing", "Prev")] + [
        (o, f"{A['owners'][o]:,.0f}", pct(A["owners"][o], miss), pct(pA["owners"][o], pA["missing_h"]) if pA else "-") for o in OWNERS]
    top = sorted(A["causes"].items(), key=lambda kv: -kv[1]["h"])[:8]
    rea = [("Reason", "Owner", "Hours", "% missing", "Cams")] + [
        (k, CAUSES[k], f"{v['h']:,.0f}", pct(v["h"], miss), v["cameras"]) for k, v in top]
    # slack_send_message_draft takes standard markdown (**bold**), not Slack mrkdwn.
    S = [f"**CloudDVR missing footage: {grp}, {res['start_short']}–{res['end_short']}** :mag:",
         f"{A['cameras']} cameras, {A['camera_hours']:,.0f} camera-hours. **Recorded {A['recorded_pct']:.2f}%, missing {A['missing_pct']:.2f}%**"
         + (f" (previous {pA['missing_pct']:.2f}%)" if pA else "") + ".",
         "", "**Who can fix it**", "```", tbl(own, (10, 8, 11, 8)), "```",
         "", "**Top reasons**", "```", tbl(rea, (38, 10, 8, 11, 6)), "```",
         "", "**Takeaways**", "• _TAKEAWAYS_",
         "", f"_Left out: {len(res['gone'])} cameras silent 1+ day and never back"
         + (f", {len(res['moved'])} moved to non-CloudDVR firmware" if res["moved"] else "") + ". "
         "Shared = the home network triggers it, our behaviour turns it into lost footage._"]
    return report, "\n".join(S) + "\n"


def main():
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--customer-group", default="alpha2_testers", help="keep only this customer_group; '' for all devices")
    ap.add_argument("--start", help="UTC date, default END - 7 days")
    ap.add_argument("--end", help="UTC date, exclusive, default today")
    ap.add_argument("--out", default="/tmp/clouddvr-footage-loss")
    ap.add_argument("--cache", default=os.path.expanduser("~/.cache/clouddvr-footage-loss"))
    a = ap.parse_args()
    W1 = datetime.fromisoformat(a.end).replace(tzinfo=timezone.utc) if a.end else today
    W0 = datetime.fromisoformat(a.start).replace(tzinfo=timezone.utc) if a.start else W1 - timedelta(days=7)
    rdir, hdir = os.path.join(a.cache, "reports"), os.path.join(a.cache, "history")
    for d in (a.out, rdir, hdir):
        os.makedirs(d, exist_ok=True)
    s = session()
    base = ORG + PROJECT
    log = lambda *x: print(*x, file=sys.stderr)

    devs = {d["device_serial"]: d for d in fetch_devices(s, base) if d.get("last_seen") and ts(d["last_seen"]) >= W0}
    if a.customer_group:
        # ponytail: current attribute value, not the value during the window; snapshot it if the group churns
        with ThreadPoolExecutor(12) as ex:
            groups = dict(zip(devs, ex.map(lambda sn: customer_group(s, base, sn), devs)))
        seen = collections.Counter(groups.values())
        devs = {sn: d for sn, d in devs.items() if groups[sn] == a.customer_group}
        if not devs:
            sys.exit(f"No device has customer_group={a.customer_group!r}. Values seen: {dict(seen)}")
    log(f"{len(devs)} devices; pulling reports and reboots since {W0:%Y-%m-%d}")
    with ThreadPoolExecutor(12) as ex:
        reports = dict(zip(devs, ex.map(lambda sn: fetch_reports(s, base, sn, W0, rdir), devs)))
        rbs = dict(zip(devs, ex.map(lambda sn: fetch_reboots(s, base, sn, W0 - timedelta(days=1)), devs)))

    res_all = [x for x in (analyze_device(devs[sn], reports[sn], rbs[sn], W0, W1) for sn in devs) if x]
    cams = [x for x in res_all if x["status"] == "in service"]
    gone, moved = [], []
    for g in (x for x in res_all if x["status"] == "gone"):
        prod = get(s, f"{ORG}{PROD}/devices/{g['serial']}", ok404=True)
        if prod and prod["data"].get("last_seen") and ts(prod["data"]["last_seen"]) > ts(devs[g["serial"]]["last_seen"]):
            moved.append(g["serial"])
        else:
            gone.append(g)
    if not cams:
        sys.exit("No in-service cameras in the window.")

    A = aggregate(cams)
    by_hw = {hw: aggregate([c for c in cams if c["hw"] == hw]) for hw in sorted({c["hw"] for c in cams})}
    mh = lambda c: sum(c["b"].get(k, 0) for k in CAUSES) / 3600
    ranked = sorted(cams, key=lambda c: -mh(c))
    cum, half_n = 0.0, 0
    for c in ranked:
        cum += mh(c)
        half_n += 1
        if cum >= A["missing_h"] / 2:
            break
    rssi = lambda c: round(c["b"]["_rssi_sum"] / c["b"]["_rssi_dur"]) if c["b"].get("_rssi_dur") else None
    worst = [{"serial": c["serial"], "hw": c["hw"], "missing_h": mh(c), "top": max(CAUSES, key=lambda k: c["b"].get(k, 0)),
              "last_upload": (c["last_upload"] or "")[:16] or None, "rssi": rssi(c)} for c in ranked[:15]]
    stalls = sorted(({"serial": c["serial"], "hw": c["hw"], "h": c["b"].get("Upload stalled (network OK)", 0) / 3600,
                      "last_upload": (c["last_upload"] or "")[:16] or None} for c in cams
                     if c["b"].get("Upload stalled (network OK)", 0) > 3600), key=lambda x: -x["h"])

    net_keys = [k for k, o in CAUSES.items() if o == "Customer" and k in ("Wi-Fi/LAN outage", "ISP outage (router up)", "Upload failed: DNS/TCP/TLS")]
    bands = [(-200, -75, "< -75 dBm (weak)"), (-75, -65, "-75 to -65"), (-65, -55, "-65 to -55"), (-55, 1, ">= -55 (strong)")]
    rssi_rows = []
    for lo, hi, lab in bands:
        xs = [c for c in cams if rssi(c) is not None and lo <= rssi(c) < hi]
        days = sum(c["b"]["recorded"] + sum(c["b"].get(k, 0) for k in CAUSES) for c in xs) / 86400
        loss = sum(c["b"].get(k, 0) for c in xs for k in net_keys) / 3600
        rssi_rows.append((lab, len(xs), loss / days if days else 0.0))

    ev = [e for c in cams for e in c["episodes"]]
    saved = [(lab, sum(min(e, x) for e in ev) / 3600) for x, lab in [(600, "+10 min"), (1800, "+30 min"), (3600, "+1 h"), (4 * 3600, "+4 h")]]

    in_svc = {c["serial"] for c in cams}
    rc, rcams, off = collections.Counter(), collections.defaultdict(set), collections.Counter()
    split = collections.Counter()
    for c in cams:
        off.update(c["reasons"])
        for t, reason in rbs[c["serial"]]:
            if W0 <= t < W1:
                rc[reason] += 1
                rcams[reason].add(c["serial"])
        split.update(ncr_probe_split(reports[c["serial"]], rbs[c["serial"]], W0, W1))
    reboots = [(k, {"n": v, "cameras": len(rcams[k]), "off_h": off[k] / 3600}) for k, v in rc.most_common(15)]

    res = {"customer_group": a.customer_group or None, "start": f"{W0:%Y-%m-%d}", "end": f"{W1:%Y-%m-%d}",
           "end_incl": f"{W1 - timedelta(days=1):%Y-%m-%d}", "start_short": f"{W0:%b} {W0.day}",
           "end_short": f"{W1 - timedelta(days=1):%b} {(W1 - timedelta(days=1)).day}",
           "all": A, "by_hw": by_hw, "half_n": half_n, "worst": worst, "stalls": stalls,
           "ncr": {"reboots": rc["NetworkConnectivityRestart"], "cameras": len(rcams["NetworkConnectivityRestart"]), "probe_split": split},
           "episodes": {"count": len(ev), "h": sum(ev) / 3600, "saved": saved}, "rssi": rssi_rows, "reboots": reboots,
           "gone": gone, "moved": moved, "skipped": sum(1 for x in res_all if x["status"] in ("never uploaded", "cloud-dvr absent")),
           "per_camera": {c["serial"]: c["b"] for c in cams}}

    tag = (a.customer_group or "all").replace("/", "_")
    hist = sorted(f for f in glob.glob(os.path.join(hdir, f"{tag}_*.json")) if os.path.basename(f) < f"{tag}_{res['start']}")
    prev = json.load(open(hist[-1])) if hist else None
    report, slack = render(res, prev)
    open(os.path.join(a.out, "report.md"), "w").write(report)
    open(os.path.join(a.out, "slack.md"), "w").write(slack)
    for path in (os.path.join(a.out, "metrics.json"), os.path.join(hdir, f"{tag}_{res['start']}_{res['end']}.json")):
        json.dump(res, open(path, "w"), default=str, indent=1)
    log(f"wrote {a.out}/report.md, slack.md, metrics.json" + (f" (compared with {os.path.basename(hist[-1])})" if prev else ""))


if __name__ == "__main__":
    main()
