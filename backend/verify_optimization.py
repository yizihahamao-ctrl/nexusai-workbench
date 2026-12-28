"""Compare full scoring, batch pruning and immediate reuse on identical synthetic queries."""
import json
import math
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter
from datetime import datetime, timezone


def run():
    os.environ.pop("REDIS_URL", None)
    from backend import advanced, benchmark, holdout, retrieval
    advanced.cross_encoder()
    report = dict(timestamp=datetime.now(timezone.utc).isoformat(), sets=[])
    for name, suite in (("dev", benchmark), ("holdout", holdout)):
        parts = [dict(owner="validation", doc=i, part=1, page=None, name=t, body=b,
                      embedding=retrieval.encode([b])[0].astype("<f4").tobytes())
                 for i, (t,b,*_) in enumerate(suite.DATA)]
        questions = [q for _,_,*questions in suite.DATA for q in questions] + suite.NEGATIVE
        times = {k: [] for k in ("full","cold","repeat")}
        totals = dict(skipped=0, computed=0, hits=0)
        for i, q in enumerate(questions):
            advanced.batch_cache.clear()
            retrieval.query_vector.cache_clear()
            retrieval.chunk_counts.cache_clear()
            traces = {}
            # Alternate the baseline position. Repeat always follows a fresh request.
            order = ("full","cold","repeat") if i%2 else ("cold","repeat","full")
            for mode in order:
                start = perf_counter()
                trace = advanced.retrieve(q, parts, advanced.Options(limit=5), cached=mode!="full", prune=mode!="full")
                times[mode].append((perf_counter()-start)*1000)
                if trace["warning"]:
                    raise RuntimeError(trace["warning"])
                traces[mode] = trace
            if not traces["full"]["results"] == traces["cold"]["results"] == traces["repeat"]["results"]:
                raise AssertionError(f"result mismatch: {name} / {q}")
            for key in totals:
                totals[key] += traces["repeat" if key=="hits" else "cold"]["rerank_stats"][key]
        metrics = {key: {f"p{p}":round(sorted(values)[math.ceil(len(values)*p/100)-1],2)
                         for p in (50,95)} for key,values in times.items()}
        row = dict(name=name, verified=len(questions), latency_ms=metrics, batches=totals)
        print(row, flush=True)
        report["sets"].append(row)
    folder = Path(__file__).resolve().parents[1]/"benchmarks"
    folder.mkdir(exist_ok=True)
    with NamedTemporaryFile("w", dir=folder, delete=False, encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    Path(f.name).replace(folder/"optimization.json")


if __name__ == "__main__":
    run()
