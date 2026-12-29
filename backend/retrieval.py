"""本地中文语义检索、BM25 召回与规则重排。"""
import math
import os
from hashlib import sha256
from redis import Redis, RedisError
from redis.retry import Retry
from redis.backoff import NoBackoff
import re
import threading
from collections import Counter
from functools import lru_cache
from pathlib import Path

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
from sqlalchemy import Column, Integer, LargeBinary, Table, Text, insert, select

WEIGHTS = Path(__file__).parent / "weights"
lock = threading.Lock()
# Redis 仅存放带模型版本和账号范围的查询向量。未配置时保留原有内存缓存。
shared = Redis.from_url(os.environ["REDIS_URL"], socket_connect_timeout=.3,
                        socket_timeout=.3, retry=Retry(NoBackoff(), 0)) if os.getenv("REDIS_URL") else None


def cache_status():
    if shared is None:
        return "local"
    try:
        return "redis" if shared.ping() else "fallback"
    except RedisError:
        return "fallback"


def index_table(meta):
    return Table("bge_chunks_v1", meta, Column("owner", Integer, primary_key=True),
                 Column("doc", Integer, primary_key=True), Column("part", Integer, primary_key=True),
                 Column("page", Integer), Column("body", Text), Column("embedding", LargeBinary))


@lru_cache(maxsize=1)
def encoder():
    tokenizer = Tokenizer.from_file(str(WEIGHTS / "tokenizer.json"))
    tokenizer.enable_padding()
    tokenizer.enable_truncation(max_length=512)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    session = ort.InferenceSession(str(WEIGHTS / "model_quantized.onnx"), options,
                                   providers=["CPUExecutionProvider"])
    return tokenizer, session


def encode(texts):
    tokenizer, session = encoder()
    batches = []
    for i in range(0, len(texts), 12):
        batch = tokenizer.encode_batch(texts[i:i+12])
        inputs = {"input_ids": [t.ids for t in batch],
                  "attention_mask": [t.attention_mask for t in batch],
                  "token_type_ids": [t.type_ids for t in batch]}
        output = session.run(None, {v.name: np.asarray(inputs[v.name], dtype=np.int64)
                                    for v in session.get_inputs()})[0][:, 0, :]
        batches.append(output / np.maximum(np.linalg.norm(output, axis=1, keepdims=True), 1e-9))
    return np.concatenate(batches)


def split(body, size=320, overlap=40, *, structured=True):
    if not 0 <= overlap < size:
        raise ValueError("Overlap must be smaller than chunk size")
    for number, page in enumerate(body.split("\f"), 1):
        start = 0
        while start < len(page):
            end = min(start + size, len(page))
            if end < len(page):
                floor = start + max(overlap + 1, int(size*.595))
                boundary = max(page.rfind(c, floor, end) for c in "\n。！？；")
                if structured:
                    heading = max(page.rfind(c, floor, end) for c in ("\n#", "\n\n", "\n第"))
                    if heading >= 0:
                        boundary = heading
                if boundary >= 0:
                    end = boundary + 1
            text = page[start:end].strip()
            if text:
                yield number if "\f" in body else None, text
            if end == len(page):
                break
            start = end - overlap


def indexed(engine, table, docs, owner, doc):
    # 先批量读取已建索引的片段，只有缺失时才加载原文并串行补建。
    scope = docs.c.owner == owner
    if doc is not None:
        scope = scope & (docs.c.id == doc)
    joined = docs.join(table, (docs.c.id == table.c.doc) & (docs.c.owner == table.c.owner))
    missing = scope & ~select(table.c.doc).where(table.c.owner == owner, table.c.doc == docs.c.id).exists()
    query = select(table, docs.c.name).select_from(joined).where(scope).order_by(table.c.doc, table.c.part)
    with engine.connect() as db:
        needed = db.scalar(select(docs.c.id).where(missing).limit(1))
    if needed is not None:
        with lock:
            with engine.connect() as db:
                rows = db.execute(select(docs).where(missing)).all()
            for row in rows:
                pieces = list(split(row.content))
                if not pieces:
                    continue
                vectors = encode([p[1] for p in pieces])
                parts = [dict(owner=owner, doc=row.id, part=i+1, page=page, body=text,
                              embedding=vectors[i].astype("<f4").tobytes())
                         for i, (page, text) in enumerate(pieces)]
                with engine.begin() as db:
                    current = db.scalar(select(docs.c.content).where(docs.c.id == row.id, docs.c.owner == owner).with_for_update())
                    existing = db.scalar(select(table.c.doc).where(
                        table.c.owner == owner, table.c.doc == row.id).limit(1))
                    if current == row.content and existing is None:
                        db.execute(insert(table), parts)
    with engine.connect() as db:
        return [dict(r) for r in db.execute(query).mappings()]


@lru_cache(maxsize=256)
def query_vector(owner, question):
    if shared is None:
        return encode([question])[0]
    key = f"nexus:bge-v1:{owner}:" + sha256(question.encode()).hexdigest()
    try:
        data = shared.get(key)
        if data is not None and len(data) == 512 * 4:
            vector = np.frombuffer(data, dtype="<f4")
            if np.isfinite(vector).all():
                return vector
    except RedisError:
        return encode([question])[0]
    vector = encode([question])[0]
    try:
        shared.setex(key, 900, vector.astype("<f4").tobytes())
    except RedisError:
        pass
    return vector


def tokens(text):
    words = re.findall(r"[a-z0-9]+", text.lower())
    words.extend(re.findall(r"(?=([一-鿿]{2}))", text))
    if len(text) == 1:
        words.append(text)
    return words


@lru_cache(maxsize=1024)
def chunk_counts(owner, body):
    return Counter(tokens(body))


def bm25(parts, terms, cached):
    counts = [chunk_counts(p.get("owner"), p["body"]) if cached else Counter(tokens(p["body"])) for p in parts]
    lengths = np.array([sum(c.values()) for c in counts])
    norm = 1.2 * (.25 + .75 * lengths / max(1, lengths.mean()))
    lexical = np.zeros(len(parts))
    for term in sorted(set(terms)):
        freq = np.array([c[term] for c in counts])
        idf = math.log((len(parts) + 1) / (np.count_nonzero(freq) + .5))
        lexical += idf * 2.2 * freq / (freq + norm)
    return counts, lexical


def rank(question, parts, *, limit=3, strategy="advanced", cached=True, strict=False, preview=True):
    if not parts:
        return []
    if preview and question == "摘要":
        return [{k:p[k] for k in ("name","doc","part","page","body")} for p in parts[:limit]]
    if strategy == "advanced":
        from backend.advanced import Options, retrieve
        return retrieve(question, parts, Options(limit=limit, strict=strict), cached=cached)["results"]
    _, lexical = bm25(parts, tokens(question), cached)
    matrix = np.stack([np.frombuffer(p["embedding"], dtype="<f4") for p in parts])
    vector = query_vector(parts[0].get("owner"), question) if cached else encode([question])[0]
    semantic = matrix @ vector
    # 合并两路各前 20 个候选，用余弦相似度、BM25 和原词命中重排。
    candidates = set(lexical.argsort()[-20:]) | set(semantic.argsort()[-20:])
    ranked = []
    for i in candidates:
        p = parts[i]
        exact = question.casefold() in p["body"].casefold()
        if strategy == "bm25":
            if not lexical[i]:
                continue
            score = lexical[i]
        elif strategy == "vector":
            if semantic[i] < .54:
                continue
            score = semantic[i]
        else:
            if not exact and not lexical[i] and semantic[i] < .54:
                continue
            score = .6 * semantic[i] + .4 * lexical[i] / max(lexical.max(), 1e-9) + .2 * exact
        entry = {k:p[k] for k in ("name","doc","part","page","body")}
        entry.update(cosine=round(float(semantic[i]), 3), bm25=round(float(lexical[i]), 3), score=round(float(score), 5),
                     matched=sorted(set(tokens(question)) & set(tokens(p["body"]))), reason="")
        ranked.append((score, entry))
    hits = []
    ranked_best = 0.0
    for score, hit in sorted(ranked, key=lambda pair: -pair[0]):
        if hits and score < ranked_best * .55:
            break
        if not hits:
            ranked_best = score
        if not any(h["body"] == hit["body"] for h in hits):
            hits.append(hit)
        if len(hits) == limit:
            break
    return hits
