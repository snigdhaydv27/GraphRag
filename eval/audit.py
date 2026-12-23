"""Audit local stage-six traces without any provider calls or source disclosure."""

import json
import math
import statistics
from pathlib import Path

from src.verifier import CITE


def audit(suite, folder):
    cases = [
        json.loads(line)
        for line in Path("eval", suite + ".jsonl")
        .read_text(encoding="utf8")
        .splitlines()
    ]
    gold = {case["question"]: case["gold"] for case in cases}
    assert len(cases) == len(gold)
    if not __debug__:
        raise RuntimeError(
            "Run the audit without Python optimization so checks are active."
        )
    log = Path(".data", folder, "corrective.jsonl")
    if not log.exists():
        print(suite, "no stage-six log")
        return
    rows = [json.loads(line) for line in log.read_text(encoding="utf8").splitlines()]
    seen = set()
    tp = fp = fn = answered = valid = total = 0
    rr = []
    recall = []
    for row in rows:
        q = row["question"]
        assert q not in seen and q in gold
        seen.add(q)
        spans = row["spans"]
        citations = CITE.findall(row["answer"])
        assert len(citations) == row["valid"] <= row["total"]
        abstain = row["status"] == "INSUFFICIENT"
        assert abstain == (not citations)
        for path, start, end in citations:
            assert any(
                p == path and a <= int(start) <= int(end) <= b for p, a, b in spans
            )
        valid += row["valid"]
        total += row["total"]
        if gold[q]:
            answered += int(not abstain)
            fp += int(abstain)
            ranks = [
                next(
                    (
                        i
                        for i, (p, a, b) in enumerate(spans, 1)
                        if p == path and a <= line <= b
                    ),
                    None,
                )
                for path, line in gold[q]
            ]
            hits = [rank for rank in ranks if rank]
            recall.append(len(hits) / len(ranks))
            rr.append(1 / min(hits) if hits else 0)
        elif abstain:
            tp += 1
        else:
            fn += 1
    print(
        f"{suite} {len(rows)}/{len(gold)} | accepted {valid}/{total} | answered in-scope {answered}/{answered + fp} | abstained out-of-scope {tp}/{tp + fn}"
    )
    if len(rows) != len(gold):
        return
    assert len({row["model"] for row in rows}) == 1
    times = sorted(row["elapsed_ms"] for row in rows)
    stats = [
        statistics.mean(recall),
        statistics.mean(rr),
        valid / total if total else None,
        2 * tp / (2 * tp + fp + fn),
    ]
    report = Path("eval", suite + ".md").read_text(encoding="utf8")
    fields = next(
        line for line in report.splitlines() if line.startswith("Corrective |")
    ).split("|")
    assert [x.strip() for x in fields[1:5]] == [
        f"{v:.3f}" if v is not None else "—" for v in stats
    ]
    assert abs(int(fields[5]) - times[math.ceil(0.95 * len(times)) - 1]) <= 10
    print(
        f"Verified {rows[0]['model']} | new grades {sum(r['calls'] for r in rows)} | cache-only questions {sum(r['calls'] == 0 for r in rows)}"
    )


if __name__ == "__main__":
    audit("public_httpx", "bench/index")
    audit("obfuscated_eval", "opaque-ast")
