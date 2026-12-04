"""Compare embedding models on YOUR files, so the choice (bge-m3 vs nomic-embed-text
vs ...) rests on measurements instead of reputation.

    python -m search.bench --root ~/Documents --cases bench_cases.json \
        --models bge-m3 nomic-embed-text --max-files 300

bench_cases.json:  [{"query": "رزومه من", "expect": ["resume", "cv"]},
                    {"query": "rent agreement with the landlord", "expect": ["contract"]}]

A query counts as found when a result's file name (or folder) contains any of the
``expect`` strings. Each model gets its own throw-away index; your real index is
not touched. Reports hit@1, hit@5, MRR, build time and query latency.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import tempfile
import time
from pathlib import Path

import search.semantic as semantic


def _rank_of(paths: list[str], expect: list[str]) -> int | None:
    wanted = [e.casefold() for e in expect]
    for rank, path in enumerate(paths, start=1):
        haystack = path.casefold()
        if any(w in haystack for w in wanted):
            return rank
    return None


async def evaluate(model: str, root: str, cases: list[dict], max_files: int, use_dense: bool = True) -> dict:
    saved_db = semantic.DB_PATH
    with tempfile.TemporaryDirectory() as temp:
        semantic.DB_PATH = Path(temp) / "bench.sqlite"
        semantic._FTS_OK.clear()
        semantic._FTS_CHECKED.clear()
        try:
            started = time.perf_counter()
            built = await semantic.build_index(root=root, model=model, force=True, max_files=max_files)
            build_seconds = time.perf_counter() - started
            ranks, latencies = [], []
            for case in cases:
                t0 = time.perf_counter()
                result = await semantic.hybrid_retrieve(
                    case["query"], root=root, model=model, top_k=10, per_file=1,
                    auto_index=False, use_dense=use_dense,
                )
                latencies.append(time.perf_counter() - t0)
                ranks.append(_rank_of([c["path"] for c in result["chunks"]], case.get("expect", [])))
        finally:
            semantic.DB_PATH = saved_db
    n = max(1, len(cases))
    return {
        "model": model,
        "mode": built.get("mode"),
        "files": built.get("indexed_files"),
        "chunks": built.get("chunks_written"),
        "build_s": round(build_seconds, 1),
        "hit@1": sum(1 for r in ranks if r == 1) / n,
        "hit@5": sum(1 for r in ranks if r and r <= 5) / n,
        "mrr": sum(1 / r for r in ranks if r) / n,
        "query_ms": round(statistics.median(latencies) * 1000) if latencies else 0,
        "misses": [c["query"] for c, r in zip(cases, ranks) if r is None],
    }


def _table(rows: list[dict]) -> str:
    head = f"{'model':26} {'mode':8} {'files':>6} {'build s':>8} {'hit@1':>6} {'hit@5':>6} {'MRR':>6} {'query ms':>9}"
    lines = [head, "-" * len(head)]
    for r in rows:
        lines.append(f"{r['model']:26} {str(r['mode']):8} {r['files']:>6} {r['build_s']:>8} "
                     f"{r['hit@1']:>6.2f} {r['hit@5']:>6.2f} {r['mrr']:>6.2f} {r['query_ms']:>9}")
    return "\n".join(lines)


def _list_files(root: str, count: int) -> None:
    """Print real file names so you can write benchmark questions about YOUR files."""
    from search.common import resolve_root
    files, _ = semantic._scan_searchable_files(resolve_root(root), 600)
    print(f"Newest {count} readable files in {root}. Write a question about a few of them in your own\n"
          "words (Persian or English) and put part of the file name in \"expect\":\n")
    for path in files[:count]:
        print("  ", path.name, "   ->", path.parent.name)


async def _main(args) -> None:
    if args.list_files:
        _list_files(args.root, args.list_files)
        return
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    rows = []
    for model in args.models:
        print(f"-> {model} ...", flush=True)
        rows.append(await evaluate(model, args.root, cases, args.max_files))
    rows.append(await evaluate("keyword-only", args.root, cases, args.max_files, use_dense=False)
                | {"model": f"{args.models[0]} (BM25 only)"})
    print("\n" + _table(rows))
    if all(r["hit@5"] == 0 for r in rows):
        print("\nNo question matched any file name, so this run says NOTHING about the models.\n"
              "Check the \"expect\" words in your cases file (use --list-files to see real names).")
    for r in rows:
        if r["misses"]:
            print(f"\n{r['model']} missed: " + "; ".join(r["misses"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", default="home")
    parser.add_argument("--cases", default="bench_cases.example.json")
    parser.add_argument("--list-files", type=int, default=0, metavar="N",
                        help="just print N real file names to help you write questions")
    parser.add_argument("--models", nargs="+", default=["bge-m3", "nomic-embed-text"])
    parser.add_argument("--max-files", type=int, default=300)
    asyncio.run(_main(parser.parse_args()))
