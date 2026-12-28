"""Offline retrieval comparison and report audit. No model calls by default."""
import argparse
import asyncio
import json
import math
import sys
from pathlib import Path
from statistics import mean
from types import SimpleNamespace

import httpx

from app.rag.bm25 import BM25Retriever
from app.rag.search import rank_diagnostic

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "app/data/error_cases.json").read_text())
GOLD = {case["id"]: {case["evidence_id"]} for case in CASES}
CORPUS = json.loads((ROOT / "app/data/rag_corpus.json").read_text())


def ranking(ids, gold, k):
    if not gold or k < 1:
        raise ValueError("Require gold labels and positive k")
    ids = list(dict.fromkeys(ids))
    hits = [i for i, key in enumerate(ids, 1) if key in gold]
    discount = lambda i: 1 / math.log2(i + 1)
    ideal = sum(discount(i) for i in range(1, min(k, len(gold)) + 1))
    return {f"recall@{k}": sum(i <= k for i in hits) / len(gold),
            "rr": 1 / hits[0] if hits else 0,
            f"ndcg@{k}": sum(discount(i) for i in hits if i <= k) / ideal}


def retrieval(cases, k, symptoms=False):
    rows = []
    for case in cases:
        gold = GOLD[case["id"]]
        docs = {i: SimpleNamespace(id=i, content=name + "\n" + doc["text"], name=name)
                for i, (name, doc) in enumerate(CORPUS.items())}
        if not gold <= {d.name for d in docs.values()}:
            raise ValueError("Gold document absent")
        query = case["description"] + " " + case["error"]
        if symptoms:
            query = case["title"]
        scores = BM25Retriever().retrieve(query, list(docs.values()), top_k=len(docs))
        for method, order in [("bm25", scores), ("bm25_exception", dict(
                rank_diagnostic(query, list(docs.values()))))]:
            ids = [docs[i].name for i in order]
            rows.append(dict(case=case["id"], method=method, top=ids[:k],
                             **ranking(ids, gold, k)))
    summary = {}
    for method in sorted({r["method"] for r in rows}):
        group = [r for r in rows if r["method"] == method]
        summary[method] = {key if key != "rr" else "mrr": mean(r[key] for r in group)
                           for key in (f"recall@{k}", "rr", f"ndcg@{k}")}
    return dict(summary=summary, rows=rows)


def ratio(a, b):
    return a / b if b else None


def quality(stage):
    reviews = stage["reviews"]
    fields = set(stage["missing_citations"])
    supported = set()
    count = 0
    for review in reviews:
        field = review["citation"]["field"]
        fields.add(field)
        if review["support"] == "supported" and not review["overstates_certainty"]:
            supported.add(field)
            count += 1
    return dict(fields=len(fields), supported_fields=len(supported),
                citations=len(reviews), supported_citations=count)


def audit(run):
    result = run["result"]
    events = run["events"]
    tokens = [e["total_tokens"] for e in events if e["kind"] == "llm_usage"]
    duration = [e["seconds"] for e in events if e["kind"] == "duration"]
    complete = len(duration) == 1 and not any(e["kind"] == "attempt" for e in events)
    return dict(id=run["id"], status=result["status"],
                before=quality(result["before"]), final=quality(result.get("after") or result["before"]),
                revised=result.get("after") is not None,
                tokens=sum(tokens) if complete and tokens and None not in tokens else None,
                seconds=duration[0] if complete else None)


def aggregate(rows):
    summary = {"runs": len(rows)}
    for stage in ("before", "final"):
        totals = {key: sum(row[stage][key] for row in rows)
                  for key in ("fields", "supported_fields", "citations", "supported_citations")}
        summary[stage] = dict(**totals,
            faithfulness=ratio(totals["supported_fields"], totals["fields"]),
            citation_support=ratio(totals["supported_citations"], totals["citations"]))
    attempts = [r for r in rows if r["revised"]]
    passed = sum(r["status"] == "revised" for r in attempts)
    summary.update(attempts=len(attempts), passed=passed, revision_success=ratio(passed, len(attempts)))
    for key in ("seconds", "tokens"):
        values = sorted(r[key] for r in rows if r[key] is not None)
        summary[key] = dict(n=len(values), mean=mean(values) if values else None,
                            p95=values[math.ceil(.95 * len(values))-1] if values else None)
    return summary


async def live(cases):
    from app.api.v1 import workbench as w
    w.initialize(mark_interrupted=False)
    ids = []
    for case in cases:
        key = (await w.launch(w.TaskCreateRequest(
            description=case["description"] + " " + case["error"],
            package=case["package"], version=case["version"])))["id"]
        print(case["id"], key, file=sys.stderr)
        async with asyncio.timeout(600):
            while not any(e["kind"] == "duration" for e in w.detail(key)["events"]):
                await asyncio.sleep(.25)
        ids.append(key)
    return ids


def main():
    from app.api.v1 import workbench as w
    parser = argparse.ArgumentParser()
    parser.add_argument("-k", type=int, default=3)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--run", action="append", help="Saved task UUID (repeatable)")
    group.add_argument("--live", action="store_true", help="Create real workbench tasks using configured LLM")
    parser.add_argument("--case", choices=list(GOLD), action="append")
    args = parser.parse_args()
    cases = json.loads((ROOT / "app/data/error_cases.json").read_text())
    cases = [c for c in cases if not args.case or c["id"] in args.case]
    report = dict(python=sys.version.split()[0], httpx=httpx.__version__, retrieval=retrieval(cases, args.k))
    report["symptoms"] = retrieval(cases, args.k, symptoms=True)
    ids = asyncio.run(live(cases)) if args.live else args.run or []
    rows, failed = [], []
    for key in dict.fromkeys(ids):
        run = w.detail(key)
        if run["result"]:
            rows.append(audit(run))
        else:
            failed.append(key)
    report.update(agent=aggregate(rows), tasks=rows, incomplete=failed)
    print(json.dumps(report, indent=2))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
