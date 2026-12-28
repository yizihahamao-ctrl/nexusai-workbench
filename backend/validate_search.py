"""Run a paired offline evaluation without importing user DB, API keys or cached answers."""
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter


def run():
    os.environ.pop("REDIS_URL", None)
    from backend import benchmark, holdout, retrieval, advanced
    advanced.cross_encoder()
    report = {"timestamp": datetime.now(timezone.utc).isoformat(), "settings": advanced.Options(limit=5).model_dump(),
              "model": "Xenova/bge-reranker-base (ONNX INT8)", "sets": []}
    for name, dataset in (("dev", benchmark), ("holdout", holdout)):
        data, negatives = dataset.DATA, dataset.NEGATIVE
        parts = [dict(doc=i, part=1, page=None, name=t, body=b, embedding=retrieval.encode([b])[0].tobytes())
                 for i, (t,b,*_) in enumerate(data)]
        cases = [(q,t) for t,_,*questions in data for q in questions]
        assert len(set(q for q,_ in cases)|set(negatives)) == len(cases)+len(negatives)
        result = dict(name=name,documents=len(data),negatives=negatives,quality=[])
        for strategy in ["bm25","vector","hybrid","advanced","strict"]:
            rows, rejected, errors, timing = [],[],[],[]
            for q, target in cases+[(q, None) for q in negatives]:
                start = perf_counter()
                if strategy in ("advanced","strict"):
                    trace = advanced.retrieve(q,parts,advanced.Options(limit=5,strict=strategy=="strict"),cached=False)
                    if trace["warning"]:
                        raise RuntimeError(trace["warning"])
                    hits=trace["results"]
                else:
                    hits = retrieval.rank(q,parts,strategy=strategy,limit=5,cached=False)
                timing.append((perf_counter()-start)*1000)
                names=[h["name"] for h in hits]
                if target is None:
                    if not names:
                        rejected.append(q)
                    else:
                        errors.append(dict(question=q,results=names))
                else:
                    rows.append(dict(question=q,expected=target,results=names,rank=names.index(target)+1 if target in names else None))
            n=len(rows)
            stats=dict(strategy=strategy, cases=rows, rejected=rejected, false_hits=errors,
                       top1=sum(r["rank"]==1 for r in rows)/n, recall=sum(bool(r["rank"]) for r in rows)/n,
                       mrr=sum(1/r["rank"] for r in rows if r["rank"])/n,
                       p95=round(sorted(timing)[math.ceil(.95*len(timing))-1],2))
            result["quality"].append(stats)
            print(name, strategy, n, *(round(stats[k],4) for k in ("top1","recall","mrr","p95")),len(rejected),flush=True)
        report["sets"].append(result)
    folder=Path(__file__).resolve().parents[1]/"benchmarks"
    folder.mkdir(exist_ok=True)
    with NamedTemporaryFile("w",dir=folder,delete=False,encoding="utf-8") as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
    Path(f.name).replace(folder/"retrieval-v2.json")


if __name__=="__main__":
    run()
