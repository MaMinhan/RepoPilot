"""Live benchmark. Run in a standalone process, uses configured DB and paid LLM."""
import argparse
import asyncio
import json
import tempfile
from pathlib import Path
from time import perf_counter

from app.api.v1 import workbench as w
from app.evaluation import CASES, audit

DEFAULT = ['missing-key', 'httpx-httpstatuserror', 'invalid-json']


async def run(keys, concurrency):
    if w.get_settings().redis_url:
        raise RuntimeError("Set REDIS_URL='' for the isolated in-process benchmark")
    gate = asyncio.Semaphore(concurrency)
    async def one(key):
        case = next(c for c in CASES if c['id'] == key)
        async with gate:
            start = perf_counter()
            payload = w.TaskCreateRequest(description=case['description']+' '+case['error'],
                                          package=case['package'], version=case['version'])
            uid = (await w.launch(payload))['id']
            ack = perf_counter()-start
            stages = {}
            while True:
                r = w.detail(uid)
                for e in r['events']:
                    if e['kind'] in ('node','report_stage'):
                        stages.setdefault(e['name'], round(perf_counter()-start,3))
                if any(e['kind']=='duration' for e in r['events']):
                    break
                await asyncio.sleep(.25)
            tokens = [e['total_tokens'] for e in r['events'] if e['kind']=='llm_usage']
            return dict(case=key, phase=r['phase'], original=bool(r['original']),
                        ack_ms=round(ack*1000,2), stages=stages,
                        seconds=next(e['seconds'] for e in r['events'] if e['kind']=='duration'),
                        calls=sum(e['kind']=='tool' for e in r['events']),
                        tokens=sum(tokens) if tokens and None not in tokens else None,
                        stats=audit(r) if r['result'] else None)
    previous = w.store
    try:
        with tempfile.TemporaryDirectory() as tmp:
            w.store = Path(tmp)/'bench.db'
            w.initialize()
            start = perf_counter()
            rows = await asyncio.gather(*(one(key) for key in keys))
            return dict(concurrency=concurrency, elapsed=perf_counter()-start, rows=rows)
    finally:
        w.store = previous


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('-j', type=int, choices=range(1,5), default=3)
    parser.add_argument('--case', action='append', choices=[c['id'] for c in CASES])
    args = parser.parse_args()
    print(json.dumps(asyncio.run(run(args.case or DEFAULT, args.j)), ensure_ascii=False, indent=2))
