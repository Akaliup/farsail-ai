"""Hybrid retrieval over an explicit document snapshot. No generation in the search path."""

import json
import re
import threading
import time
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256

import numpy as np
import requests
from rank_bm25 import BM25Plus

from . import model_gateway, store
from .observability import span
from .storage import vector_lookup, vector_save

EMBED = model_gateway.embed_model()
_INITIAL_EMBED = EMBED
CHUNK_SIZE = 460
OVERLAP = 56
POOL = 20
RRF_K = 60
# General bilingual commerce terms are applied to search queries only. Never infer
# a product identifier from a partial match or silently replace the user's input.
ALIASES = (
    (r"\b(?:stock|inventory|warehouse)\b|仓库|存货|卖空|断货|缺货", "库存"),
    (r"\b(?:reorder|replenish(?:ment)?|restock)\b|断货|卖空|缺货|进货", "补货"),
    (r"\b(?:lead time|delivery time)\b|到货", "交期"),
    (r"\b(?:ad|ads|advertising|campaign|ppc|acos|roas)\b|推广|投放", "广告"),
    (r"\b(?:spend|spending|cost)\b|开销|花钱", "花费"),
    (r"\bconversion\b|没人买", "转化"),
    (r"\b(?:budget|budgets)\b", "预算"),
    (r"\b(?:reviews?|feedback|rating|ratings)\b|五星|差评|评价", "评论"),
    (r"\b(?:refund|incentive|compensation)\b|返钱|返现", "补偿"),
    (r"\bpositive review\b|五星", "好评"),
    (r"\b(?:support|customer service)\b", "客服"),
    (r"\btitle\b", "标题"),
    (r"\b(?:competition|competitors?|rivals?)\b|别家|同行", "竞品"),
    (r"\b(?:price|prices|pricing)\b|跟价|售价|便宜", "价格"),
    (r"\b(?:discount|coupon)\b|折扣", "优惠"),
    (r"\bprofit\b", "利润"),
)
STOP = frozenset(
    [
        "什么",
        "怎么",
        "如何",
        "是否",
        "哪些",
        "为什么",
        "可以",
        "一个",
        "我们",
        "需要",
        "多少",
        "有无",
        "办法",
        "能否",
        "问题",
        "请问",
        "该怎",
        "么办",
        "应该",
        "进行",
        "这些",
        "什么",
        "是什",
        "the",
        "a",
        "i",
        "can",
        "what",
        "is",
        "to",
        "how",
        "for",
        "and",
        "do",
        "in",
        "on",
        "are",
        "should",
        "of",
        "my",
        "when",
    ]
)
IDENTIFIER = re.compile(
    r"\b(?:[a-z][a-z0-9]*[-_][a-z0-9_-]*\d[a-z0-9_-]*|b0[a-z0-9]{8})\b", re.ASCII
)


def normalize(text):
    return unicodedata.normalize("NFKC", text).lower()


@lru_cache(maxsize=4096)
def tokenize(text):
    terms = []
    for word in re.findall(r"[a-z0-9]+(?:[-_.][a-z0-9]+)*|[一-鿿]+", normalize(text)):
        if "一" <= word[0] <= "鿿":
            terms.extend(word[i : i + 2] for i in range(len(word) - 1))
        elif not word.isdecimal() and len(word) > 1:
            terms.append(word)
    return tuple(w for w in terms if w not in STOP)


def expand(query):
    q = normalize(query)
    return set(tokenize(query)).union(
        t for pattern, t in ALIASES if re.search(pattern, q)
    )


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: int
    ordinal: int
    title: str
    body: str
    fingerprint: str

    @property
    def text(self):
        return self.title + " " + self.body


@lru_cache(maxsize=160)
def split_document(doc_id, title, body):
    """Split at a nearby paragraph/sentence boundary. Preserve exact quotation spans."""
    result = []
    seen = Counter()
    start = 0
    while start < len(body):
        end = min(len(body), start + CHUNK_SIZE)
        if end < len(body):
            boundary = max(
                body.rfind(mark, start + CHUNK_SIZE // 2, end)
                for mark in ("\n", "。", "！", "？", "；", ". ", "! ", "? ")
            )
            if boundary >= 0:
                end = boundary + 1
        excerpt = body[start:end].strip()
        if excerpt:
            digest = sha256((title + "\x00" + excerpt).encode()).hexdigest()
            seen[digest] += 1
            key = f"{doc_id}:{digest}:{seen[digest]}"
            result.append(Chunk(key, doc_id, len(result) + 1, title, excerpt, digest))
        if end == len(body):
            break
        start = end - OVERLAP
    return tuple(result)


def chunks_for(docs):
    return tuple(
        part
        for i, d in enumerate(docs)
        for part in split_document(d.get("id", -i - 1), d["title"], d["body"])
    )


@lru_cache(maxsize=4)
def sparse_index(texts):
    # Positive IDF is important for very small collections, including a single SOP.
    # With delta zero a non-match never earns a BM25+ offset.
    return BM25Plus(
        [tokenize(text) or ("_empty_",) for text in texts], k1=1.2, b=0.75, delta=0
    )


def sparse_scores(parts, terms):
    return sparse_index(tuple(p.text for p in parts)).get_scores(sorted(terms))


def embed_name():
    return EMBED if EMBED != _INITIAL_EMBED else (model_gateway.embed_model() or EMBED)


def _url_override():
    from . import agents

    initial = getattr(agents, "_INITIAL_URL", agents.URL)
    return agents.URL if agents.URL != initial else None


def _url():
    override = _url_override()
    return override if override is not None else model_gateway.ollama_endpoint()


def semantic_ready():
    try:
        override = _url_override()
        if override is not None:
            return bool(override)
        return model_gateway.embed_ready()
    except model_gateway.ModelError:
        return False


_embedding_lock = threading.Lock()
_retry_at = 0


def _unit(v):
    x = np.asarray(v, dtype=np.float32)
    norm = np.linalg.norm(x)
    if x.ndim != 1 or norm < 1e-8 or not np.isfinite(norm):
        raise ValueError("向量服务返回了无效向量")
    return x / norm


def embed(texts):
    global _retry_at
    if not texts:
        return []
    try:
        provider = model_gateway.embed_provider()
    except model_gateway.ModelError as exc:
        raise ValueError("向量模型配置无效") from exc
    selected = embed_name()
    if provider == "off" or (provider == "ollama" and not _url()):
        raise ValueError("未启用向量模型")
    if time.monotonic() < _retry_at:
        raise ValueError("向量服务暂不可用")
    with _embedding_lock:
        if time.monotonic() < _retry_at:
            raise ValueError("向量服务暂不可用")
        try:
            out = []
            for i in range(0, len(texts), 16):
                batch = texts[i : i + 16]
                with span("向量编码", model=selected) as event:
                    reply = model_gateway.embedding(
                        batch,
                        model=selected,
                        timeout=45,
                        ollama_url=_url() if provider == "ollama" else None,
                    )
                    event["input_tokens"] = reply.input_tokens
                    if (
                        provider == "dsapi"
                        and store.PG_URL
                        and any(len(vector) != 1024 for vector in reply.vectors)
                    ):
                        raise ValueError("dsapi 向量维度必须为 1024")
                    out.extend(_unit(vector) for vector in reply.vectors)
            return out
        except (
            model_gateway.ModelError,
            requests.RequestException,
            KeyError,
            ValueError,
            TypeError,
        ) as exc:
            _retry_at = time.monotonic() + 15
            raise ValueError("向量服务不可用，已切换到 BM25") from exc


def _read_cache(parts):
    keys = {p.chunk_id for p in parts}
    selected = embed_name()
    with store.db() as c:
        data = store.rows(
            c,
            "SELECT chunk_id,embedding FROM knowledge_chunks WHERE model=? AND embedding IS NOT NULL",
            selected,
        )
    vectors = {}
    for r in data:
        if r["chunk_id"] in keys:
            try:
                vectors[r["chunk_id"]] = _unit(json.loads(r["embedding"]))
            except (TypeError, ValueError):
                continue
    return vectors


def ensure_vectors(parts, persist=True):
    """Only send missing content to the encoder; never hold a DB lock over HTTP."""
    cached = _read_cache(parts) if persist else {}
    missing = [p for p in parts if p.chunk_id not in cached]
    selected = embed_name()
    for i in range(0, len(missing), 16):
        batch = missing[i : i + 16]
        encoded = embed([p.text for p in batch])
        cached.update((p.chunk_id, v) for p, v in zip(batch, encoded))
        if persist:
            with store.db(True) as c:
                for p, v in zip(batch, encoded):
                    vec = v.tolist()
                    # An editor may have replaced the document during inference.
                    cur = c.execute(
                        "UPDATE knowledge_chunks SET embedding=?,model=? WHERE chunk_id=? AND fingerprint=?",
                        (store.dump(vec), selected, p.chunk_id, p.fingerprint),
                    )
                    if cur.rowcount:
                        vector_save(c, p.chunk_id, vec)
    return np.stack([cached[p.chunk_id] for p in parts]) if parts else np.empty((0, 0))


def dense_scores(parts, query, persist):
    vector = embed([query])[0]
    selected = embed_name()
    if persist and store.PG_URL:
        with store.db() as c:
            indexed = store.rows(
                c,
                """SELECT k.chunk_id FROM knowledge_chunks k JOIN chunk_embeddings v
                ON k.chunk_id=v.chunk_id WHERE k.model=? AND k.embedding IS NOT NULL""",
                selected,
            )
            if {p.chunk_id for p in parts} == {r["chunk_id"] for r in indexed}:
                with span("pgvector 余弦检索"):
                    found = vector_lookup(c, vector.tolist(), POOL)
                if found:
                    hits = dict(found)
                    return np.asarray([hits.get(p.chunk_id, -1) for p in parts])
    return ensure_vectors(parts, persist) @ vector


def _ranks(scores):
    return {
        int(i): r
        for r, i in enumerate(np.argsort(-scores, kind="stable")[:POOL], 1)
        if scores[i] > 0
    }


def rerank(query, parts, dense=None, limit=3):
    """Rank fusion supplies candidates only. Absolute evidence controls abstention."""
    terms = expand(query)
    with span("BM25 候选召回"):
        keywords = sparse_scores(parts, terms)
    lex = _ranks(keywords)
    semantic = _ranks(dense) if dense is not None else {}
    raw = normalize(query).strip()
    identifiers = set(IDENTIFIER.findall(raw))
    candidates = []
    for i in lex.keys() | semantic.keys():
        p = parts[i]
        text = normalize(p.text)
        present = set(tokenize(p.text))
        if identifiers and not identifiers.intersection(present):
            continue
        overlap = terms & present
        coverage = len(overlap) / max(1, len(terms))
        cosine = float(dense[i]) if dense is not None else 0.0
        phrase = len(raw) > 1 and raw in text and bool(terms)
        title_matches = terms.intersection(tokenize(p.title))
        # A high relative rank alone cannot justify a citation on an unrelated topic.
        if not (
            phrase
            or identifiers
            or title_matches
            or len(overlap) >= 2
            or coverage >= 0.4
            or cosine >= 0.51
            or (overlap and cosine >= 0.41)
        ):
            continue
        rank_sum = sum(1 / (RRF_K + r[i]) for r in (lex, semantic) if i in r)
        # Independent local feature reranker, no additional language model required.
        # Local co-occurrence distinguishes a real phrase from scattered token matches.
        proximity = max(
            (
                len(terms.intersection(tokenize(s)))
                for s in re.split(r"[。！？；\n.!?;]", p.body)
            ),
            default=0,
        )
        score = (
            0.18 * rank_sum * (RRF_K + 1) / (2 if dense is not None else 1)
            + 0.23 * coverage
            + 0.13 * min(1, len(title_matches) / 2)
            + 0.14 * min(1, proximity / 3)
            + 0.23 * max(0, cosine)
            + 0.09 * int(phrase)
        )
        candidates.append(
            (
                score,
                i,
                {
                    "score": round(score, 4),
                    "bm25": round(float(keywords[i]), 4),
                    "cosine": round(cosine, 4) if dense is not None else None,
                    "rrf": round(rank_sum, 6),
                    "matched": sorted(overlap)[:12],
                    "chunk": p.ordinal,
                    "chunk_id": p.chunk_id,
                    "lexical_rank": lex.get(i),
                    "semantic_rank": semantic.get(i),
                },
            )
        )
    candidates.sort(key=lambda r: (-r[0], r[1]))
    results = []
    seen = set()
    for score, i, signals in candidates:
        p = parts[i]
        if score < candidates[0][0] * 0.48 or p.doc_id in seen:
            continue
        results.append(
            dict(id=p.doc_id, title=p.title, body=p.body, snippet=p.body, **signals)
        )
        seen.add(p.doc_id)
        if len(results) >= limit:
            break
    return results


def retrieve(query, docs, semantic=True):
    parts = chunks_for(docs)
    if not parts or not query.strip():
        return [], "无可检索内容"
    dense = None
    if semantic and semantic_ready():
        try:
            # Persist only the system's own document snapshots. Callers can pass
            # arbitrary in-memory reference collections with no database writes.
            persist = all("created" in d and "id" in d for d in docs)
            with span("语义召回"):
                dense = dense_scores(parts, query, persist)
        except (ValueError, TypeError, requests.RequestException):
            pass
    mode = "BM25 + 向量 · RRF · 特征精排" if dense is not None else "BM25 · 特征精排"
    with span("候选融合与特征精排"):
        return rerank(query, parts, dense), mode
