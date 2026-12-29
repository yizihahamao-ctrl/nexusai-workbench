"""P9 local retrieval. Lab and regular searches share the same scoring path."""
import logging
import math
import re
import unicodedata
from functools import lru_cache
from typing import Literal

import numpy as np
import onnxruntime as ort
from pydantic import BaseModel, ConfigDict, Field
from tokenizers import Tokenizer
from backend import retrieval as base
from backend.rerank_cache import BatchCache


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    limit: int = Field(default=3, ge=1, le=10)
    candidate_limit: int = Field(default=8, ge=1, le=20)
    relative_floor: float = Field(default=.80, ge=0, le=1)
    threshold: float = Field(default=.50, ge=0, le=1)
    weight: float = Field(default=.70, ge=0, le=1)
    fusion: Literal["rrf","weighted"] = "rrf"
    rewrite: bool = True
    rerank: bool = True
    strict: bool = False


# 删除问句中的功能词后按段切分，避免删除前后产生虚假的相邻双字。
FILLER = re.compile(r"能不能|可不可以|为什么|怎么办|怎么样|请问|麻烦|帮我|哪些|哪儿|怎么|怎样|什么|如何|是否|需要|可以|哪个|几个|多少|哪里|我想知道|我想问|一下|有没有|能否|请帮忙")
ALIASES = {
    "机器": "设备", "过热": "温度过高", "太阳能板": "光伏组件",
    "除尘": "清洁", "断网": "网络离线", "结案": "关闭工单",
    "修好": "维修完成", "蓄电池": "电池", "电费": "用电费用",
    "登入": "登录", "帐号": "账号", "账户": "账号", "导入": "上传",
    "输出格式": "导出格式", "口令": "密码", "登陆": "登录",
}
SUBSTITUTE = re.compile("|".join(map(re.escape, ALIASES)))
STOP = {"个人","的文","用户的","一个","时候","有关","相关","信息","进行","如果","之前","之后","说明","内容","记录的","能够","问题","里面","这个","在哪","时会"}


def normalize(question, rewrite):
    raw = unicodedata.normalize("NFKC", question).strip()
    removed = FILLER.findall(raw)
    segments = FILLER.split(raw)
    clean = " ".join(x.strip() for x in segments if x.strip()).strip(" ？?。！!")
    rewritten = SUBSTITUTE.sub(lambda m: ALIASES[m[0]], clean) if rewrite else raw
    rewritten = " ".join(s for s in rewritten.split() if len(s)>1 or s.isascii()) if rewrite else raw
    rewritten = rewritten or raw
    units = base.tokens(clean) + (base.tokens(rewritten) if rewrite else [])
    removed.extend(t for t in units if t in STOP and t != raw)
    terms = [t for t in units if t not in STOP or t == raw]
    return rewritten, list(dict.fromkeys(terms)), list(dict.fromkeys(removed))


MODEL = base.WEIGHTS / "reranker"
batch_cache = BatchCache()
BATCH = 4


@lru_cache(maxsize=1)
def cross_encoder():
    tokenizer = Tokenizer.from_file(str(MODEL / "tokenizer.json"))
    tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
    tokenizer.enable_truncation(max_length=512)
    config = ort.SessionOptions()
    config.intra_op_num_threads = 3
    config.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    config.add_session_config_entry("session.intra_op.allow_spinning", "0")
    session = ort.InferenceSession(str(MODEL / "model_quantized.onnx"), config,
                                   providers=["CPUExecutionProvider"])
    return tokenizer, session


def cross_scores(question, texts):
    tokenizer, session = cross_encoder()
    batch = tokenizer.encode_batch([(question, text) for text in texts])
    inputs = {"input_ids": np.asarray([b.ids for b in batch], dtype=np.int64),
              "attention_mask": np.asarray([b.attention_mask for b in batch], dtype=np.int64)}
    return [float(x) for x in session.run(None, inputs)[0].ravel()]


def required_cosine(hit, opts, positive):
    bonus = .06 if hit["matched"] and opts.weight < 1 else 0
    if positive:
        bonus += .06
    return max(0, opts.threshold - bonus)


def rerank(owner, question, shortlist, opts, trace, *, cached, prune):
    stats = trace["rerank_stats"]
    scored = []
    for start in range(0, len(shortlist), BATCH):
        group = shortlist[start:start + BATCH]
        # Even the largest possible bonus cannot rescue these passages. Keep
        # the original boundaries of other batches for reproducible INT8 scores.
        if prune and all(not h["exact"] and h["cosine"] < required_cosine(h, opts, True)
                         for h in group):
            stats["skipped"] += 1
            for h in group:
                h["required"] = required_cosine(h, opts, True)
                h["reason"] = f"低于最低阈值 {h['required']:.2f}，整批跳过重排"
            continue
        values, hit = batch_cache.score(owner, question, [h["body"] for h in group],
                                        cross_scores, cached=cached)
        stats["hits" if hit else "computed"] += 1
        scored.extend(zip(group, values, strict=True))
    # Apply atomically so an inference error falls back for the entire query.
    for h, value in scored:
        h["cross"] = value
    trace["reranker"] = "BGE Cross-Encoder" if scored else "候选均低于最低阈值"


def positions(scores, *, positive=False):
    order = np.argsort(-scores, kind="stable")[:20]
    return {int(i): rank for rank, i in enumerate(order, 1) if not positive or scores[i] > 0}


def strong_evidence(hit):
    """知识问答只传强证据。没有重排模型时仍对语义相似度设下限。"""
    value = hit.get("cross")
    if hit.get("exact"):
        return True
    if value is None:
        return hit["cosine"] >= .60
    return value >= 0 or (hit["cosine"] >= .58 and value >= -3)


def retrieve(question, parts, options=None, *, cached=True, prune=True):
    opts = options or Options()
    rewritten, terms, removed = normalize(question, opts.rewrite)
    trace = dict(query=question, rewritten=rewritten, terms=terms, removed=removed,
                 candidates=[], results=[], count=len(parts), applied_threshold=opts.threshold,
                 reranker="未启用", rerank_stats=dict(computed=0, hits=0, skipped=0), warning="")
    if not parts:
        trace["warning"] = "当前范围没有可检索的文本。"
        return trace
    counts, lexical = base.bm25(parts, terms, cached)
    matrix = np.stack([np.frombuffer(p["embedding"], dtype="<f4") for p in parts])
    def similarity(text):
        vector = base.query_vector(parts[0].get("owner"), text) if cached else base.encode([text])[0]
        return matrix @ vector
    semantic = similarity(question)
    if opts.rewrite and rewritten != question:
        semantic = np.maximum(semantic, similarity(rewritten))
    vec = positions(semantic)
    lex = positions(lexical, positive=True)
    w = opts.weight
    max_bm = max(1e-9, float(lexical.max()))
    candidates = []
    for i in sorted(set(vec) | set(lex)):
        p = parts[i]
        hit = {k:p[k] for k in ("name","doc","part","page","body")}
        matches = [t for t in terms if t in counts[i]]
        # k=60 的加权 RRF。乘 61 将首位上限缩放至 1，缺席的一路贡献为零。
        rrf = (w*61/(60+vec[i]) if i in vec else 0) + ((1-w)*61/(60+lex[i]) if i in lex else 0)
        cos = float(semantic[i])
        bm = float(lexical[i])
        exact = question.casefold() in p["body"].casefold()
        score = rrf if opts.fusion == "rrf" else w*cos+(1-w)*bm/max_bm
        hit.update(cosine=cos, bm25=bm, matched=matches, rrf=rrf, cross=None, exact=exact,
                   vector_rank=vec.get(i), lexical_rank=lex.get(i), fusion_score=score,
                   score=score, reason="")
        if not exact and ((w == 0 and not matches) or (w == 1 and i not in vec)):
            hit["reason"] = "未命中所选通道"
        candidates.append(hit)
    candidates.sort(key=lambda h:(not h["reason"],h["exact"],h["score"],h["cosine"]), reverse=True)
    eligible = [h for h in candidates if not h["reason"]]
    for rank, hit in enumerate(eligible, 1):
        hit["fusion_rank"] = rank
    shortlist = eligible[:max(opts.candidate_limit, opts.limit)]
    trace["shortlisted"] = len(shortlist) if opts.rerank else None
    if opts.rerank and shortlist:
        try:
            rerank(parts[0].get("owner"), question, shortlist, opts, trace, cached=cached, prune=prune)
        except Exception as exc:
            logging.getLogger(__name__).warning("Pair model unavailable (%s)", type(exc).__name__)
            trace.update(reranker="规则重排", warning="本机重排模型不可用，已回退到规则重排。")
    seen = set()
    for h in candidates:
        if h["reason"]:
            continue
        if opts.rerank and h not in shortlist:
            h["reason"] = "未进入重排候选"
            continue
        sem = h["cosine"]
        exact = h["exact"]
        cross = h["cross"]
        if opts.rerank:
            # 原始 logit 不是概率，平滑压缩后只用来调整本次排序。
            signal = 1/(1+math.exp(-max(-30,min(30,(cross+2.5)/1.5)))) if cross is not None else sem
            h["score"] = .32*h["score"] + .38*sem + .30*signal + .12*exact
        required = required_cosine(h, opts, cross is not None and cross >= 0)
        h["required"] = required
        if not exact and sem < required:
            h["reason"] = f"余弦低于动态阈值 {required:.2f}"
        elif not exact and cross is not None and cross < -6 and sem < opts.threshold+.04:
            h["reason"] = "重排模型相关性过低"
    candidates.sort(key=lambda h:(not h["reason"],h["reason"]!="未进入重排候选",h["score"],h["cosine"]),reverse=True)
    for h in candidates:
        if not h["reason"]:
            if h["body"] in seen:
                h["reason"] = "重复片段"
            elif len(trace["results"]) >= opts.limit:
                h["reason"] = "超出 Top K"
            elif trace["results"] and opts.relative_floor and h["score"] < trace["results"][0]["score"]*opts.relative_floor:
                h["reason"] = "与首位得分差距过大"
            else:
                trace["results"].append(h)
                seen.add(h["body"])
        for field in ("cosine","bm25","score","rrf","cross","fusion_score","required"):
            if h.get(field) is not None:
                h[field] = round(h[field], 5)
    trace["before_strict"] = len(trace["results"])
    if opts.strict:
        for h in trace["results"]:
            if not strong_evidence(h):
                h["reason"] = "未通过知识问答的严格筛选"
        trace["results"] = [h for h in trace["results"] if not h["reason"]]
    trace["candidates"] = candidates
    return trace
