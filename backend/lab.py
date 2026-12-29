"""Read-only retrieval comparisons. Neither chats nor temporary chunks are persisted."""
from functools import lru_cache
from time import perf_counter
from typing import Literal

from fastapi import HTTPException
from pydantic import Field
from sqlalchemy import select, func

from backend import advanced, retrieval


class Experiment(advanced.Options):
    text: str = Field(min_length=1, max_length=300)
    corpus: Literal["demo","mine","replay"] = "demo"
    controlled: bool = False
    doc: int | None = Field(default=None, ge=1)
    chunk_size: int = Field(default=320, ge=120, le=480)
    overlap: int = Field(default=40, ge=0, le=100)


def temporary(rows, owner, size=320, overlap=40, structured=False, known=()):
    embeddings = {p["body"]:p["embedding"] for p in known}
    parts = []
    for key, name, body in rows:
        for number, (page,text) in enumerate(retrieval.split(body, size, overlap, structured=structured),1):
            parts.append(dict(doc=key, owner=owner, name=name, body=text, page=page, part=number))
            if len(parts)>250:
                raise HTTPException(400, "实验超过 250 个片段，请增大分块长度、减小重叠或选择较短的文档。")
    missing = list(dict.fromkeys(p["body"] for p in parts if p["body"] not in embeddings))
    if missing:
        # 与正式索引一样按文档编码，避免改变分批量化语境。
        for key, _, _ in rows:
            texts = list(dict.fromkeys(p["body"] for p in parts if p["doc"]==key and p["body"] not in embeddings))
            if texts:
                embeddings.update((s, v.astype("<f4").tobytes()) for s,v in zip(texts, retrieval.encode(texts)))
    for p in parts:
        p["embedding"]=embeddings[p["body"]]
    return parts


@lru_cache(maxsize=2)
def examples(corpus="demo"):
    if corpus == "replay":
        from backend.holdout import DATA
    else:
        from backend.benchmark import DATA
    rows = [(i+1,t,b) for i,(t,b,*_) in enumerate(DATA)]
    return rows, temporary(rows, corpus)


def compare(q, engine, docs, owner):
    start = perf_counter()
    text = q.text.strip()
    if not text:
        raise HTTPException(400, "请输入问题")
    if q.corpus!="mine":
        if q.doc is not None:
            raise HTTPException(400, "示例库不接受个人文档编号")
        rows, legacy = examples(q.corpus)
        scope = q.corpus
    else:
        scope = owner
        where = docs.c.owner == owner
        if q.doc is not None:
            where = where & (docs.c.id == q.doc)
        with engine.connect() as db:
            total = db.scalar(select(func.sum(func.length(docs.c.content))).where(where))
            if (total or 0)>25000:
                raise HTTPException(400, "实验范围超过 25,000 字，请选一份较短的文档。正式检索不受此限制。")
            rows = db.execute(select(docs.c.id, docs.c.name, docs.c.content).where(where).order_by(docs.c.id)).all()
        if q.doc is not None and not rows:
            raise HTTPException(404, "文档不存在")
        legacy = temporary(rows, scope)
    parts = temporary(rows, scope, q.chunk_size, q.overlap, True, legacy)
    options = advanced.Options(**q.model_dump(include=set(advanced.Options.model_fields)))
    trace = advanced.retrieve(text,parts,options)
    # 实验室始终对查询打分，包括工作台的“摘要”快捷指令。
    if q.controlled:
        control = options.model_copy(update={"candidate_limit": 8, "relative_floor": .8})
        ref = advanced.retrieve(text, parts, control)
        trace["baseline"] = ref["results"]
        trace["control_warning"] = ref["warning"]
    else:
        trace["baseline"] = retrieval.rank(text,legacy,limit=q.limit,strategy="hybrid",preview=False)
    trace["elapsed_ms"] = round((perf_counter()-start)*1000,2)
    return trace
