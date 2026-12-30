import os
import re
from collections import defaultdict

from . import models
from .config import BUDGET, CAP, HOPS, POOL, RANK
from .parser import lexical


def neighbors(db, symbol, cap=CAP):
    rows = db.execute(
        """SELECT src,dst,kind,confidence FROM edges WHERE src=? OR dst=?
        ORDER BY confidence DESC,kind,dst,src LIMIT ?""",
        (symbol, symbol, POOL * 3),
    )
    for row in rows:
        target = row["dst"] if row["src"] == symbol else row["src"]
        if (
            db.execute("SELECT count(*) FROM edges WHERE dst=?", (target,)).fetchone()[
                0
            ]
            <= cap
        ):
            yield target, dict(row)


def retrieve(db, q, vectors=None, stage=4, budget=BUDGET):
    if not q.strip() or models.count(q) > 56:
        raise ValueError("Use a question of 1–56 model tokens")
    score = defaultdict(float)
    sources = defaultdict(list)

    def fuse(ids, weight, source):
        for rank, i in enumerate(ids, 1):
            score[i] += weight / (60 + rank)
            sources[i].append(source)

    if vectors:
        fuse(vectors.search(q, 40), 1, "Dense")
    if stage >= 3:
        terms = sorted(set(re.findall(r"\w+", lexical(q))))
        if terms:
            expr = " OR ".join('"' + t + '"' for t in terms)
            fuse(
                [
                    r[0]
                    for r in db.execute(
                        "SELECT rowid FROM search WHERE search MATCH ? ORDER BY bm25(search,6,1),rowid LIMIT 40",
                        (expr,),
                    )
                ],
                float(os.getenv("LEXICAL_WEIGHT", "1.2")),
                "FTS5",
            )
        for word in dict.fromkeys(re.findall(r"[a-zA-Z_]\w*(?:\.\w+)*", q)):
            if len(word) < 3 or (
                word != q.strip()
                and word.islower()
                and word.isalpha()
                and word not in re.findall(r"`(\w+)`", q)
            ):
                continue
            ids = [
                r[0]
                for r in db.execute(
                    "SELECT id FROM chunks WHERE name=? AND (symbol=? OR substr(symbol,-length(?))=?) ORDER BY id LIMIT 8",
                    (word.split(".")[-1], word, "." + word, "." + word),
                )
            ]
            fuse(ids, 4, "Exact")

    def top():
        return sorted(score, key=lambda i: (-score[i], i))[:POOL]

    def fetch(i):
        return dict(
            db.execute(
                "SELECT id,path,symbol,start,end,body,tokens FROM chunks WHERE id=?",
                (i,),
            ).fetchone()
        )

    if stage >= 4:
        frontier = [fetch(i)["symbol"] for i in top()[:5]]
        seen = set(frontier)
        for depth in range(HOPS):
            pending = []
            for symbol in frontier:
                for target, edge in neighbors(db, symbol):
                    if target in seen or len(seen) >= POOL:
                        continue
                    seen.add(target)
                    pending.append(target)
                    weight = 1.55 if edge["confidence"] == "RESOLVED_STATIC" else 0.45
                    fuse(
                        [
                            r[0]
                            for r in db.execute(
                                "SELECT id FROM chunks WHERE symbol=? ORDER BY id LIMIT 2",
                                (target,),
                            )
                        ],
                        weight / (depth + 1),
                        "Graph",
                    )
            frontier = pending
    rows = [fetch(i) for i in top()]
    overview = None
    if re.search(r"\b(project|repo|repository|codebase|overview)\b", q, re.I):
        overview = db.execute(
            """SELECT id FROM chunks WHERE lower(path) IN
            ('readme.md','readme.rst','readme.txt','readme') ORDER BY start LIMIT 1"""
        ).fetchone()
        if overview:
            sources[overview[0]].append("Overview")
    if stage >= 5 and rows:
        ordered = sorted(rows, key=lambda r: r["tokens"])
        ranks = models.predict(RANK, [r["body"] for r in ordered], q)
        scores = dict(zip((r["id"] for r in ordered), ranks, strict=True))
        rows.sort(key=lambda r: -scores[r["id"]])
    if overview:
        rows = [fetch(overview[0])] + [r for r in rows if r["id"] != overview[0]]
    pack = []
    for r in rows:
        if r["tokens"] <= budget:
            budget -= r["tokens"]
            r["via"] = list(dict.fromkeys(sources[r["id"]]))
            pack.append(r)
    return pack
