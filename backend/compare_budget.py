"""Factorial comparison on known synthetic cases, without DB or remote services."""
import json
import os
from pathlib import Path

os.environ.pop("REDIS_URL", None)
from backend import advanced, holdout, retrieval

CONFIGS = ((8, .80), (12, .80), (8, .65), (12, .65))


def run():
    parts = [
        dict(owner="budget-eval", doc=i, part=1, page=None, name=name, body=body,
             embedding=retrieval.encode([body])[0].astype("<f4").tobytes())
        for i, (name, body, *_) in enumerate(holdout.DATA)
    ]
    cases = [(question, name) for name, _, *qs in holdout.DATA for question in qs]
    cases.extend((q, None) for q in holdout.NEGATIVE)
    rows = []
    for i, (question, target) in enumerate(cases):
        ranks = []
        for budget, floor in CONFIGS:
            opts = advanced.Options(limit=5, candidate_limit=budget, relative_floor=floor)
            trace = advanced.retrieve(question, parts, opts)
            if trace["warning"]:
                raise RuntimeError(trace["warning"])
            names = [hit["name"] for hit in trace["results"]]
            ranks.append((names.index(target)+1 if target in names else 0) if target else int(not names))
        rows.append(dict(question=question, target=target, outcomes=ranks))
        if i % 20 == 19:
            print(i+1, flush=True)
    positives = [r["outcomes"] for r in rows if r["target"]]
    negatives = [r["outcomes"] for r in rows if not r["target"]]
    summary = []
    for j, (budget, floor) in enumerate(CONFIGS):
        ranks = [r[j] for r in positives]
        summary.append(dict(budget=budget, floor=floor, hits=sum(map(bool, ranks)),
            top1=ranks.count(1), mrr=round(sum(1/r for r in ranks if r)/len(ranks), 5),
            rejected=sum(r[j] for r in negatives),
            gains=sum(bool(r[j]) and not r[0] for r in positives),
            losses=sum(bool(r[0]) and not r[j] for r in positives)))
    print(summary)
    dest = Path(__file__).resolve().parents[1] / "benchmarks/budget.json"
    dest.write_text(json.dumps(dict(limit=5, positives=len(positives), negatives=len(negatives),
        summary=summary, cases=rows), ensure_ascii=False, indent=2)+"\n", encoding="utf-8")


if __name__ == "__main__":
    run()
