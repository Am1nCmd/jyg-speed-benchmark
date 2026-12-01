# JYG Websites — Automated Lighthouse Benchmark

Public, read-only automated speed, SEO, accessibility, and best-practices monitoring across the five Jean Yip Group public WordPress homepages:

- **Jean Yip Group** — `https://jeanyipgroup.com/`
- **Cheryl W** — `https://cherylw.com.sg/`
- **JY Medical Aesthetics** — `https://jymedicalaesthetics.com/`
- **Oriental Hair Solutions** — `https://orientalhairsolutions.com/`
- **6 Elements** — `https://www.6elementshairspa.com/`

## Live Results (No Login Needed)

- **Public Web Dashboard:** https://am1ncmd.github.io/jyg-speed-benchmark/
- **Automated Test Runs (GitHub Actions):** https://github.com/Am1nCmd/jyg-speed-benchmark/actions

## How Testing Works

- Each run tests all 5 public homepages **5 times on Mobile** and **5 times on Desktop** (**50 Lighthouse 12 tests total** per cycle) across **Performance, Accessibility, Best Practices, and SEO**.
- Both the **median** and full **`[min to max]`** spread are recorded separately for Mobile (`n=5`) and Desktop (`n=5`) so a single fast or slow load does not skew results, alongside top diagnostic causes and resource clues from the median run.
- All checks are **100% read-only** against public URLs. No WordPress logins, private data, or live site modifications are performed here.
