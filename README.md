# dlang-perf-tracker-poc

A lightweight proof-of-concept for the DLang [**Performance Regression Publisher**](https://dlang.github.io/GSoC/gsoc-2026/perf_reg_test.html#performance-regression-publisher) project. It automates compiling D benchmark programs with DMD in GitHub Actions, posts PR comparison summaries, stores historical metrics in JSON, and plots trends on a zero-cost GitHub Pages dashboard.

> **Live Dashboard:** `https://cyberhost10943-pro.github.io/dlang-perf-tracker-poc/`  
> *(Enable GitHub Pages in **Settings → Pages → Deploy from a branch → `main` / `/docs`** after pushing.)*

---

## Problem Statement

Compiler changes in `dlang/dmd` can unintentionally slow down compilation, bloat output binaries, or grow the compiler executable itself. Reviewers need fast, automated signal showing **PR vs. baseline** deltas on every pull request, alongside **historical trend charts** on `main` to pinpoint the exact commit responsible for any regression.

This PoC demonstrates that end-to-end loop in minimal, readable code before scaling up to dedicated benchmark runners and full D project suites.

---

## Architecture

```mermaid
flowchart LR
    PR["Pull Request"] --> GHA["GitHub Actions (perf-check.yml)"]
    Main["Push to main"] --> GHA
    GHA --> Setup["Install DMD (setup-dlang@v1)"]
    Setup --> Measure["scripts/measure.py\n(warmup + median timing + binary sizes)"]
    Measure -->|PR event| Comment["Sticky PR Comment\n(PR vs. baseline delta)"]
    Measure -->|push to main| Data["Append to docs/data.json\n([skip ci] commit)"]
    Data --> Pages["GitHub Pages Dashboard\n(docs/index.html + Chart.js)"]
```

### Project Structure

```text
dlang-perf-tracker-poc/
├── .github/
│   └── workflows/
│       └── perf-check.yml   # CI automation: measure, comment on PR, append history on main
├── benchmarks/
│   ├── hello.d              # Minimal baseline D program
│   └── templates.d          # Lightweight template-heavy compile-time sample
├── scripts/
│   └── measure.py           # Zero-dependency measurement, history append, and Markdown report CLI
├── docs/                    # GitHub Pages root
│   ├── index.html           # Chart.js trend dashboard with light/dark support
│   └── data.json            # Historical performance log
├── .gitignore
└── README.md
```

---

## What It Measures

`scripts/measure.py` (standard library only, Python 3.10+) collects:

- **Compile time (median ms)** across repeated runs (`--runs 5`, `--warmup 1`) with min/max/stdev recorded to expose runner noise.
- **Output binary size (bytes)** for `hello.d` and `templates.d` (compiled inside a temp directory so the workspace stays clean).
- **Compiler binary size (bytes)** by resolving `dmd` through symlinks with `os.path.realpath`.
- **Compiler version string** and **commit SHA / UTC timestamp**.

Top-level fields (`compile_time_ms`, `binary_size_bytes`) track `hello.d` directly, while the nested `benchmarks` object holds per-file metrics so new workloads can be added without breaking the dashboard schema.

---

## Milestone 1 Design Note: JSON + GitHub Pages vs. Dedicated Backend

| Factor | JSON in Git + GitHub Pages (This PoC) | Dedicated DB + Backend (e.g. Postgres/SQLite + API) |
| --- | --- | --- |
| **Hosting cost** | Zero (free on GitHub) | Requires server/VPS & maintenance |
| **Auditability** | Full `git log` / diff history of every data point | Requires separate audit logging / backups |
| **Setup complexity** | One workflow file + static HTML | Auth, schema migrations, ingestion API, TLS |
| **Write contention & scale** | Weak under high PR concurrency (handled via rebase + `max_entries`) | Strong; handles thousands of runs & complex queries |
| **Benchmark stability** | Shared GitHub runners have timing variance | Ideal with pinned bare-metal runners & isolated hardware |

**Why start with JSON + GitHub Pages?**  
For a PoC and early milestone, it eliminates infrastructure overhead, keeps every measurement reviewable in Git, and gives mentors a working live dashboard immediately. Once the benchmark suite expands to large D projects (e.g. Dub packages, Phobos builds) and high-frequency PRs, the JSON schema cleanly translates to a database table or time-series store behind the exact same `measure.py` producer.

### Security Note for Production (`dlang/dmd`)

In this PoC, `actions/github-script` posts PR comments directly for **same-repo** pull requests. For untrusted **fork** pull requests in production, comment posting should be split into a separate `workflow_run` workflow so that code from a fork never runs with a write-scoped `GITHUB_TOKEN`.

---

## Local Usage

With Python 3.10+ and DMD installed:

```bash
# Default measurement (writes result.json)
python scripts/measure.py

# Append a measurement to docs/data.json
python scripts/measure.py --append docs/data.json

# Compare against existing history and save a Markdown PR summary
python scripts/measure.py --compare docs/data.json --markdown-out pr-comment.md

# Preview the dashboard locally
python -m http.server -d docs 8000
```

Then open `http://localhost:8000` in your browser.

---

## Next Steps Toward the Full System

1. **True merge-base A/B runs on PRs** — build both the PR commit and its merge base on the *same* runner back-to-back to cancel out VM noise.
2. **Expanded benchmark suite** — add popular D packages, DMD self-compilation time, compiler memory footprint, and test suite runtime.
3. **Statistical regression gating** — replace the fixed 5% threshold warning with repeat-run variance checks (e.g. Mann–Whitney U or Welch's t-test).
4. **Fork-safe PR commenting** — move comment publishing to a `workflow_run` job reading uploaded JSON artifacts.
5. **Dedicated runner & storage backend** — migrate from GitHub-hosted runners and `docs/data.json` once concurrency or retention outgrows Git history.
