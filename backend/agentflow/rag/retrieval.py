"""Local BM25 and corpus-trained latent semantic analysis. No remote model calls."""

import math
import re
from collections import Counter


def tokenize(text: str) -> list[str]:
    words = re.findall(
        r"[a-z0-9]+|[\u3400-\u9fff]+", re.sub(r"([a-z])([A-Z])", r"\1 \2", text).lower()
    )
    return [
        term
        for word in words
        for term in (
            [word] if word.isascii() else [*word, *(word[i : i + 2] for i in range(len(word) - 1))]
        )
    ]


def _dense(docs, query, df):
    import numpy as np

    # Limit work rather than silently sampling and corrupting recall.
    if not 3 <= len(docs) <= 512:
        raise ValueError
    vocab = list(
        dict.fromkeys([t for t in query if t in df] + [t for t, _ in df.most_common(1536)])
    )
    if len(vocab) < 3:
        raise ValueError
    matrix = np.zeros((len(docs) + 1, len(vocab)))
    index = {t: j for j, t in enumerate(vocab)}
    for row, terms in enumerate([*docs, Counter(query)]):
        for t, n in terms.items():
            if t in index:
                matrix[row, index[t]] = (1 + math.log(n)) * (
                    1 + math.log((1 + len(docs)) / (1 + df[t]))
                )
    matrix /= np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-10)
    # Project into the dominant left singular space via a small Gram matrix.
    gram = matrix[:-1] @ matrix[:-1].T
    try:
        eigenvalues, vectors = np.linalg.eigh(gram)
    except np.linalg.LinAlgError as exc:
        raise ValueError from exc
    n = min(48, min(len(vocab), len(docs)) - 1, int((eigenvalues > 1e-8).sum()))
    if n < 2:
        raise ValueError
    scale = np.sqrt(eigenvalues[-n:])
    u = vectors[:, -n:]
    x = u * scale
    q = (matrix[-1] @ matrix[:-1].T) @ u / scale
    return [
        float(v) for v in (x @ q) / np.maximum(np.linalg.norm(x, axis=1) * np.linalg.norm(q), 1e-10)
    ]


def retrieve(
    rows: list[dict], q: str, k: int = 5, mode: str = "hybrid", rerank: bool = False
) -> dict:
    if not 1 <= k <= 20 or mode not in {"bm25", "dense", "hybrid"} or not 1 <= len(q) <= 512:
        raise ValueError("Invalid search parameters")
    query = set(tokenize(q))
    docs = [
        Counter(tokenize(row["name"] + " " + (row["symbol"] or "") + " " + row["text"]))
        for row in rows
    ]
    df = Counter(t for doc in docs for t in doc)
    if not query.intersection(df):
        return {"method": "none", "warning": "Insufficient evidence", "hits": []}
    mean = sum(d.total() for d in docs) / len(docs)
    scores = []
    if mode != "bm25":
        try:
            scores = _dense(docs, sorted(query), df)
        except (ImportError, ValueError):
            pass
    warning = None
    if mode != "bm25" and not scores:
        warning = "LSA unavailable (requires 3–512 chunks and rank ≥ 2); using BM25"
        mode = "bm25"
    ranks = []
    if mode != "dense":
        bm = []
        for d in docs:
            norm = 1.2 * (0.25 + 0.75 * d.total() / mean)
            bm.append(
                sum(
                    math.log(1 + (len(docs) - df[t] + 0.5) / (df[t] + 0.5))
                    * d[t]
                    * 2.2
                    / (d[t] + norm)
                    for t in sorted(query.intersection(d))
                )
            )
        ranks.append(bm)
    if scores:
        ranks.append(scores)
    fused = Counter()
    for values in ranks:
        indices = sorted(range(len(values)), key=values.__getitem__, reverse=True)
        for rank, i in enumerate(indices, 1):
            if values[i] > (0.05 if values is scores else 0):
                fused[i] += 1 / (60 + rank) if len(ranks) > 1 else values[i]
    method = {"bm25": "BM25", "dense": "LSA", "hybrid": "BM25 + LSA · RRF"}[mode]
    candidates = fused.most_common(max(k * 5, 30))
    if rerank:
        method += " + coverage rerank"
        candidates = sorted(
            (
                (
                    i,
                    s
                    * (
                        1
                        + len(query.intersection(docs[i])) / len(query)
                        + int(q.lower() in rows[i]["text"].lower())
                    ),
                )
                for i, s in candidates
            ),
            key=lambda x: -x[1],
        )
    seen = set()
    hits = []
    for i, score in candidates:
        if rows[i]["text"] in seen:
            continue
        seen.add(rows[i]["text"])
        hits.append(dict(rows[i], score=round(score, 8)))
        if len(hits) == k:
            break
    return {"method": method, "warning": warning if hits else "Insufficient evidence", "hits": hits}
