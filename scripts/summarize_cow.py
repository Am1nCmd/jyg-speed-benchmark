#!/usr/bin/env python3
"""Aggregate multi-run Lighthouse JSONs into $GITHUB_STEP_SUMMARY and GitHub Pages JSON data."""

import datetime
import json
import os
import pathlib
import re
import shutil
import statistics
import sys
from urllib.parse import urlparse

ROOT = pathlib.Path(__file__).resolve().parent.parent
REPORTS = ROOT / "reports_cow"
DOCS = ROOT / "docs" / "company-of-wellness"
DATA_DIR = DOCS / "data"
RUNS_DIR = DOCS / "runs"
HTML_REPORTS_DIR = DOCS / "reports"

SITES = [
    ("home", "Homepage", "www.companyofwellness.com/?country=SG"),
    ("collection-weight", "Collection: Weight Management", "www.companyofwellness.com/collections/weight-management?country=SG"),
    ("product-triple-b", "Product: Triple B", "www.companyofwellness.com/products/triple-b?country=SG"),
    ("blog-hub", "Blog Hub: News", "www.companyofwellness.com/blogs/news?country=SG"),
    ("article-gut-health", "Article: Gut Health", "www.companyofwellness.com/blogs/news/what-s-real-when-it-comes-to-gut-health?country=SG"),
]

CATEGORIES = [
    ("performance", "performance"),
    ("accessibility", "accessibility"),
    ("best-practices", "best_practices"),
    ("seo", "seo"),
]

SKIP_DISPLAY_MODES = {"manual", "notApplicable", "informative"}

# Plain-English causes ("Why it matters") and actionable remediation ("How to fix")
AUDIT_GUIDE = {
    # Performance
    "render-blocking-resources": {
        "why": "Browsers must finish downloading these stylesheets and scripts before drawing the top of the page, leaving visitors looking at a blank screen.",
        "howto": "Defer non-critical JavaScript (such as sliders, Maps, and lightbox popups), inline tiny above-the-fold CSS, and trim Google Fonts weights loaded in <head>.",
    },
    "server-response-time": {
        "why": "The web server takes too long to send the first HTML byte, usually because public homepage HTML is rebuilt dynamically by Shopify on every cold visit.",
        "howto": "Enable Cloudflare HTML page caching or full-page caching for logged-out visitors while bypassing wp-admin, login cookies, and booking/contact form submissions.",
    },
    "redirects": {
        "why": "Visitors landing on the initial URL are bounced to another address before downloading begins, adding a full wasted network round-trip on mobile data.",
        "howto": "Point DNS, Cloudflare rules, and canonical Shopify Home/Site URL settings directly to the final destination domain without multi-hop www redirects.",
    },
    "unused-javascript": {
        "why": "Heavy scripts from sliders, tracking tags, or page builders are downloaded and parsed even when features are unused on initial load.",
        "howto": "Delay marketing/heatmap tags (Hotjar, TikTok, Facebook Pixel) until first scroll or consent, remove unused slider scripts, and unload page-specific plugins from the homepage.",
    },
    "unused-css-rules": {
        "why": "Large theme and plugin stylesheets force phones to download and process styling rules for widgets that do not appear on the homepage.",
        "howto": "Enable unused-CSS trimming or per-page asset unloading in your performance plugin on staging and verify accordion/mobile-menu styling carefully.",
    },
    "modern-image-formats": {
        "why": "Older PNG and JPG banner files are much heavier to transfer on mobile networks than WebP or AVIF equivalents.",
        "howto": "Convert homepage hero banners, background photos, and thumbnails to compressed WebP/AVIF while keeping originals backed up.",
    },
    "uses-optimized-images": {
        "why": "Uncompressed photos force visitors to download redundant image bytes without visible quality gain.",
        "howto": "Re-export or compress photos at ~80-85% visual quality through Shopify CDN image sizing / re-exporting before upload to Shopify Files.",
    },
    "uses-responsive-images": {
        "why": "Desktop-sized images are being sent to small mobile screens and shrunk down in CSS, wasting bandwidth and decoding time.",
        "howto": "Serve properly scaled responsive image sizes (`srcset` matching display width) rather than full-resolution originals inside thumbnails and banners.",
    },
    "offscreen-images": {
        "why": "Images far below the initial screen compete for mobile bandwidth alongside the top hero image.",
        "howto": "Enable lazy loading (`loading=\"lazy\"`) on images below the fold, while keeping top hero/banner images excluded so the main picture paints immediately.",
    },
    "lcp-lazy-loaded": {
        "why": "Lazy loading delays the main above-the-fold hero image until layout scripts run, sharply hurting Largest Contentful Paint.",
        "howto": "Remove lazy loading on the main top hero image (`fetchpriority=\"high\"`, `loading=\"eager\"`) so browsers fetch it immediately.",
    },
    "prioritize-lcp-image": {
        "why": "The browser discovers or fetches the main hero picture late instead of prioritizing it right away.",
        "howto": "Add a preload link or `fetchpriority=\"high\"` attribute to the main homepage hero image and avoid hiding it behind delayed slider JS.",
    },
    "largest-contentful-paint-element": {
        "why": "Identifies the exact headline or hero banner that determines when visitors feel the page has loaded.",
        "howto": "Keep the highlighted hero element lightweight, un-lazy-loaded, preloaded when an image, and free from blocking CSS/JS overlays.",
    },
    "mainthread-work-breakdown": {
        "why": "The phone processor spends several seconds parsing scripts and styling instead of responding smoothly to scrolling and taps.",
        "howto": "Break up oversized script bundles, defer analytics/ads tags until after first interaction, and avoid heavy animations above the fold.",
    },
    "bootup-time": {
        "why": "Slow JavaScript execution stalls page interactivity and causes high Total Blocking Time on mid-range smartphones.",
        "howto": "Inspect the slowest scripts listed below: avoid combining everything into one giant JS file, delay heatmaps/widgets, and trim heavy animations.",
    },
    "third-party-summary": {
        "why": "External ad pixels, heatmaps, or embed players execute on the main thread and lock user taps during load.",
        "howto": "Defer third-party marketing pixels (TikTok, Facebook, Hotjar) via consent/scroll triggers and use click-to-load facades for maps or video embeds.",
    },
    "third-party-facades": {
        "why": "Embedded external widgets (such as YouTube players or Maps) load dozens of files before the user ever interacts with them.",
        "howto": "Replace upfront embeds with lightweight preview thumbnails that only load the full player or map when clicked.",
    },
    "uses-rel-preconnect": {
        "why": "Connecting to external hosts mid-load costs extra DNS and TLS round-trips before assets can start downloading.",
        "howto": "Keep third-party origins to a minimum and add `rel=\"preconnect\"` hints only for essential origins used immediately at load.",
    },
    "font-display": {
        "why": "Webfonts block text from appearing while font files download, leaving headlines invisible during slow mobile loads.",
        "howto": "Self-host clean WOFF2 font files and set `font-display: swap` so fallback text appears immediately.",
    },
    "uses-long-cache-ttl": {
        "why": "Short or zero browser cache headers force repeat visitors to re-download the same assets on every page view.",
        "howto": "Configure long static-asset cache lifetimes (at least 30-365 days via Cloudflare or server headers) for versioned JS, CSS, fonts, and images.",
    },
    "dom-size": {
        "why": "Too many nested page builder containers increase memory usage and slow layout recalculation on phones.",
        "howto": "Simplify nested Lumin theme wrapper sections, trim excessive Judge.me/widget markup inside sliders, and reduce inline SVG/hidden DOM loops.",
    },
    "total-byte-weight": {
        "why": "A multi-megabyte homepage takes seconds to transfer over 4G mobile data and increases cellular drop-offs.",
        "howto": "Trim total page weight toward < 2 MB by optimizing heavy banners, removing duplicate sliders/videos, and deferring optional scripts.",
    },
    "unminified-css": {
        "why": "Uncompressed CSS files contain comments and whitespace that bloat stylesheet downloads.",
        "howto": "Enable CSS minification in your Shopify theme assets cleanly on staging.",
    },
    "unminified-javascript": {
        "why": "Unminified JS wastes mobile download bytes and slows script parsing.",
        "howto": "Ensure theme/plugin scripts load minified builds (`.min.js`) or enable JS minification cleanly.",
    },
    "legacy-javascript": {
        "why": "Polyfills written for very old browsers add extra JavaScript overhead for modern phones and laptops.",
        "howto": "Update older plugins/themes and avoid shipping unnecessary legacy polyfill bundles where supported.",
    },
    "unsized-images": {
        "why": "Images without explicit width and height cause the page layout to jump around once photos finish downloading.",
        "howto": "Ensure Shopify/page-builder image widgets output explicit `width` and `height` HTML attributes.",
    },
    "bf-cache": {
        "why": "Pages ineligible for Back/Forward Cache must reload completely when a visitor presses Back on their browser.",
        "howto": "Avoid `unload` listeners, clean up `no-store` cache directives on public pages, and keep connections tidy before navigation.",
    },
    "uses-text-compression": {
        "why": "Some third-party app scripts (such as the Atome price-divider script) are served uncompressed over mobile connections, transferring redundant text bytes.",
        "howto": "Review third-party Shopify App Embeds (Atome PayLater, Forms, Monster Upsells, AiCartMax) and unload unused embeds from templates where they are not needed.",
    },
    # SEO
    "robots-txt": {
        "why": "Unrecognized or invalid syntax inside `robots.txt` can confuse search-engine crawlers reading indexing rules.",
        "howto": "Inspect line 31+ of `robots.txt` (often a Cloudflare managed `Content-Signal` directive or custom rule); remove or adjust non-standard lines in Cloudflare / Shopify Admin / Cloudflare.",
    },
    "link-text": {
        "why": "Generic anchor text like 'Read More' or 'Click Here' gives Google zero context about the destination page topic.",
        "howto": "Replace generic button labels with descriptive text (e.g., 'Read Pico Laser guide') or add screen-reader context inside your post cards.",
    },
    "crawlable-anchors": {
        "why": "Empty or JavaScript-only `<a>` links without real destinations prevent search crawlers and assistive tools from following links reliably.",
        "howto": "Use real `href` URLs on navigation links, or use semantic `<button>` elements for lightbox/modal close controls instead of anchor tags without `href`.",
    },
    # Accessibility
    "color-contrast": {
        "why": "Low contrast between text and background colors makes headings and buttons hard to read outdoors or for low-vision visitors.",
        "howto": "Darken text or add subtle dark overlays behind white text over hero photos until contrast reaches at least 4.5:1 (3:1 for large headings).",
    },
    "heading-order": {
        "why": "Skipping heading levels (such as jumping from H2 straight to H5) confuses screen-reader navigation and blurs page structure.",
        "howto": "Keep headings sequential (`H1 -> H2 -> H3`) inside Shopify sections and card blocks (`h2`/`h3` typography classes instead of `h4`/`h5`) so levels never skip.",
    },
    "meta-viewport": {
        "why": "Locking pinch-to-zoom (`user-scalable=no` or `maximum-scale=1`) prevents mobile users with low vision from enlarging small text.",
        "howto": "Update the theme viewport `<meta name=\"viewport\">` tag to remove `user-scalable=no` and allow zooming up to `maximum-scale=5`.",
    },
    "link-name": {
        "why": "Icon-only links or carousel arrows with no text label appear blank to screen readers.",
        "howto": "Add clear `aria-label` attributes or hidden descriptive text inside icon links, social buttons, and slider arrows.",
    },
    "aria-command-name": {
        "why": "Interactive slider controls lacking accessible names leave keyboard and screen-reader users unsure what clicking does.",
        "howto": "Add descriptive `aria-label` text (e.g. 'Previous slide', 'Next slide') on custom carousel button divs or convert them to proper `<button>` controls.",
    },
    "aria-required-children": {
        "why": "A container marked `role=\"list\"` contains helper wrapper elements that violate ARIA list structure.",
        "howto": "Clean up custom theme slider/carousel loop markup or override the container role if slider JS inserts notification/wrapper divs inside `role=\"list\"`.",
    },
    "frame-title": {
        "why": "Embedded `<iframe>` maps or widgets without a `title` attribute cannot be identified by assistive tools.",
        "howto": "Add a clear `title=\"Outlet location map\"` (or equivalent label) to every `<iframe>` embed on the homepage.",
    },
    "list": {
        "why": "HTML `<ul>`/`<ol>` lists must contain only `<li>` items directly; carousel wrappers inserted directly inside `<ul>` break semantic lists.",
        "howto": "Use `<div>` instead of `<ul>` for owl-carousel wrappers or ensure direct children are `<li>` items.",
    },
    "listitem": {
        "why": "`<li>` elements appear outside a valid parent `<ul>` or `<ol>` list container.",
        "howto": "Wrap orphaned `<li>` elements in a matching list tag or switch the carousel item markup to standard `<div>` cards.",
    },
    "link-in-text-block": {
        "why": "Links inside paragraphs rely only on subtle color difference without underlines, making them invisible to color-blind visitors.",
        "howto": "Keep underlines visible (`text-decoration: underline`) on inline text links (such as Terms & Privacy Policy links) or ensure >= 3:1 contrast with surrounding text.",
    },
    "target-size": {
        "why": "Small or closely packed touch buttons on mobile screens are easy to mistap with a thumb.",
        "howto": "Ensure mobile buttons, footer links, and pagination controls have comfortable tap height/spacing (at least 24-48px touch area).",
    },
    # Best Practices
    "deprecations": {
        "why": "Loaded scripts call browser APIs scheduled for removal, which risks future browser compatibility bugs.",
        "howto": "Update older plugins/themes and identify whether warnings come from Cloudflare challenge/bot scripts or bundled theme JS.",
    },
    "errors-in-console": {
        "why": "Failed network requests (`HTTP 403/404`) or JavaScript runtime exceptions break tracking reliability and lower site quality.",
        "howto": "Inspect the failing endpoints listed below (e.g. server-side analytics/GTM proxy endpoints returning HTTP 403) and fix routing or Cloudflare WAF exceptions.",
    },
    "third-party-cookies": {
        "why": "External ad and analytics pixels rely on third-party cookies that modern browsers are phasing out or blocking.",
        "howto": "Audit marketing tags (Google Ads, TikTok, Facebook, chat widgets) and migrate essential tracking to first-party or consented loading.",
    },
    "inspector-issues": {
        "why": "Chrome DevTools flagged browser compatibility, cookie, or resource policy warnings during page load.",
        "howto": "Review the flagged ad/cookie/CORS sources listed below and align cookie attributes (`SameSite=None; Secure`) or remove unused trackers.",
    },
    "valid-source-maps": {
        "why": "Large first-party JavaScript bundles lack `.map` files, making production errors harder for maintainers to debug.",
        "howto": "Optional code hygiene fix: configure build tools or caching plugins not to expose broken sourceMap comments without maps.",
    },
    "image-size-responsive": {
        "why": "Displayed images are stretched larger than their natural file resolution, making logos or icons look blurry on Retina phones.",
        "howto": "Upload crisp 2x/SVG logos and icons large enough to match their rendered dimensions across high-DPI screens.",
    },
}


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
        p = urlparse(str(raw_url))
    except Exception:
        return str(raw_url)[:54]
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


def strip_md_links(text):
    """Clean Lighthouse markdown description text into concise plain text."""
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s


def format_example(item):
    """Extract a concise, sanitized resource/DOM/SEO/console clue from a Lighthouse detail item."""
    if not isinstance(item, dict):
        return None
    # SEO robots.txt line error
    if "line" in item and "message" in item:
        idx = f"Line {item['index']}: " if item.get("index") else ""
        return f"{idx}{item.get('message')} (`{str(item.get('line', ''))[:60]}`)"
    # SEO link-text failure
    if "text" in item and "href" in item:
        return f"\"{(item.get('text') or '').strip()[:36]}\" -> {clean_url(item['href'])}"
    # Best Practices console error
    if "description" in item and isinstance(item.get("sourceLocation"), dict):
        src = clean_url(item["sourceLocation"].get("url", ""))
        desc = str(item.get("description", ""))[:90]
        return f"{desc} ({src})" if src else desc
    # Best Practices deprecation warning
    if "value" in item and isinstance(item.get("source"), dict):
        src = clean_url(item["source"].get("url", ""))
        val = str(item.get("value", "")).split(". Please ")[0][:84]
        return f"{val} ({src})" if src else val
    # Best Practices inspector cookie/issue
    if "issueType" in item and isinstance(item.get("subItems"), dict):
        sub = item["subItems"].get("items") or []
        urls = [clean_url(si["url"]) for si in sub if isinstance(si, dict) and si.get("url")][:2]
        if urls:
            return f"{item['issueType']}: " + ", ".join(urls)
    # DOM size statistics
    if "statistic" in item and isinstance(item.get("value"), dict):
        val = item["value"].get("value")
        return f"{item['statistic']}: {val}"
    # Main-thread work breakdown
    if "groupLabel" in item and isinstance(item.get("duration"), (int, float)):
        return f"{item['groupLabel']}: {round(item['duration']):,} ms"
    # Bootup JS time
    if item.get("url") and isinstance(item.get("total"), (int, float)):
        return f"{clean_url(item['url'])} ({round(item['total']):,} ms CPU)"
    # Third-party summary entity
    if item.get("entity"):
        blk = item.get("blockingTime") or 0
        mt = item.get("mainThreadTime") or 0
        if blk >= 1:
            return f"{item['entity']} ({round(blk):,} ms blocking)"
        if mt >= 1:
            return f"{item['entity']} ({round(mt):,} ms main thread)"
        return str(item["entity"])
    # Standard resource opportunity item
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
    # Accessibility / DOM node element
    node = item.get("node")
    if isinstance(node, dict):
        txt = (node.get("snippet") or node.get("nodeLabel") or "").strip().replace("\n", " ")
        if txt:
            return txt[:68] + ("..." if len(txt) > 68 else "")
    return None


def extract_findings(rep_json, limit=8):
    """Extract sorted actionable causes, affected examples, and How-To guidance from a median run."""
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
                    if len(examples) >= 5:
                        break
            item_count = len(items) if isinstance(items, list) else 0
            guide = AUDIT_GUIDE.get(aid, {})
            why_txt = guide.get("why") or strip_md_links(a.get("description", ""))
            howto_txt = guide.get("howto") or "Review the affected resources or elements listed below in your Shopify theme, plugins, or caching setup."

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
                    "why": why_txt,
                    "howto": howto_txt,
                    "examples": examples,
                },
            })

        rows.sort(key=lambda r: r["sort_key"])
        findings[out_key] = [r["data"] for r in rows[:limit]]
        counts[out_key] = len(rows)

    return findings, counts


def pick_median_run(scored_runs):
    """Choose the (json, path) entry whose performance score matches the median."""
    if not scored_runs:
        return None, None
    ordered = sorted(scored_runs, key=lambda pair: pair[0])
    chosen = ordered[len(ordered) // 2]
    return chosen[1], chosen[2]


def copy_median_html(rep_fp, run_id, slug, dev):
    """Copy Lighthouse's official PageSpeed-style HTML report for the median run into docs/reports/."""
    if not rep_fp:
        return None
    name = rep_fp.name
    candidates = []
    if name.endswith(".report.json"):
        candidates.append(rep_fp.with_name(name[:-len(".report.json")] + ".report.html"))
    elif name.endswith(".json"):
        candidates.append(rep_fp.with_suffix(".html"))
        candidates.append(rep_fp.with_name(name[:-len(".json")] + ".report.html"))
    src = next((c for c in candidates if c.exists()), None)
    if not src:
        return None
    dest_dir = HTML_REPORTS_DIR / str(run_id)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_name = f"{slug}-{dev}.html"
    shutil.copy2(src, dest_dir / dest_name)
    return f"reports/{run_id}/{dest_name}"


def collect_site(slug, name, domain, run_id="local"):
    """Collect Mobile and Desktop multi-run stats, median HTML links, and diagnostics for a site."""
    site_dir = REPORTS / slug
    devices = {}
    lh_version = None
    fetch_times = []
    for dev in ("mobile", "desktop"):
        report_files = sorted(site_dir.glob(f"{dev}-run-*.report.json")) if site_dir.exists() else []
        files = report_files or (sorted(site_dir.glob(f"{dev}-run-*.json")) if site_dir.exists() else [])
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
            valid_jsons.append((score_100, j, fp))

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

            clean_run_stem = fp.stem.replace(".report", "")
            item = {
                "run": clean_run_stem,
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

        rep_run, rep_fp = pick_median_run(valid_jsons)
        report_html_rel = copy_median_html(rep_fp, run_id, slug, dev)
        findings, finding_counts = extract_findings(rep_run)
        cat_stats = {
            k: calc_stat(vals, 1.0, 0)
            for k, vals in cat_scores.items()
            if vals
        }

        devices[dev] = {
            "ok_runs": ok_count,
            "fail_runs": fail_count,
            "report_html": report_html_rel,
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
    lines.append("# Company of Wellness — Automated Lighthouse Benchmark")
    lines.append("")
    lines.append(
        f"- **Measured (UTC):** `{payload['measured_at_utc']}` | "
        f"**Total completed tests:** `{payload['total_ok_runs']} / {payload['total_ok_runs'] + payload['total_fail_runs']}` | "
        f"**Lighthouse:** `{payload['lighthouse_version']}`"
    )
    if payload.get("pages_url"):
        lines.append(f"- **Client Web Dashboard (no login needed):** {payload['pages_url']}")
    if payload.get("release_url"):
        lines.append(f"- **Permanent Cold Archive (.zip):** {payload['release_url']}")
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


def prune_old_html_reports(keep_ids):
    """Keep interactive HTML reports for the most recent runs on GitHub Pages."""
    if not HTML_REPORTS_DIR.exists():
        return
    keep_set = {str(x) for x in keep_ids if x}
    for sub in sorted(HTML_REPORTS_DIR.iterdir()):
        if sub.is_dir() and sub.name not in keep_set:
            shutil.rmtree(sub, ignore_errors=True)


def main():
    run_id = os.environ.get("GH_RUN_ID", "local")
    repo = os.environ.get("GH_REPO", "Am1nCmd/jyg-speed-benchmark")
    owner = repo.split("/")[0].lower() if "/" in repo else "am1ncmd"
    repo_name = repo.split("/")[1] if "/" in repo else repo
    pages_url = f"https://{owner}.github.io/{repo_name}/company-of-wellness/"
    run_url = f"https://github.com/{repo}/actions/runs/{run_id}" if run_id != "local" else None
    release_url = f"https://github.com/{repo}/releases/tag/cow-run-{run_id}" if run_id != "local" else None

    sites_data = [collect_site(slug, name, domain, run_id) for slug, name, domain in SITES]
    total_ok = sum(s["mobile"]["ok_runs"] + s["desktop"]["ok_runs"] for s in sites_data)
    total_fail = sum(s["mobile"]["fail_runs"] + s["desktop"]["fail_runs"] for s in sites_data)
    versions = sorted({s["lighthouse_version"] for s in sites_data if s["lighthouse_version"]})
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    month_label = datetime.datetime.now(datetime.timezone.utc).strftime("%B %Y")

    payload = {
        "run_id": run_id,
        "run_url": run_url,
        "release_url": release_url,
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
        "release_url": release_url,
        "file": f"runs/{run_id}.json",
    })
    idx_path.write_text(json.dumps(history[:36], indent=2) + "\n", encoding="utf-8")
    prune_old_html_reports([h.get("run_id") for h in history[:12]])

    write_step_summary(payload, os.environ.get("GITHUB_STEP_SUMMARY"))
    print(f"Wrote dashboard data: {total_ok} OK runs, {total_fail} failed runs.")
    if total_ok == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
