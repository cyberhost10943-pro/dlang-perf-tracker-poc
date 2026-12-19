#!/usr/bin/env python3
"""Measure D compiler performance and binary sizes for DLang PoC tracking.

Zero third-party dependencies. Default invocation matches the simple PoC contract:
    python scripts/measure.py

Optional flags enable multi-run median sampling, appending to docs/data.json,
and generating a Markdown comparison report against a baseline JSON entry.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def resolve_compiler_info(compiler: str) -> dict[str, Any]:
    """Locate the compiler binary, follow symlinks, and read its version/size."""
    resolved = shutil.which(compiler)
    if resolved is None:
        raise FileNotFoundError(
            f"Compiler '{compiler}' not found on PATH. "
            "Install DMD or run via GitHub Actions (dlang-community/setup-dlang@v1)."
        )

    real_path = Path(os.path.realpath(resolved))
    compiler_size = real_path.stat().st_size if real_path.is_file() else None

    version_proc = subprocess.run(
        [resolved, "--version"],
        capture_output=True,
        text=True,
        check=True,
    )
    first_line = (version_proc.stdout or version_proc.stderr).strip().splitlines()
    version = first_line[0] if first_line else "unknown"

    return {
        "compiler_path": resolved,
        "compiler_version": version,
        "compiler_binary_size_bytes": compiler_size,
    }


def measure_benchmark(
    compiler_path: str,
    source_path: Path,
    runs: int,
    warmup: int,
) -> dict[str, Any]:
    """Compile a D source file with warmup + repeated runs and collect metrics."""
    if not source_path.is_file():
        raise FileNotFoundError(f"Benchmark source file not found: {source_path}")

    if runs < 1:
        raise ValueError("--runs must be >= 1")
    if warmup < 0:
        raise ValueError("--warmup must be >= 0")

    exe_suffix = ".exe" if os.name == "nt" else ""
    timings_ms: list[float] = []
    binary_size_bytes = 0

    with tempfile.TemporaryDirectory(prefix="dlang_perf_") as tmp_dir:
        out_bin = Path(tmp_dir) / f"{source_path.stem}_bin{exe_suffix}"
        cmd = [compiler_path, str(source_path), f"-of={out_bin}"]

        for _ in range(warmup):
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)

        for _ in range(runs):
            if out_bin.exists():
                out_bin.unlink()
            start = time.perf_counter()
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            timings_ms.append(elapsed_ms)
            binary_size_bytes = out_bin.stat().st_size

    median_ms = round(statistics.median(timings_ms), 2)
    stdev_ms = round(statistics.stdev(timings_ms), 2) if len(timings_ms) > 1 else 0.0

    return {
        "source": source_path.as_posix(),
        "runs": runs,
        "warmup": warmup,
        "compile_time_ms": median_ms,
        "compile_time_min_ms": round(min(timings_ms), 2),
        "compile_time_max_ms": round(max(timings_ms), 2),
        "compile_time_stdev_ms": stdev_ms,
        "binary_size_bytes": binary_size_bytes,
    }


def load_history(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError(f"Expected a JSON array in {path}, got {type(data).__name__}")
    return data


def append_history(history_path: Path, entry: dict[str, Any], max_entries: int = 500) -> None:
    """Append entry to docs/data.json (replacing duplicate entry for same full SHA if present)."""
    history = load_history(history_path)
    full_commit = entry.get("commit_full")

    if full_commit and full_commit != "local":
        history = [item for item in history if item.get("commit_full") != full_commit]

    history.append(entry)
    if len(history) > max_entries:
        history = history[-max_entries:]

    history_path.parent.mkdir(parents=True, exist_ok=True)
    with history_path.open("w", encoding="utf-8") as fh:
        json.dump(history, fh, indent=2)
        fh.write("\n")


def format_delta(current: float | int | None, baseline: float | int | None, unit: str) -> str:
    if current is None or baseline is None or baseline == 0:
        return "n/a"
    diff = current - baseline
    pct = (diff / baseline) * 100.0
    sign = "+" if diff > 0 else ""
    if isinstance(current, float) or isinstance(baseline, float):
        return f"{sign}{diff:.2f} {unit} ({sign}{pct:.1f}%)"
    return f"{sign}{diff:,} {unit} ({sign}{pct:.1f}%)"


def build_markdown_report(
    entry: dict[str, Any],
    baseline: dict[str, Any] | None = None,
    noise_threshold_pct: float = 5.0,
) -> str:
    """Render a clean Markdown summary suitable for GitHub PR comments."""
    lines = [
        "### DLang Performance Check",
        "",
        f"- **Commit:** `{entry['commit']}`",
        f"- **Compiler:** `{entry.get('compiler_version', 'unknown')}`",
    ]
    if baseline:
        lines.append(f"- **Baseline commit:** `{baseline.get('commit', 'unknown')}`")
    lines.append("")

    if baseline:
        lines.append("| Metric | Baseline | PR | Delta |")
        lines.append("| --- | ---: | ---: | ---: |")
        lines.append(
            f"| `hello.d` compile time (median) | {baseline.get('compile_time_ms', 'n/a')} ms | "
            f"{entry['compile_time_ms']} ms | "
            f"{format_delta(entry['compile_time_ms'], baseline.get('compile_time_ms'), 'ms')} |"
        )
        base_bin_size = baseline.get("binary_size_bytes")
        base_bin_str = f"{base_bin_size:,} B" if isinstance(base_bin_size, int) else "n/a"
        lines.append(
            f"| `hello.d` binary size | {base_bin_str} | "
            f"{entry['binary_size_bytes']:,} B | "
            f"{format_delta(entry['binary_size_bytes'], base_bin_size, 'B')} |"
        )
        if entry.get("compiler_binary_size_bytes") is not None:
            b_comp = baseline.get("compiler_binary_size_bytes")
            b_str = f"{b_comp:,} B" if isinstance(b_comp, int) else "n/a"
            lines.append(
                f"| `dmd` compiler binary size | {b_str} | "
                f"{entry['compiler_binary_size_bytes']:,} B | "
                f"{format_delta(entry['compiler_binary_size_bytes'], b_comp, 'B')} |"
            )
    else:
        lines.append("| Metric | Value |")
        lines.append("| --- | ---: |")
        lines.append(f"| `hello.d` compile time (median) | {entry['compile_time_ms']} ms |")
        lines.append(f"| `hello.d` binary size | {entry['binary_size_bytes']:,} B |")
        if entry.get("compiler_binary_size_bytes") is not None:
            lines.append(f"| `dmd` compiler binary size | {entry['compiler_binary_size_bytes']:,} B |")

    # Add per-benchmark breakdown when more than one benchmark was measured.
    benchmarks = entry.get("benchmarks", {})
    if len(benchmarks) > 1:
        base_benchmarks = (baseline or {}).get("benchmarks", {})
        lines.extend(["", "#### All Benchmarks", ""])
        if baseline:
            lines.append("| Benchmark | Baseline (ms) | PR (ms) | Compile Delta | Binary Size |")
            lines.append("| --- | ---: | ---: | ---: | ---: |")
            for name, stats in benchmarks.items():
                base_time = base_benchmarks.get(name, {}).get("compile_time_ms")
                base_str = f"{base_time}" if base_time is not None else "n/a"
                lines.append(
                    f"| `{name}` | {base_str} | {stats['compile_time_ms']} | "
                    f"{format_delta(stats['compile_time_ms'], base_time, 'ms')} | "
                    f"{stats['binary_size_bytes']:,} B |"
                )
        else:
            lines.append("| Benchmark | Compile Time (median) | Spread (min–max) | Binary Size |")
            lines.append("| --- | ---: | ---: | ---: |")
            for name, stats in benchmarks.items():
                lines.append(
                    f"| `{name}` | {stats['compile_time_ms']} ms | "
                    f"{stats['compile_time_min_ms']}–{stats['compile_time_max_ms']} ms | "
                    f"{stats['binary_size_bytes']:,} B |"
                )

    if baseline and baseline.get("compile_time_ms"):
        pct_change = (
            (entry["compile_time_ms"] - baseline["compile_time_ms"])
            / baseline["compile_time_ms"]
            * 100.0
        )
        if pct_change > noise_threshold_pct:
            lines.extend([
                "",
                f"> **Warning:** `hello.d` median compile time increased by **{pct_change:.1f}%** "
                f"(above {noise_threshold_pct:.1f}% threshold). Check for noise before concluding a regression.",
            ])

    return "\n".join(lines) + "\n"


def load_baseline(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if isinstance(data, list):
        return data[-1] if data else None
    if isinstance(data, dict):
        return data
    raise ValueError(f"Unsupported JSON shape in baseline file {path}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Measure D compile time, output binary size, and compiler binary size."
    )
    parser.add_argument(
        "--compiler",
        default="dmd",
        help="D compiler executable name or path (default: dmd).",
    )
    parser.add_argument(
        "--benchmarks",
        nargs="+",
        default=["benchmarks/hello.d", "benchmarks/templates.d"],
        help="One or more D source files to compile and measure.",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=5,
        help="Number of timed runs per benchmark (default: 5, median reported).",
    )
    parser.add_argument(
        "--warmup",
        type=int,
        default=1,
        help="Number of untimed warmup runs per benchmark (default: 1).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("result.json"),
        help="Path to write the JSON measurement entry (default: result.json).",
    )
    parser.add_argument(
        "--append",
        type=Path,
        default=None,
        help="Optional history JSON file (e.g. docs/data.json) to append the entry to.",
    )
    parser.add_argument(
        "--compare",
        type=Path,
        default=None,
        help="Optional baseline JSON file (single entry or history array) for delta reporting.",
    )
    parser.add_argument(
        "--markdown-out",
        type=Path,
        default=None,
        help="Optional path to write the Markdown summary report.",
    )
    parser.add_argument(
        "--noise-threshold",
        type=float,
        default=5.0,
        help="Percentage compile-time increase threshold for warning note (default: 5.0).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    compiler_info = resolve_compiler_info(args.compiler)

    benchmarks_data: dict[str, dict[str, Any]] = {}
    for bench_str in args.benchmarks:
        bench_path = Path(bench_str)
        if not bench_path.is_file():
            # Allow missing optional default benchmarks if caller only kept hello.d
            if bench_str == "benchmarks/templates.d" and len(args.benchmarks) > 1:
                continue
            raise FileNotFoundError(f"Benchmark file not found: {bench_path}")
        benchmarks_data[bench_path.name] = measure_benchmark(
            compiler_path=compiler_info["compiler_path"],
            source_path=bench_path,
            runs=args.runs,
            warmup=args.warmup,
        )

    if not benchmarks_data:
        raise RuntimeError("No benchmark files were measured.")

    primary_name = "hello.d" if "hello.d" in benchmarks_data else next(iter(benchmarks_data))
    primary = benchmarks_data[primary_name]

    commit_full = os.environ.get("GITHUB_SHA", "local")
    entry: dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "commit": commit_full[:7],
        "commit_full": commit_full,
        "compiler_version": compiler_info["compiler_version"],
        "compiler_binary_size_bytes": compiler_info["compiler_binary_size_bytes"],
        "primary_benchmark": primary_name,
        "compile_time_ms": primary["compile_time_ms"],
        "compile_time_stdev_ms": primary["compile_time_stdev_ms"],
        "binary_size_bytes": primary["binary_size_bytes"],
        "benchmarks": benchmarks_data,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as fh:
        json.dump(entry, fh, indent=2)
        fh.write("\n")

    if args.append is not None:
        append_history(args.append, entry)

    baseline = load_baseline(args.compare) if args.compare is not None else None
    report = build_markdown_report(entry, baseline, noise_threshold_pct=args.noise_threshold)
    if args.markdown_out is not None:
        args.markdown_out.parent.mkdir(parents=True, exist_ok=True)
        args.markdown_out.write_text(report, encoding="utf-8")

    print("Measured:", json.dumps({
        "commit": entry["commit"],
        "compile_time_ms": entry["compile_time_ms"],
        "binary_size_bytes": entry["binary_size_bytes"],
        "compiler_binary_size_bytes": entry["compiler_binary_size_bytes"],
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
