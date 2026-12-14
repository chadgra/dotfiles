#!/usr/bin/env python3
"""Compute CloudDVR fleet metrics from Memfault, by firmware version and camera type.

Pulls hourly and daily heartbeat reports for every device in the Memfault
project, then compares a baseline firmware window against a target firmware
window. Writes ``report.md`` (full detail), ``slack.md`` (Slack draft text)
and ``metrics.json`` to ``--out``.

Units matter: cloud-dvr statsd gauges are averages of 5-minute report windows,
so an hourly ``*_bytes`` or ``*_count`` value is NOT an hourly total. This
script only uses ``*_bits_per_second`` / ``*_count_per_second`` rates, or
ratios of two gauges with the same scale.

Auth: ``MEMFAULT_ORG_TOKEN`` (preferred) or ``MEMFAULT_EMAIL`` + ``MEMFAULT_API_KEY``.
"""
import argparse
import json
import os
import statistics as st
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

API = "https://api.memfault.com/api/v0/organizations/vivint/projects/{project}"
P = "statsd/gauge/measurement_cloud_dvr_"
HOURLY_KEYS = [
    "operational_hours", "operational_crashes", "operational_crashfree_hours",
    "operational_crashes_cloud-dvr", "connectivity_connected_time_ms",
    "connectivity_expected_time_ms", "statsd/gauge/fs_rw_mnt_sdcard0_online_percentage",
] + [P + k for k in (
    "ferry_segment_bits_per_second", "ferry_segment_count_per_second",
    "capture_segment_write_count_per_second", "distill_spool_a_dropped_bytes",
    "ferry_spool_b_dropped_bits_per_second", "index_segment_rejected_count_per_second",
    "ferry_failure_grant_count_per_second", "ferry_segment_failure_count_per_second",
    "distill_reduction_ratio", "index_playable_late_count",
    "index_playable_latency_samples_count",
)]
DAILY_KEYS = [P + "index_footage_playable_seconds_per_day", P + "index_footage_gap_seconds_per_day"]
HW_TYPES = ["DBC350", "ODC400", "IDC350"]
UNHEALTHY_FAIL_SHARE = 0.05   # upload failures / segments written
UNHEALTHY_CDVR_PER_DAY = 24   # cloud-dvr crashes per camera-day (crash loop)
STALL_HOURS = 6               # consecutive hours capturing with zero uploads


def session():
    s = requests.Session()
    if os.environ.get("MEMFAULT_ORG_TOKEN"):
        s.headers["Authorization"] = "Bearer " + os.environ["MEMFAULT_ORG_TOKEN"]
    elif os.environ.get("MEMFAULT_EMAIL") and os.environ.get("MEMFAULT_API_KEY"):
        s.auth = (os.environ["MEMFAULT_EMAIL"], os.environ["MEMFAULT_API_KEY"])
    else:
        sys.exit("Set MEMFAULT_ORG_TOKEN, or MEMFAULT_EMAIL and MEMFAULT_API_KEY")
    return s


def get(s, url, **params):
    """GET with backoff on 429 (reports endpoint rate-limits at ~16 parallel calls) and transient 502/503/504."""
    for attempt in range(10):
        r = s.get(url, params=params, timeout=120)
        if r.status_code not in (429, 502, 503, 504):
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
    """Current value of the device's ``customer_group`` attribute, or None if unset."""
    for a in get(s, f"{base}/devices/{serial}/attributes")["data"]:
        if a.get("string_key") == "customer_group":
            return (a.get("state") or {}).get("value")


def fetch_reports(s, base, serial, since, cache_dir, max_age_h):
    """All reports for one device back to ``since``, trimmed to the keys we use. Cached on disk."""
    fn = os.path.join(cache_dir, serial + ".json")
    if os.path.exists(fn) and time.time() - os.path.getmtime(fn) < max_age_h * 3600:
        cached = json.load(open(fn))
        if cached["since"] <= since.isoformat():
            return cached["reports"]
    out, cursor = [], None
    while True:
        params = {"device_serial": serial}
        if cursor:
            params["cursor"] = cursor
        j = get(s, base + "/reports", **params)
        for rep in j["data"]:
            keys = DAILY_KEYS if rep["report_type"] == "daily-heartbeat" else HOURLY_KEYS
            out.append({"t": rep["report_type"], "ts": rep["captured_date"],
                        "v": (rep.get("software_version") or {}).get("version") or "",
                        "m": {k: rep["metrics"][k] for k in keys if rep["metrics"].get(k) is not None}})
        cursor = (j.get("metadata") or {}).get("cursor")
        if not cursor or not j["data"] or ts(j["data"][-1]["captured_date"]) < since:
            break
    json.dump({"since": since.isoformat(), "reports": out}, open(fn, "w"))
    return out


def med(xs):
    return st.median(xs) if xs else None


def pct(xs, q):
    if not xs:
        return None
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(q * (len(xs) - 1) + 0.5))]


def summarize(rows, daily):
    """Metrics for one group of hourly rows (one firmware window x camera type)."""
    if not rows:
        return None
    m = lambda r, k: r["m"].get(k) or 0.0
    by_cam = {}
    for r in rows:
        by_cam.setdefault(r["serial"], []).append(r)
    hrs = sum(m(r, "operational_hours") for r in rows) or len(rows)
    # Distinct cameras over a long window overcounts: a batch that reports for one day counts like a full-time camera.
    per_day = {}
    for r in rows:
        per_day.setdefault(r["ts"][:10], set()).add(r["serial"])
    written = sum(m(r, P + "capture_segment_write_count_per_second") for r in rows)

    cam = {}
    for sn, rs in by_cam.items():
        h = sum(m(r, "operational_hours") for r in rs) or len(rs)
        w = sum(m(r, P + "capture_segment_write_count_per_second") for r in rs)
        bps = [r["m"][P + "ferry_segment_bits_per_second"] for r in rs if P + "ferry_segment_bits_per_second" in r["m"]]
        fail = sum(m(r, P + "ferry_segment_failure_count_per_second") for r in rs)
        cdvr_day = 24 * sum(m(r, "operational_crashes_cloud-dvr") for r in rs) / h
        cam[sn] = {"hours": h, "upload_gb_month": st.mean(bps) * 86400 * 30 / 8 / 1e9 if bps else 0.0,
                   "fail_share": fail / w if w else 0.0, "cdvr_crashes_per_day": cdvr_day,
                   "unhealthy": (w and fail / w > UNHEALTHY_FAIL_SHARE) or cdvr_day > UNHEALTHY_CDVR_PER_DAY}

    healthy = {sn for sn, c in cam.items() if not c["unhealthy"]}
    hr = [r for r in rows if r["serial"] in healthy]
    late = sum(m(r, P + "index_playable_late_count") for r in hr)
    samples = sum(m(r, P + "index_playable_latency_samples_count") for r in hr)
    dl = [d for d in daily if d["serial"] in healthy]
    play = sum(d["m"].get(DAILY_KEYS[0], 0) for d in dl)
    gap = sum(d["m"].get(DAILY_KEYS[1], 0) for d in dl)
    kept = [r["m"][P + "distill_reduction_ratio"] for r in hr if P + "distill_reduction_ratio" in r["m"]]
    sd = [r["m"]["statsd/gauge/fs_rw_mnt_sdcard0_online_percentage"] for r in rows
          if "statsd/gauge/fs_rw_mnt_sdcard0_online_percentage" in r["m"]]
    up = [c["upload_gb_month"] for c in cam.values() if c["upload_gb_month"] > 0]  # stalled cameras are reported separately
    exp = sum(m(r, "connectivity_expected_time_ms") for r in rows)
    return {
        "cameras": st.mean(len(s) for s in per_day.values()), "cameras_seen": len(cam), "camera_hours": round(hrs),
        "upload_gb_month_median": med(up), "upload_gb_month_p25": pct(up, .25), "upload_gb_month_p75": pct(up, .75),
        "spool_a_loss_pct_hours": 100 * sum(1 for r in rows if m(r, P + "distill_spool_a_dropped_bytes") > 0) / len(rows),
        "spool_b_loss_pct_hours": 100 * sum(1 for r in rows if m(r, P + "ferry_spool_b_dropped_bits_per_second") > 0) / len(rows),
        "rejected_pct_segments": 100 * sum(m(r, P + "index_segment_rejected_count_per_second") for r in rows) / written if written else None,
        "upload_fail_pct_segments": 100 * sum(m(r, P + "ferry_segment_failure_count_per_second") for r in rows) / written if written else None,
        "grant_failures_per_cam_hour": 3600 * sum(m(r, P + "ferry_failure_grant_count_per_second") for r in rows) / len(rows),
        "connected_pct": 100 * sum(m(r, "connectivity_connected_time_ms") for r in rows) / exp if exp else None,
        "no_sd_pct_hours": 100 * sum(1 for x in sd if x < 0.01) / len(sd) if sd else None,
        "cdvr_crashes_per_1k_hours": 1000 * sum(m(r, "operational_crashes_cloud-dvr") for r in rows) / hrs,
        "crashfree_pct": 100 * sum(m(r, "operational_crashfree_hours") for r in rows) / hrs,
        "healthy_cameras": len(healthy),
        "coverage_pct": 100 * play / (play + gap) if play + gap else None,
        "late_pct": 100 * late / samples if samples else None,
        "kept_pct_median": 100 * med(kept) if kept else None,
        "per_camera": cam,
    }


def stalls(rows):
    """Cameras that captured footage but uploaded nothing for STALL_HOURS+ consecutive hours."""
    out = {}
    by_cam = {}
    for r in sorted(rows, key=lambda r: r["ts"]):
        by_cam.setdefault(r["serial"], []).append(r)
    for sn, rs in by_cam.items():
        run, start, eps = 0, None, []
        for r in rs + [None]:
            stalled = r is not None and r["m"].get(P + "capture_segment_write_count_per_second", 0) > 0 \
                and not r["m"].get(P + "ferry_segment_count_per_second")
            if stalled:
                start = start or r["ts"]
                run += 1
            else:
                if run >= STALL_HOURS:
                    eps.append({"start": start[:13], "hours": run})
                run, start = 0, None
        if eps:
            out[sn] = eps
    return out


def fmt(x, spec="{:.1f}", suffix=""):
    return "-" if x is None else spec.format(x) + suffix


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--project", default="chad-s-dvr-sandbox")
    ap.add_argument("--baseline", required=True, help="baseline version prefix, e.g. 2.31.1.171")
    ap.add_argument("--baseline-start", required=True, help="YYYY-MM-DD (UTC, inclusive)")
    ap.add_argument("--baseline-end", required=True, help="YYYY-MM-DD (UTC, exclusive)")
    ap.add_argument("--target", required=True, help="target version prefix, e.g. 2.33.1.313")
    ap.add_argument("--target-start", help="YYYY-MM-DD; default 7 days ago")
    ap.add_argument("--target-end", help="YYYY-MM-DD; default now")
    ap.add_argument("--hw", default=",".join(HW_TYPES), help="camera types, comma-separated")
    ap.add_argument("--exclude", default="", help="serials to drop entirely, comma-separated")
    ap.add_argument("--customer-group", default="alpha2_testers",
                    help="keep only devices with this customer_group attribute; '' for all devices")
    ap.add_argument("--out", default="/tmp/clouddvr-metrics")
    ap.add_argument("--cache-max-age-h", type=float, default=6)
    a = ap.parse_args()

    utc = lambda d: datetime.fromisoformat(d).replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    win = {
        "baseline": (a.baseline, utc(a.baseline_start), utc(a.baseline_end)),
        "target": (a.target, utc(a.target_start) if a.target_start else now - timedelta(days=7),
                   utc(a.target_end) if a.target_end else now),
    }
    since = min(w[1] for w in win.values())
    hw_types = a.hw.split(",")
    exclude = set(filter(None, a.exclude.split(",")))
    cache = os.path.join(a.out, "cache")
    os.makedirs(cache, exist_ok=True)

    s = session()
    base = API.format(project=a.project)
    devs = {d["device_serial"]: d for d in fetch_devices(s, base)
            if d.get("last_seen") and ts(d["last_seen"]) >= since and d["device_serial"] not in exclude}
    if a.customer_group:
        # ponytail: current attribute value, not the value during each window; history if the group churns
        with ThreadPoolExecutor(4) as ex:
            groups = dict(zip(devs, ex.map(lambda sn: customer_group(s, base, sn), devs)))
        devs = {sn: d for sn, d in devs.items() if groups[sn] == a.customer_group}
    print(f"pulling reports for {len(devs)} devices since {since.date()}", file=sys.stderr)
    with ThreadPoolExecutor(4) as ex:
        reps = dict(zip(devs, ex.map(lambda sn: fetch_reports(s, base, sn, since, cache, a.cache_max_age_h), devs)))

    hourly = {k: [] for k in win}
    daily = {k: [] for k in win}
    for sn, rs in reps.items():
        hw = devs[sn]["hardware_version"]["name"].split("-")[0]
        for r in rs:
            t = ts(r["ts"])
            for k, (ver, start, end) in win.items():
                if r["v"].startswith(ver) and start <= t < end:
                    row = dict(r, serial=sn, hw=hw)
                    (daily if r["t"] == "daily-heartbeat" else hourly)[k].append(row)

    # Lab cameras that are not enrolled in CloudDVR capture and evict but never
    # upload. "Never" means across all pulled history, so a camera that uploaded
    # before and then stalled for the whole window stays in (and shows as a stall).
    ever = {sn for sn, rs in reps.items()
            if any(r["m"].get(P + "ferry_segment_count_per_second") for r in rs if r["t"] == "heartbeat")}
    not_enrolled = {}
    for k in win:
        not_enrolled[k] = sorted({r["serial"] for r in hourly[k]} - ever)
        hourly[k] = [r for r in hourly[k] if r["serial"] in ever]

    res = {"windows": {k: {"version": v, "start": s_.isoformat(), "end": e.isoformat()} for k, (v, s_, e) in win.items()},
           "groups": {}, "paired": {}, "stalls": stalls(hourly["target"]), "not_enrolled": not_enrolled,
           "customer_group": a.customer_group or None}
    for k in win:
        for hw in hw_types + ["ALL"]:
            rows = [r for r in hourly[k] if hw == "ALL" or r["hw"] == hw]
            dl = [d for d in daily[k] if hw == "ALL" or d["hw"] == hw]
            res["groups"][f"{hw} {k}"] = summarize(rows, dl)
    for hw in hw_types + ["ALL"]:
        b, t = res["groups"][f"{hw} baseline"], res["groups"][f"{hw} target"]
        if b and t:
            both = set(b["per_camera"]) & set(t["per_camera"])
            ratios = [t["per_camera"][sn]["upload_gb_month"] / b["per_camera"][sn]["upload_gb_month"] for sn in both
                      if b["per_camera"][sn]["upload_gb_month"] > 0 and not t["per_camera"][sn]["unhealthy"]
                      and not b["per_camera"][sn]["unhealthy"] and t["per_camera"][sn]["upload_gb_month"] > 0]
            res["paired"][hw] = {"cameras": len(ratios), "median_ratio": med(ratios)}

    # Daily share of target camera-hours that uploaded: shows whether the window is steady state.
    days = {}
    for r in hourly["target"]:
        d = days.setdefault(r["ts"][:10], [0, 0, set()])
        d[0] += 1
        d[1] += 1 if r["m"].get(P + "ferry_segment_count_per_second") else 0
        d[2].add(r["serial"])
    res["target_daily"] = {d: {"cameras": len(v[2]), "uploading_pct_hours": 100 * v[1] / v[0]} for d, v in sorted(days.items())}

    os.makedirs(a.out, exist_ok=True)
    json.dump(res, open(os.path.join(a.out, "metrics.json"), "w"), indent=1, default=str)
    report, slack = render(res, hw_types, devs)
    open(os.path.join(a.out, "report.md"), "w").write(report)
    open(os.path.join(a.out, "slack.md"), "w").write(slack)
    print(report)
    print(f"\nwrote {a.out}/report.md, slack.md, metrics.json", file=sys.stderr)


ROWS = [  # (label, key, format)
    ("Cameras (avg/day)", "cameras", "{:.0f}"),
    ("Upload GB/cam-month (med)", "upload_gb_month_median", "{:.0f}"),
    ("Upload GB/mo (P25-P75)", None, None),
    ("Spool A loss (% of hours)", "spool_a_loss_pct_hours", "{:.1f}%"),
    ("Rejected segs (% of segs)", "rejected_pct_segments", "{:.2f}%"),
    ("Grant failures /cam-hour", "grant_failures_per_cam_hour", "{:.1f}"),
    ("Network connected", "connected_pct", "{:.1f}%"),
]
DETAIL_ROWS = ROWS + [
    ("Cameras seen (any day)", "cameras_seen", "{:.0f}"),
    ("Upload failures (% of segs)", "upload_fail_pct_segments", "{:.2f}%"),
    ("Spool B loss (% of hours)", "spool_b_loss_pct_hours", "{:.1f}%"),
    ("No SD card (% of hours)", "no_sd_pct_hours", "{:.1f}%"),
    ("cloud-dvr crashes /1k cam-h", "cdvr_crashes_per_1k_hours", "{:.0f}"),
    ("Crash-free hours", "crashfree_pct", "{:.1f}%"),
    ("Healthy cameras (PRD rows)", "healthy_cameras", "{:.0f}"),
    ("Coverage (target > 99%)", "coverage_pct", "{:.1f}%"),
    ("Late > 2 min (target < 5%)", "late_pct", "{:.1f}%"),
    ("Bytes kept after thinning", "kept_pct_median", "{:.0f}%"),
]


def cell(g, key, spec):
    if g is None:
        return "-"
    if key is None:
        return "-" if g["upload_gb_month_p25"] is None else f"{g['upload_gb_month_p25']:.0f}-{g['upload_gb_month_p75']:.0f}"
    v = g.get(key)
    return "-" if v is None else spec.format(v)


def render(res, hw_types, devs):
    G, W = res["groups"], res["windows"]
    bv, tv = W["baseline"]["version"], W["target"]["version"]
    cols = [(hw, k) for hw in hw_types + ["ALL"] for k in ("baseline", "target")]
    head = "| Metric | " + " | ".join(f"{hw} {W[k]['version']}" for hw, k in cols) + " |"
    grp = f" ({res['customer_group']})" if res["customer_group"] else ""
    lines = [f"# CloudDVR fleet metrics{grp}: {bv} vs {tv}", "",
             f"Baseline {bv}: {W['baseline']['start'][:10]} to {W['baseline']['end'][:10]}. "
             f"Target {tv}: {W['target']['start'][:10]} to {W['target']['end'][:10]}.", "",
             head, "|" + "---|" * (len(cols) + 1)]
    for label, key, spec in DETAIL_ROWS:
        lines.append(f"| {label} | " + " | ".join(cell(G[f"{hw} {k}"], key, spec) for hw, k in cols) + " |")
    lines += ["", "**Same cameras, target/baseline upload (median ratio):** " +
              ", ".join(f"{hw} {fmt(p['median_ratio'], '{:.2f}', 'x')} ({p['cameras']} cams)" for hw, p in res["paired"].items())]
    lines += ["", "**Target window, share of camera-hours uploading by day** (check steady state):", "",
              "| Day | Cameras | Uploading hours |", "|---|---|---|"]
    lines += [f"| {d} | {v['cameras']} | {v['uploading_pct_hours']:.0f}% |" for d, v in res["target_daily"].items()]
    unhealthy = {sn: c for k in ("target",) for hw in hw_types for sn, c in ((G.get(f"{hw} {k}") or {}).get("per_camera") or {}).items() if c["unhealthy"]}
    lines += ["", "**Unhealthy target cameras** (left out of the PRD rows):"]
    lines += [f"- `{sn[:8]}` {devs[sn]['hardware_version']['name']}: upload failures {100 * c['fail_share']:.0f}% of segments, "
              f"cloud-dvr crashes {c['cdvr_crashes_per_day']:.1f}/day" for sn, c in unhealthy.items()] or ["- none"]
    lines += ["", f"**Upload stalls in target window** (capturing, zero uploads for {STALL_HOURS}+ h):"]
    lines += [f"- `{sn[:8]}` {devs[sn]['hardware_version']['name']}: " + ", ".join(f"{e['start']}Z for {e['hours']} h" for e in eps)
              for sn, eps in res["stalls"].items()] or ["- none"]
    lines += ["", f"Not enrolled (no uploads at all, excluded): baseline {len(res['not_enrolled']['baseline'])}, "
              f"target {len(res['not_enrolled']['target'])} cameras."]

    # Slack: code-block tables (Slack does not render markdown tables). Skip empty columns.
    scols = [(hw, k) for hw in hw_types for k in ("baseline", "target") if G.get(f"{hw} {k}")]
    w0 = 28
    def srow(label, vals):
        return label.ljust(w0) + "".join(v.ljust(9) for v in vals)
    hws = []
    for hw, _ in scols:
        if hw not in hws:
            hws.append(hw)
    hdr1 = "".ljust(w0) + "".join(hw.ljust(9 * sum(1 for h, _ in scols if h == hw)) for hw in hws)
    hdr2 = srow("", [".".join(W[k]["version"].split(".")[:2]) for _, k in scols])
    tbl = [hdr1.rstrip(), hdr2.rstrip(), srow("-" * (w0 - 2), ["-" * 7] * len(scols)).rstrip()]
    for label, key, spec in ROWS:
        tbl.append(srow(label, [cell(G[f"{hw} {k}"], key, spec) for hw, k in scols]).rstrip())
    tbl.append(srow("Same cams target/baseline", [
        (fmt(res["paired"][hw]["median_ratio"], "{:.2f}", "x") if k == "target" and res["paired"].get(hw, {}).get("cameras") else "")
        for hw, k in scols]).rstrip())
    tcols = [hw for hw in hw_types if G.get(f"{hw} target")]
    prd = [srow("", tcols).rstrip()]
    for label, key, spec in DETAIL_ROWS[-3:]:
        prd.append(srow(label, [cell(G[f"{hw} target"], key, spec) for hw in tcols]).rstrip())
    healthy = ", ".join(f"{hw} {G[f'{hw} target']['healthy_cameras']}" for hw in tcols)
    slack = "\n".join([
        f"*Cloud DVR by camera type{grp}: {bv} vs {tv}* :bar_chart:", "",
        "```", *tbl, "```", "",
        f"*PRD targets on {tv}* (cameras with healthy uplinks: {healthy})",
        "```", *prd, "```", "",
        "*Takeaways*", "• <fill in 2-4 takeaways from report.md>", "",
        f"_Sample: {tv} from {W['target']['start'][:10]} to {W['target']['end'][:10]}; "
        f"{bv} baseline from {W['baseline']['start'][:10]} to {W['baseline']['end'][:10]}. Only cameras that uploaded footage are counted._",
    ])
    return "\n".join(lines) + "\n", slack + "\n"


if __name__ == "__main__":
    main()
