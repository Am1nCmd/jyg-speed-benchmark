#!/usr/bin/env python3
"""Aggregate multi-run Lighthouse JSONs into $GITHUB_STEP_SUMMARY and GitHub Pages JSON data."""

import datetime
import json
import os
import pathlib
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports"
DOCS = ROOT / "docs"
DATA_DIR = DOCS / "data"
RUNS_DIR = DOCS / "runs"

SITES = [
    ("jeanyipgroup", "Jean Yip Group", "jeanyipgroup.com"),
    ("cherylw", "Cheryl W", "cherylw.com.sg"),
    ("jymedicalaesthetics", "JY Medical Aesthetics", "jymedicalaesthetics.com"),
    ("orientalhairsolutions", "Oriental Hair Solutions", "orientalhairsolutions.com"),
    ("6elements", "6 Elements", "6elementshairspa.com"),
]


def calc_stat(vals, scale=1.0, nd=2):
    cleaned = sorted(round(v * scale, nd) for v in vals if isinstance(v, (int, float)))
    if not cleaned:
        return None
    med = round(statistics.median(cleaned), nd)
    return {
        "median": int(med) if nd == 0 else med,
        "min": int(cleaned[0]) if nd == 0 else cleaned[0],
        "max": int(cleaned[-1]) if nd == 0 else cleaned[-1],
        "n": len(cleaned),
        "values": [int(x) if nd == 0 else x for x in cleaned],
    }


def fmt(st, suffix="", dec=2):
    if not st:
        return "N/A"
    m = f"{st['median']}" if dec == 0 else f"{st['median']:.{dec}f}"
    lo = f"{st['min']}" if dec == 0 else f"{st['min']:.{dec}f}"
    hi = f"{st['max']}" if dec == 0 else f"{st['max']:.{dec}f}"
    if lo == hi:
        return f"{m}{suffix} (identical x{st['n']})"
    return f"{m}{suffix} [{lo}–{hi}]"


def collect_site(slug, name, domain):
    site_dir = REPORTS / slug
    devices = {}
    lh_version = None
    fetch_times = []
    for dev in ("mobile", "desktop"):
        files = sorted(site_dir.glob(f"{dev}-run-*.json")) if site_dir.exists() else []
        raw = {
            "score": [],
            "fcp_s": [],
            "lcp_s": [],
            "cls": [],
            "tbt_ms": [],
            "si_s": [],
            "ttfb_ms": [],
            "mb": [],
        }
        run_items = []
        ok_count = 0
        fail_count = 0
        for fp in files:
            try:
                j = json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                fail_count += 1
                continue
            if j.get("runtimeError"):
                fail_count += 1
                continue
            lh_version = lh_version or j.get("lighthouseVersion")
            if j.get("fetchTime"):
                fetch_times.append(j["fetchTime"])
            aud = j.get("audits", {})
            sc = (j.get("categories", {}).get("performance") or {}).get("score")
            if sc is None:
                fail_count += 1
                continue
            ok_count += 1
            score_100 = sc * 100.0
            fcp_ms = (aud.get("first-contentful-paint") or {}).get("numericValue")
            lcp_ms = (aud.get("largest-contentful-paint") or {}).get("numericValue")
            cls_v = (aud.get("cumulative-layout-shift") or {}).get("numericValue")
            tbt_ms = (aud.get("total-blocking-time") or {}).get("numericValue")
            si_ms = (aud.get("speed-index") or {}).get("numericValue")
            ttfb_ms = (aud.get("server-response-time") or {}).get("numericValue")
            tb = (aud.get("total-byte-weight") or {}).get("numericValue")

            raw["score"].append(score_100)
            raw["fcp_s"].append(fcp_ms / 1000.0 if fcp_ms is not None else None)
            raw["lcp_s"].append(lcp_ms / 1000.0 if lcp_ms is not None else None)
            raw["cls"].append(cls_v)
            raw["tbt_ms"].append(tbt_ms)
            raw["si_s"].append(si_ms / 1000.0 if si_ms is not None else None)
            raw["ttfb_ms"].append(ttfb_ms)
            raw["mb"].append(tb / 1048576.0 if tb is not None else None)

            run_items.append({
                "run": fp.stem,
                "score": round(score_100),
                "fcp_s": round(fcp_ms / 1000.0, 2) if fcp_ms is not None else None,
                "lcp_s": round(lcp_ms / 1000.0, 2) if lcp_ms is not None else None,
                "cls": round(cls_v, 3) if cls_v is not None else None,
                "tbt_ms": round(tbt_ms) if tbt_ms is not None else None,
                "si_s": round(si_ms / 1000.0, 2) if si_ms is not None else None,
                "ttfb_ms": round(ttfb_ms) if ttfb_ms is not None else None,
                "mb": round(tb / 1048576.0, 2) if tb is not None else None,
            })

        devices[dev] = {
            "ok_runs": ok_count,
            "fail_runs": fail_count,
            "runs": run_items,
            "score": calc_stat(raw["score"], 1.0, 0),
            "fcp_s": calc_stat(raw["fcp_s"], 1.0, 2),
            "lcp_s": calc_stat(raw["lcp_s"], 1.0, 2),
            "cls": calc_stat(raw["cls"], 1.0, 3),
            "tbt_ms": calc_stat(raw["tbt_ms"], 1.0, 0),
            "si_s": calc_stat(raw["si_s"], 1.0, 2),
            "ttfb_ms": calc_stat(raw["ttfb_ms"], 1.0, 0),
            "mb": calc_stat(raw["mb"], 1.0, 2),
        }

    return {
        "slug": slug,
        "name": name,
        "domain": domain,
        "lighthouse_version": lh_version or "12",
        "fetch_range": [min(fetch_times), max(fetch_times)] if fetch_times else [],
        "mobile": devices["mobile"],
        "desktop": devices["desktop"],
    }


def write_step_summary(payload, summary_path):
    lines = []
    lines.append("# JYG Websites — Automated Speed Benchmark")
    lines.append("")
    lines.append(
        f"- **Measured (UTC):** `{payload['measured_at_utc']}` | "
        f"**Total completed tests:** `{payload['total_ok_runs']} / {payload['total_ok_runs'] + payload['total_fail_runs']}` | "
        f"**Lighthouse:** `{payload['lighthouse_version']}`"
    )
    if payload.get("pages_url"):
        lines.append(f"- **Client Web Dashboard (no login needed):** {payload['pages_url']}")
    lines.append("")
    lines.append("## Summary Scorecard (Median of 5 Runs per Device)")
    lines.append("")
    lines.append("| Website | Mobile Score | Mobile Hero (LCP) | Mobile Freeze (TBT) | Mobile Size | Desktop Score | Desktop Hero (LCP) | Desktop Size |")
    lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
    for s in payload["sites"]:
        m, d = s["mobile"], s["desktop"]
        lines.append(
            f"| **{s['name']}** (`{s['domain']}`) | "
            f"**{fmt(m['score'], '/100', 0)}** | {fmt(m['lcp_s'], ' s', 2)} | {fmt(m['tbt_ms'], ' ms', 0)} | {fmt(m['mb'], ' MB', 2)} | "
            f"**{fmt(d['score'], '/100', 0)}** | {fmt(d['lcp_s'], ' s', 2)} | {fmt(d['mb'], ' MB', 2)} |"
        )
    lines.append("")
    for dev_key, title in (("mobile", "Mobile Detail (5 Runs Each)"), ("desktop", "Desktop Detail (5 Runs Each)")):
        lines.append(f"## {title}")
        lines.append("")
        lines.append("| Website | Score /100 | First Visual (FCP) | Main Picture (LCP) | Screen Jump (CLS) | Freeze Time (TBT) | Speed Index | Server Wait (TTFB) | Download |")
        lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
        for s in payload["sites"]:
            dv = s[dev_key]
            lines.append(
                f"| **{s['name']}** | {fmt(dv['score'], '', 0)} | {fmt(dv['fcp_s'], ' s', 2)} | "
                f"{fmt(dv['lcp_s'], ' s', 2)} | {fmt(dv['cls'], '', 3)} | {fmt(dv['tbt_ms'], ' ms', 0)} | "
                f"{fmt(dv['si_s'], ' s', 2)} | {fmt(dv['ttfb_ms'], ' ms', 0)} | {fmt(dv['mb'], ' MB', 2)} |"
            )
        lines.append("")

    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
    else:
        print("\n".join(lines))


def main():
    run_id = os.environ.get("GH_RUN_ID", "local")
    repo = os.environ.get("GH_REPO", "Am1nCmd/jyg-speed-benchmark")
    owner = repo.split("/")[0].lower() if "/" in repo else "am1ncmd"
    repo_name = repo.split("/")[1] if "/" in repo else repo
    pages_url = f"https://{owner}.github.io/{repo_name}/"
    run_url = f"https://github.com/{repo}/actions/runs/{run_id}" if run_id != "local" else None

    sites_data = [collect_site(slug, name, domain) for slug, name, domain in SITES]
    total_ok = sum(s["mobile"]["ok_runs"] + s["desktop"]["ok_runs"] for s in sites_data)
    total_fail = sum(s["mobile"]["fail_runs"] + s["desktop"]["fail_runs"] for s in sites_data)
    versions = sorted({s["lighthouse_version"] for s in sites_data if s["lighthouse_version"]})
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    month_label = datetime.datetime.now(datetime.timezone.utc).strftime("%B %Y")

    payload = {
        "run_id": run_id,
        "run_url": run_url,
        "pages_url": pages_url,
        "measured_at_utc": now_utc,
        "period_label": month_label,
        "trigger": os.environ.get("GH_EVENT", "manual"),
        "lighthouse_version": ", ".join(versions) or "12",
        "total_ok_runs": total_ok,
        "total_fail_runs": total_fail,
        "sites": sites_data,
    }

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "latest.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    (RUNS_DIR / f"{run_id}.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    # Update runs/index.json newest first
    idx_path = RUNS_DIR / "index.json"
    history = []
    if idx_path.exists():
        try:
            history = json.loads(idx_path.read_text(encoding="utf-8"))
        except Exception:
            history = []
    history = [h for h in history if str(h.get("run_id")) != str(run_id)]
    history.insert(0, {
        "run_id": run_id,
        "measured_at_utc": now_utc,
        "period_label": month_label,
        "total_ok_runs": total_ok,
        "run_url": run_url,
        "file": f"runs/{run_id}.json",
    })
    idx_path.write_text(json.dumps(history[:36], indent=2) + "\n", encoding="utf-8")

    write_step_summary(payload, os.environ.get("GITHUB_STEP_SUMMARY"))
    print(f"Wrote dashboard data: {total_ok} OK runs, {total_fail} failed runs.")
    if total_ok == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
