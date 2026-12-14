"""Local Deep Search retrieval benchmark. Uses disposable indexes, never the live DB.

Run with an absolute --root. Exact relevance labels use root-relative file paths
in relevant_paths. Legacy expect substrings remain supported, but only for hit/MRR.
No Groq requests are made. RAM/CPU sampling is observational, not a profiler.
"""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from contextlib import closing
import hashlib
import json
import math
import os
import platform
import sqlite3
import statistics
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import psutil
import search.semantic as semantic
from search.common import resolve_root

MIB = 1024 ** 2


def load_cases(path: Path) -> list[dict]:
    cases = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(cases, list) or not cases:
        raise ValueError("Cases must be a nonempty JSON list.")
    for i, case in enumerate(cases, 1):
        if not isinstance(case, dict) or not isinstance(case.get("query"), str) or not case["query"].strip():
            raise ValueError(f"Case {i}: query must be nonempty.")
        keys = [k for k in ("relevant_paths", "expect") if k in case]
        if len(keys) != 1:
            raise ValueError(f"Case {i}: specify exactly one of relevant_paths or expect.")
        values = case[keys[0]]
        if not isinstance(values, list) or not values or not all(isinstance(v, str) and v.strip() for v in values):
            raise ValueError(f"Case {i}: relevance labels must be nonempty strings.")
        if keys[0] == "relevant_paths":
            for value in values:
                p = Path(value)
                if p.is_absolute() or ".." in p.parts:
                    raise ValueError(f"Case {i}: relevant_paths must be relative to --root.")
    return cases


def score_case(case: dict, paths: list[str], root: Path, indexed: set[str]) -> dict:
    # Normalize every path through resolve(): macOS may expose the same location
    # through /var vs /private/var (or another symlinked root).
    root = root.resolve()
    indexed_paths = {str(Path(p).resolve()) for p in indexed}
    retrieved = list(dict.fromkeys(str(Path(p).resolve()) for p in paths))[:10]
    if "relevant_paths" in case:
        relevant = {str((root / p).resolve()) for p in case["relevant_paths"]}
        covered = relevant <= indexed_paths
        hits = [p in relevant for p in retrieved]
        ideal = sum(1 / math.log2(i + 2) for i in range(min(10, len(relevant))))
        exact = {
            "precision@5": sum(hits[:5]) / 5,
            "recall@10": sum(hits) / len(relevant),
            "ndcg@10": sum(1 / math.log2(i + 2) for i, hit in enumerate(hits) if hit) / ideal,
        }
    else:
        wanted = [v.casefold() for v in case["expect"]]
        def match(path):
            return any(v in path.casefold() for v in wanted)
        covered = any(match(p) for p in indexed_paths)
        hits = [match(p) for p in retrieved]
        exact = {}
    rank = next((i for i, hit in enumerate(hits, 1) if hit), None)
    return {
        "covered": covered,
        "hit@1": int(rank == 1),
        "hit@5": int(rank is not None and rank <= 5),
        "mrr": 1 / rank if rank else 0,
        **exact,
    }


def aggregate(scores: list[dict]) -> dict:
    covered = [s for s in scores if s["covered"]]
    result = {"cases": len(scores), "covered_cases": len(covered),
              "uncovered_cases": len(scores) - len(covered)}
    for metric in ("hit@1", "hit@5", "mrr", "precision@5", "recall@10", "ndcg@10"):
        vals = [s[metric] for s in covered if metric in s]
        result[metric] = round(statistics.mean(vals), 4) if vals else None
    return result


class Resources:
    """Sample Python and local Ollama processes separately, including children
    named ollama. RSS sums can double-count shared pages. CPU 100% = one core.
    System available-memory delta includes unrelated processes.
    """
    def __init__(self):
        self.stop_event = threading.Event()
        self.processes = {}
        self.samples = []
        self.error = None
        self.baseline_available = psutil.virtual_memory().available

    def _sample(self):
        rss = {"python": 0, "ollama": 0}
        cpu = {"python": 0.0, "ollama": 0.0}
        seen = set()
        for p in psutil.process_iter(["pid", "name"]):
            group = "python" if p.pid == os.getpid() else (
                "ollama" if "ollama" in (p.info.get("name") or "").casefold() else None)
            if group is None:
                continue
            try:
                key = (p.pid, p.create_time())
                proc = self.processes.setdefault(key, p)
                rss[group] += proc.memory_info().rss
                cpu[group] += proc.cpu_percent(interval=None)
                seen.add(key)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        self.processes = {k: v for k, v in self.processes.items() if k in seen}
        self.samples.append((rss, cpu, psutil.virtual_memory().available))

    def _run(self):
        try:
            while not self.stop_event.wait(0.25):
                self._sample()
        except Exception as exc:
            self.error = type(exc).__name__

    def __enter__(self):
        self._sample()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop_event.set()
        self.thread.join()
        self._sample()

    def report(self):
        out = {"samples": len(self.samples), "sample_interval_s": 0.25,
               "sampling_error": self.error}
        for group in ("python", "ollama"):
            out[group] = {
                "baseline_rss_mib": round(self.samples[0][0][group] / MIB, 1),
                "peak_sampled_rss_mib": round(max(s[0][group] for s in self.samples) / MIB, 1),
                "mean_sampled_cpu_pct": round(statistics.mean(s[1][group] for s in self.samples[1:]), 1) if len(self.samples) > 1 else None,
                "peak_sampled_cpu_pct": round(max(s[1][group] for s in self.samples[1:]), 1) if len(self.samples) > 1 else None,
            }
        out["system_available_baseline_mib"] = round(self.baseline_available / MIB, 1)
        out["system_available_min_mib"] = round(min(s[2] for s in self.samples) / MIB, 1)
        return out


def _index_paths() -> set[str]:
    with closing(sqlite3.connect(semantic.DB_PATH)) as conn:
        return {str(Path(row[0]).resolve()) for row in conn.execute("SELECT path FROM semantic_files")}


def _index_bytes() -> int:
    return sum(p.stat().st_size for p in semantic.DB_PATH.parent.glob("bench.sqlite*") if p.is_file())


async def _queries(model, root, cases, indexed, repeats, use_dense):
    first_latencies, warm_latencies, scores, modes = [], [], [], Counter()
    with Resources() as resources:
        for i, case in enumerate(cases, 1):
            for repeat in range(repeats):
                t0 = time.perf_counter()
                result = await semantic.hybrid_retrieve(
                    case["query"], root=str(root), model=model, top_k=10, per_file=1,
                    auto_index=False, refresh_stale=False, use_dense=use_dense,
                )
                ms = (time.perf_counter() - t0) * 1000
                modes[result["mode"]] += 1
                if repeat == 0:
                    first_latencies.append(ms)
                    scores.append(score_case(case, [c["path"] for c in result["chunks"]], root, indexed))
                else:
                    warm_latencies.append(ms)
    return {
        **aggregate(scores),
        "query_modes": dict(modes),
        "first_query_ms": round(first_latencies[0], 1),
        "query_ms": round(statistics.median(first_latencies), 1),
        "repeat_query_median_ms": round(statistics.median(warm_latencies), 1) if warm_latencies else None,
        "uncovered_case_numbers": [i for i, s in enumerate(scores, 1) if not s["covered"]],
        "missed_covered_case_numbers": [i for i, s in enumerate(scores, 1) if s["covered"] and not s["mrr"]],
        "query_resources": resources.report(),
    }


async def evaluate(model, root, cases, max_files, repeats=2, include_baseline=False):
    root = resolve_root(root)
    saved_db = semantic.DB_PATH
    with tempfile.TemporaryDirectory(prefix="deep-search-bench-") as temp:
        semantic.DB_PATH = Path(temp) / "bench.sqlite"
        try:
            with Resources() as resources:
                t0 = time.perf_counter()
                built = await semantic.build_index(root=str(root), model=model, force=True, max_files=max_files)
                build_seconds = time.perf_counter() - t0
            indexed = _index_paths()
            size = _index_bytes()
            row = {
                "model": model, "effective_model": built.get("model"), "mode": built.get("mode"),
                "files": len(indexed), "chunks": built.get("chunks_written"),
                "indexed_corpus_sha256": hashlib.sha256(json.dumps(sorted(indexed), ensure_ascii=False).encode("utf-8")).hexdigest(),
                "build_s": round(build_seconds, 2), "index_bytes": size,
                "scan_complete": built.get("scan_complete"), "scan_truncated": built.get("scan_truncated"),
                "reported_scan_error_count": len(built.get("errors", [])),
                "build_resources": resources.report(),
            }
            row.update(await _queries(model, root, cases, indexed, repeats, True))
            row["valid_hybrid_run"] = bool(
                built.get("mode") == "hybrid" and semantic._norm_model(built.get("model")) == semantic._norm_model(model)
                and row["query_modes"] == {"hybrid": len(cases) * repeats}
                and row["covered_cases"] > 0
            )
            if include_baseline:
                row["bm25_baseline"] = {
                    "model": "BM25 only", "shared_index_from": model,
                    "files": len(indexed),
                    **await _queries(model, root, cases, indexed, repeats, False),
                }
            return row
        finally:
            semantic._FTS_OK.pop(str(semantic.DB_PATH), None)
            semantic._FTS_CHECKED.discard(str(semantic.DB_PATH))
            semantic.DB_PATH = saved_db


def _list_files(root: str, count: int):
    files, scan = semantic._scan_searchable_files(resolve_root(root), max(600, count))
    base = resolve_root(root)
    for path in files[:count]:
        print(path.relative_to(base))


async def _main(args):
    root = resolve_root(args.root)
    if not root.is_dir():
        raise SystemExit("Search root does not exist or is not a directory.")
    if args.list_files:
        _list_files(str(root), args.list_files)
        return
    if urlparse(semantic.OLLAMA_URL).hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("Benchmark requires a loopback Ollama URL; no files will be sent remotely.")
    cases = load_cases(Path(args.cases))
    have = set(await semantic.installed_models(ttl=0))
    missing = [m for m in args.models if semantic._norm_model(m) not in have]
    if missing:
        raise SystemExit("Missing local embedding model(s) or Ollama unavailable: " + ", ".join(missing))
    rows = []
    baseline = None
    for model in args.models:
        print(f"Benchmarking {model} ...", flush=True)
        row = await evaluate(model, str(root), cases, args.max_files, args.repeats, include_baseline=baseline is None)
        baseline = row.pop("bm25_baseline", baseline)
        rows.append(row)
    comparable = len({r["indexed_corpus_sha256"] for r in rows}) == 1 and len({tuple(r["uncovered_case_numbers"]) for r in rows}) == 1
    report = {
        "comparison_ready": comparable and all(r["valid_hybrid_run"] for r in rows),
        "same_indexed_paths_and_case_coverage": comparable,
        "hardware": {"os": platform.platform(), "architecture": platform.machine(),
                     "logical_cpus": psutil.cpu_count(), "physical_ram_mib": round(psutil.virtual_memory().total / MIB)},
        "case_count": len(cases), "exact_label_cases": sum("relevant_paths" in c for c in cases),
        "max_files": args.max_files, "repeats": args.repeats,
        "results": rows, "bm25_baseline": baseline,
        "notes": ["Only covered cases enter quality scores. Legacy substring labels support hit/MRR only.",
                  "First query is after index build, not a forced cold model start.",
                  "RAM/CPU are sampled estimates; Ollama RSS is not total Metal/unified memory.",
                  "Use a quiet Mac, fixed corpus, and repeat in reverse model order for fair comparisons.",
                  "This measures retrieval, not the Groq-powered query planner or final chat answer."],
    }
    output = json.dumps(report, ensure_ascii=False, indent=2)
    print(output)
    if args.output:
        dest = Path(args.output)
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Exclusive create: never overwrite an existing report or production database.
        with dest.open("x", encoding="utf-8") as handle:
            handle.write(output + "\n")
        print(f"Report saved: {dest}")
    if not report["comparison_ready"]:
        raise SystemExit("Model run incomplete/fell back, no covered cases, or unequal indexed paths/coverage; do not rank models.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="home")
    parser.add_argument("--cases", default="bench_cases.example.json")
    parser.add_argument("--list-files", type=int, default=0)
    parser.add_argument("--models", nargs="+", default=["bge-m3", "nomic-embed-text"])
    parser.add_argument("--max-files", type=int, default=300)
    parser.add_argument("--repeats", type=int, default=2)
    parser.add_argument("--output")
    args = parser.parse_args()
    if not 1 <= args.max_files <= 5000 or not 1 <= args.repeats <= 10 or args.list_files < 0:
        parser.error("Use max-files 1..5000, repeats 1..10, list-files >= 0.")
    asyncio.run(_main(args))
