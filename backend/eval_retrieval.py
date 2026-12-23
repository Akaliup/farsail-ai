"""Reproducible regression fixtures, independent of the user's own knowledge base."""

import itertools
import math
import re
import time
from collections import Counter

import numpy as np

from . import retrieval
from .store import POLICIES

# Keep the original 15 questions first, followed by broader coverage checks.
QUESTIONS = [
    ("FBA 补货怎么扣除在途", 0),
    ("ACoS 超过目标怎么办", 1),
    ("Listing 标题可以写未验证的认证吗", 2),
    ("竞品降价要不要跟价", 3),
    ("仓库快卖空了，来不及到货怎么办", 0),
    ("推广花钱多但没人买怎么办", 1),
    ("能不能给买家返钱让他改成五星", 2),
    ("别家卖得便宜，我们要跟着调低售价吗", 3),
    ("When should I reorder stock?", 0),
    ("How can I reduce ad spend?", 1),
    ("Can I offer a refund for a positive review?", 2),
    ("Should I match a competitor's price?", 3),
    ("员工年假可以休几天", None),
    ("怎么重置登录密码", None),
    ("巴西进口税率是多少", None),
    ("整箱采购要按多少件取整", 0),
    ("库存不足时能增加广告预算吗", 1),
    ("客服可以用补偿换好评吗", 2),
    ("价格差距大时应全店降价吗", 3),
    ("什么是安全期和采购交期", 0),
    ("广告归因销售额怎么计算投放效率", 1),
    ("怎样处理低星评价", 2),
    ("比价为什么要确认优惠和配送渠道", 3),
    ("公司报销流程在哪里", None),
    ("申请美国商标需要付多少钱", None),
    ("有运输保险的标准合同吗", None),
    ("How can I change my email address?", None),
    ("What are the return shipping fees?", None),
]


def _previous_terms(s):
    words = re.findall(r"[a-z0-9]+|[一-鿿]", s.lower())
    return Counter(words + [a + b for a, b in itertools.pairwise(words)])


def _old_search(query, parts, dense):
    q = _previous_terms(query)
    scores = []
    for i, part in enumerate(parts):
        d = _previous_terms(part.text)
        norm = math.sqrt(
            sum(n * n for n in q.values()) * sum(n * n for n in d.values())
        )
        value = sum(q[t] * d[t] for t in q) / max(1, norm)
        scores.append(value if dense is None else 0.55 * value + 0.45 * float(dense[i]))
    return [
        parts[i].title
        for i in sorted(range(len(scores)), key=scores.__getitem__, reverse=True)[:3]
        if scores[i] > 0.06
    ]


def evaluate(semantic=True):
    start = time.monotonic()
    docs = [
        {"title": title, "body": body, "id": i}
        for i, (title, body) in enumerate(POLICIES)
    ]
    parts = retrieval.chunks_for(docs)
    dense = None
    if semantic and retrieval.semantic_ready():
        try:
            matrix = retrieval.ensure_vectors(parts, persist=False)
            dense = np.asarray(retrieval.embed([q for q, _ in QUESTIONS])) @ matrix.T
        except ValueError:
            pass
    mode = "BM25 + 向量 · RRF · 特征精排" if dense is not None else "BM25 · 特征精排"
    names = {
        "baseline": "旧版词频与向量" if dense is not None else "旧版词频",
        "bm25": "独立 BM25",
        "hybrid": mode,
    }
    cases = []
    for i, (q, expected_id) in enumerate(QUESTIONS):
        expected = POLICIES[expected_id][0] if expected_id is not None else None
        sim = dense[i] if dense is not None else None
        sparse = retrieval.sparse_scores(parts, set(retrieval.tokenize(q)))
        ranked = {
            "baseline": _old_search(q, parts, sim),
            "bm25": [
                parts[j].title
                for j in np.argsort(-sparse, kind="stable")[:3]
                if sparse[j] > 0
            ],
            "hybrid": [r["title"] for r in retrieval.rerank(q, parts, sim)],
        }
        best = {name: out[0] if out else None for name, out in ranked.items()}
        cases.append(
            dict(
                question=q,
                expected=expected,
                correct=best["hybrid"] == expected,
                failure=None
                if best["hybrid"] == expected
                else (
                    "误召回"
                    if expected is None
                    else "误拒答"
                    if not best["hybrid"]
                    else "排序错误"
                ),
                ranked=ranked,
                **best,
            )
        )
    positives = [r for r in cases if r["expected"]]
    negatives = [r for r in cases if not r["expected"]]
    metrics = []
    for key, name in names.items():
        correct = sum(r[key] == r["expected"] for r in cases)
        metrics.append(
            {
                "key": key,
                "name": name,
                "correct": correct,
                "total": len(cases),
                "accuracy": round(100 * correct / len(cases), 1),
                "hit_rate": round(
                    100
                    * sum(r[key] == r["expected"] for r in positives)
                    / len(positives),
                    1,
                ),
                "recall_at_3": round(
                    100
                    * sum(r["expected"] in r["ranked"][key] for r in positives)
                    / len(positives),
                    1,
                ),
                "rejection_rate": round(
                    100 * sum(not r[key] for r in negatives) / len(negatives), 1
                ),
            }
        )
    return {
        "size": len(cases),
        "metrics": metrics,
        "cases": cases,
        "latency_ms": round((time.monotonic() - start) * 1000),
        "engine": mode,
        "semantic": dense is not None,
        "requested_semantic": semantic,
        "corpus": "内置运营制度回归集 v1",
        "documents": len(parts),
        "positives": len(positives),
        "negatives": len(negatives),
    }
