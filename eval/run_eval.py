import argparse
import json
import math
import os
import re
import statistics
import time
from pathlib import Path

from src.graph import Vectors, connect, update
from src.ingest import local
from src.retriever import retrieve


class BenchmarkPaused(Exception):
    """A provider failure is never scored as an abstention."""


def grade_with_retry(db, question, pack, attempt):
    from google.genai.errors import APIError

    from src.crag import grade

    for retry in range(4):
        try:
            return grade(db, question, pack, attempt)
        except APIError as exc:
            code = exc.code
            detail = str(exc.details)
            daily = bool(re.search(r"perday|per_day|per day|limit: 0\b", detail, re.I))
            if code == 429 and daily:
                raise BenchmarkPaused(
                    "Daily or zero project quota reached (429)"
                ) from None
            if code not in (429, 500, 502, 503, 504) or retry == 3:
                raise BenchmarkPaused(
                    f"Provider returned {code} ({exc.status})"
                ) from None
            delay = re.search(r"retryDelay[^0-9]+([0-9]+)", detail)
            seconds = max(
                int(delay[1]) + 1 if delay else 0, 65 if code == 429 else 10 * 2**retry
            )
            print(f"Provider {code}, waiting {seconds}s", flush=True)
            time.sleep(seconds)
        except Exception as exc:
            raise BenchmarkPaused(f"Generation failed ({type(exc).__name__})") from None


def run():
    p = argparse.ArgumentParser()
    p.add_argument("--suite", type=Path, required=True)
    p.add_argument("--budget-tokens", type=int, default=4000)
    p.add_argument("--limit", type=int)
    p.add_argument("--stages", type=int, default=5, choices=range(1, 7))
    p.add_argument(
        "--corrective-only",
        action="store_true",
        help="Append stage 6 to a matching five-stage report.",
    )
    args = p.parse_args()
    if args.corrective_only:
        args.stages = 6
    if args.stages == 6 and not (
        os.getenv("GEMINI_API_KEY") and os.getenv("GEMINI_MODEL")
    ):
        p.error(
            "Stage 6 requires GEMINI_API_KEY and GEMINI_MODEL. Stages 1–5 are offline."
        )
    if args.budget_tokens <= 0 or (args.limit is not None and args.limit < 1):
        p.error("Budget and limit must be positive.")
    if args.suite.stem not in {"public_httpx", "obfuscated_eval"}:
        p.error("Use public_httpx.jsonl or obfuscated_eval.jsonl")
    public = args.suite.stem == "public_httpx"
    root = Path(".data/httpx" if public else "eval/fixture")
    cases = [
        json.loads(line) for line in args.suite.read_text(encoding="utf8").splitlines()
    ]
    if public:
        from src.ingest import git

        if git(
            root, "rev-parse", "HEAD"
        ).decode().strip() != "26d48e0634e6ee9cdc0533996db289ce4b430177" or git(
            root, "-c", "core.autocrlf=true", "status", "--porcelain"
        ):
            p.error("Use a clean HTTPX 0.28.1 checkout for these line labels.")
    cases = [c for c in cases if c["gold"]][: args.limit] + [
        c for c in cases if not c["gold"]
    ][: args.limit]
    report = Path("eval") / (
        args.suite.stem + ("-sample" if args.limit else "") + ".md"
    )
    output = [
        f"## {args.suite.stem} · {len(cases)} questions · CPU · {args.budget_tokens} tokens",
        "",
        "Stage | Recall | MRR | Verified citation precision | Abstention F1 | p95 ms",
        "---|---:|---:|---:|---:|---:",
    ]
    db = vectors = None
    if args.corrective_only:
        prior = report.read_text(encoding="utf8").splitlines()
        if (
            prior[:4] != output
            or len(prior) < 9
            or not prior[8].startswith("Reranked |")
        ):
            p.error("Run offline stages with the same suite and budget first.")
        output = prior[:9]
    for stage, title in enumerate(
        ["Fixed dense", "AST dense", "Hybrid", "Graph", "Reranked", "Corrective"], 1
    ):
        if stage > args.stages:
            break
        if args.corrective_only and stage not in (2, 6):
            continue
        if stage <= 2:
            if vectors is not None:
                vectors.client.close()
                db.close()
            folder = Path(".data") / (
                ("httpx" if public else "opaque") + ("-fixed" if stage == 1 else "-ast")
            )
            if public and stage == 2:
                folder = Path(".data/bench/index")
            db = connect(folder)
            update(db, local(root), "", root.name, stage == 1)
            vectors = Vectors(folder, offline=True)
            vectors.sync(db)
            if args.corrective_only:
                continue
        recall = []
        rr = []
        times = []
        tp = fp = fn = valid = total = 0
        if stage == 6:
            # Spread negative examples throughout the run in case daily quota runs out.
            pos = [c for c in cases if c["gold"]]
            neg = [c for c in cases if not c["gold"]]
            cases = (
                [
                    c
                    for group in range(len(neg))
                    for c in [
                        *pos[
                            group * len(pos) // len(neg) : (group + 1)
                            * len(pos)
                            // len(neg)
                        ],
                        neg[group],
                    ]
                ]
                if neg
                else pos
            )
            log = folder / "corrective.jsonl"
            log.write_text("", encoding="utf8")
        for number, case in enumerate(cases, 1):
            start = time.perf_counter()
            q = case["question"]
            gold = case["gold"]
            if stage == 6:
                from src.crag import answer

                before = db.total_changes
                try:
                    result = answer(
                        db, q, vectors, args.budget_tokens, judge=grade_with_retry
                    )
                except BenchmarkPaused as error:
                    vectors.client.close()
                    db.close()
                    raise SystemExit(
                        f"{error}. Completed {number - 1}/{len(cases)}. Cached grades retained."
                    ) from None
                pack = result["evidence"]
                abstain = result["status"] == "INSUFFICIENT"
                tp += int(abstain and not gold)
                fp += int(abstain and bool(gold))
                fn += int(not abstain and not gold)
                valid += result["valid"]
                total += result["total"]
                record = {k: result[k] for k in ("status", "answer", "valid", "total")}
                record.update(
                    question=q,
                    model=os.environ["GEMINI_MODEL"],
                    calls=db.total_changes - before,
                    elapsed_ms=round(1000 * (time.perf_counter() - start)),
                    spans=[[r["path"], r["start"], r["end"]] for r in pack],
                )
                with log.open("a", encoding="utf8") as stream:
                    stream.write(json.dumps(record) + "\n")
                print(
                    f"{args.suite.stem} {number}/{len(cases)} {result['status']} {result['valid']}/{result['total']} citations, {record['calls']} new grades",
                    flush=True,
                )
            else:
                pack = retrieve(db, q, vectors, stage, args.budget_tokens)
            times.append(1000 * (time.perf_counter() - start))
            if gold:
                hits = [
                    next(
                        (
                            i
                            for i, r in enumerate(pack, 1)
                            if r["path"] == path and r["start"] <= line <= r["end"]
                        ),
                        0,
                    )
                    for path, line in gold
                ]
                recall.append(sum(bool(h) for h in hits) / len(gold))
                rr.append(max((1 / h for h in hits if h), default=0))
        precision = f"{valid / total:.3f}" if total else "—"
        f1 = (
            f"{2 * tp / (2 * tp + fp + fn):.3f}"
            if stage == 6 and 2 * tp + fp + fn
            else "—"
        )
        output.append(
            f"{title} | {statistics.mean(recall):.3f} | {statistics.mean(rr):.3f} | {precision} | {f1} | {sorted(times)[math.ceil(0.95 * len(times)) - 1]:.0f}"
        )
        print(output[-1], flush=True)
        if stage == 6:
            output.extend(
                [
                    "",
                    f"Stage six used `{os.environ['GEMINI_MODEL']}`. The verifier accepted {valid} of {total} proposed citations. The system returned cited answers for {len(recall) - fp} of {len(recall)} in-scope questions and abstained on {tp} of {tp + fn} out-of-scope questions.",
                ]
            )
    report.write_text("\n".join(output) + "\n", encoding="utf8")
    vectors.client.close()
    db.close()


if __name__ == "__main__":
    run()
