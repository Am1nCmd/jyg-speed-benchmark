#!/usr/bin/env python3
"""Aggregate multi-run Lighthouse JSONs into $GITHUB_STEP_SUMMARY and GitHub Pages JSON data."""

import datetime
import json
import os
import pathlib
import statistics
import sys
from urllib.parse import urlparse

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

CATEGORIES = [
    ("performance", "performance"),
    ("accessibility", "accessibility"),
    ("best-practices", "best_practices"),
    ("seo", "seo"),
]

SKIP_DISPLAY_MODES = {"manual", "notApplicable", "informative"}


def calc_stat(vals, scale=1.0, nd=2):
    """Return median, min, max, count, and sorted values for numeric samples."""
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
    """Format a stat dict as median [min-max] or identical note."""
    if not st:
        return "N/A"
    m = f"{st['median']}" if dec == 0 else f"{st['median']:.{dec}f}"
    lo = f"{st['min']}" if dec == 0 else f"{st['min']:.{dec}f}"
    hi = f"{st['max']}" if dec == 0 else f"{st['max']:.{dec}f}"
    if lo == hi:
        return f"{m}{suffix} (identical x{st['n']})"
    return f"{m}{suffix} [{lo}–{hi}]"


def clean_url(raw_url):
    """Strip query/hash params (to keep API keys/tokens private) and shorten host/path."""
    try:
        p = urlparse(raw_url)
    except Exception:
        return str(raw_url)[:52]
    host = p.netloc or ""
    path = (p.path or "/").rstrip("/") or "/"
    if not host:
        label = path
    elif path == "/":
        label = host + "/"
    else:
        parts = [seg for seg in path.split("/") if seg]
        if len(parts) > 2:
            label = f"{host}/.../{parts[-1]}"
        else:
            label = f"{host}{path}"
    if len(label) > 54:
        label = label[:26] + "..." + label[-25:]
    return label


def format_example(item):
    """Extract a concise, sanitized resource/DOM clue from a Lighthouse detail item."""
    if not isinstance(item, dict):
        return None
    if item.get("entity"):
        blk = item.get("blockingTime") or 0
        mt = item.get("mainThreadTime") or 0
        if blk >= 1:
            return f"{item['entity']} ({round(blk)} ms blocking)"
        if mt >= 1:
            return f"{item['entity']} ({round(mt)} ms main thread)"
        return str(item["entity"])
    if item.get("url"):
        label = clean_url(item["url"])
        sms = item.get("wastedMs")
        sb = item.get("wastedBytes")
        tb = item.get("totalBytes")
        if isinstance(sms, (int, float)) and sms >= 50:
            return f"{label} (~{round(sms):,} ms)"
        if isinstance(sb, (int, float)) and sb >= 1024:
            return f"{label} (~{round(sb / 1024):,} KiB)"
        if isinstance(tb, (int, float)) and tb >= 1024:
            return f"{label} ({round(tb / 1024):,} KiB)"
        return label
    node = item.get("node")
    if isinstance(node, dict):
        txt = (node.get("snippet") or node.get("nodeLabel") or "").strip().replace("\n", " ")
        if txt:
            return txt[:64] + ("..." if len(txt) > 64 else "")
    return None


def extract_findings(rep_json, limit=8):
    """Extract sorted actionable failures per Lighthouse category from a representative run."""
    if not rep_json:
        return {}, {}
    cats = rep_json.get("categories") or {}
    audits = rep_json.get("audits") or {}
    findings = {}
    counts = {}

    for lh_cat, out_key in CATEGORIES:
        cat_obj = cats.get(lh_cat)
        if not cat_obj:
            continue
        rows = []
        seen = set()
        for ar in cat_obj.get("auditRefs") or []:
            aid = ar.get("id")
            if not aid or aid in seen:
                continue
            grp = ar.get("group")
            if lh_cat == "performance":
                if grp != "diagnostics":
                    continue
            elif grp == "hidden":
                continue
            a = audits.get(aid) or {}
            if a.get("scoreDisplayMode") in SKIP_DISPLAY_MODES:
                continue
            sc = a.get("score")
            if sc is None or sc >= 0.9:
                continue
            seen.add(aid)

            det = a.get("details") or {}
            sms = det.get("overallSavingsMs") or 0
            sb = det.get("overallSavingsBytes") or 0
            items = det.get("items")
            examples = []
            if isinstance(items, list):
                for it in items:
                    ex = format_example(it)
                    if ex and ex not in examples:
                        examples.append(ex)
                    if len(examples) >= 3:
                        break
            item_count = len(items) if isinstance(items, list) else 0
            rows.append({
                "sort_key": (
                    -(sms or 0),
                    -(sb or 0),
                    -(ar.get("weight") or 0),
                    sc,
                ),
                "data": {
                    "id": aid,
                    "title": a.get("title") or aid,
                    "summary": (a.get("displayValue") or "").replace("\u00a0", " "),
                    "score": round(sc * 100),
                    "impact_ms": round(sms) if sms else 0,
                    "impact_kb": round(sb / 1024) if sb else 0,
                    "items_count": item_count,
                    "examples": examples,
                },
            })

        rows.sort(key=lambda r: r["sort_key"])
        findings[out_key] = [r["data"] for r in rows[:limit]]
        counts[out_key] = len(rows)

    return findings, counts


def pick_median_run(scored_runs):
    """Choose the run JSON whose performance score equals (or is closest to) the median."""
    if not scored_runs:
        return None
    ordered = sorted(scored_runs, key=lambda pair: pair[0])
    return ordered[len(ordered) // 2][1]


def collect_site(slug, name, domain):
    """Collect Mobile and Desktop multi-run stats and diagnostics for a single website."""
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
        cat_scores = {out_key: [] for _, out_key in CATEGORIES}
        run_items = []
        valid_jsons = []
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
            cats = j.get("categories", {})
            sc = (cats.get("performance") or {}).get("score")
            if sc is None:
                fail_count += 1
                continue
            ok_count += 1
            score_100 = sc * 100.0
            valid_jsons.append((score_100, j))

            for lh_cat, out_key in CATEGORIES:
                c_sc = (cats.get(lh_cat) or {}).get("score")
                if isinstance(c_sc, (int, float)):
                    cat_scores[out_key].append(c_sc * 100.0)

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

            item = {
                "run": fp.stem,
                "score": round(score_100),
                "fcp_s": round(fcp_ms / 1000.0, 2) if fcp_ms is not None else None,
                "lcp_s": round(lcp_ms / 1000.0, 2) if lcp_ms is not None else None,
                "cls": round(cls_v, 3) if cls_v is not None else None,
                "tbt_ms": round(tbt_ms) if tbt_ms is not None else None,
                "si_s": round(si_ms / 1000.0, 2) if si_ms is not None else None,
                "ttfb_ms": round(ttfb_ms) if ttfb_ms is not None else None,
                "mb": round(tb / 1048576.0, 2) if tb is not None else None,
            }
            for lh_cat, short_key in (
                ("accessibility", "acc"),
                ("best-practices", "bp"),
                ("seo", "seo"),
            ):
                val = (cats.get(lh_cat) or {}).get("score")
                if isinstance(val, (int, float)):
                    item[short_key] = round(val * 100)
            run_items.append(item)

        rep_run = pick_median_run(valid_jsons)
        findings, finding_counts = extract_findings(rep_run)
        cat_stats = {
            k: calc_stat(vals, 1.0, 0)
            for k, vals in cat_scores.items()
            if vals
        }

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
            "categories": cat_stats,
            "findings": findings,
            "finding_counts": finding_counts,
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
    """Append concise multi-category scorecard and top issues to GitHub Step Summary."""
    lines = []
    lines.append("# JYG Websites — Automated Lighthouse Benchmark")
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
    lines.append("| Website | Mobile Perf | Mobile A11y | Mobile BP | Mobile SEO | Mobile LCP | Mobile Size | Desktop Perf | Desktop SEO | Desktop LCP | Desktop Size |")
    lines.append("| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |")
    for s in payload["sites"]:
        m, d = s["mobile"], s["desktop"]
        mc = m.get("categories") or {}
        dc = d.get("categories") or {}
        lines.append(
            f"| **{s['name']}** (`{s['domain']}`) | "
            f"**{fmt(m['score'], '/100', 0)}** | {fmt(mc.get('accessibility'), '', 0)} | {fmt(mc.get('best_practices'), '', 0)} | {fmt(mc.get('seo'), '', 0)} | "
            f"{fmt(m['lcp_s'], ' s', 2)} | {fmt(m['mb'], ' MB', 2)} | "
            f"**{fmt(d['score'], '/100', 0)}** | {fmt(dc.get('seo'), '', 0)} | {fmt(d['lcp_s'], ' s', 2)} | {fmt(d['mb'], ' MB', 2)} |"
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
