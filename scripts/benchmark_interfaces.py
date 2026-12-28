"""Read-only ASGI measurements plus two sandboxed MCP turns."""
import asyncio
import json
from time import perf_counter

import httpx

from app.api.v1 import workbench as w
from app.main import app
from app.mcp_host import run_turn


async def main():
    key = next(r['id'] for r in w.history() if r['phase']=='已完成')
    data = {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://localhost') as client:
        for label, url in [('history','/api/v1/workbench'), ('detail','/api/v1/workbench/'+key)]:
            async def read():
                start = perf_counter()
                response = await client.get(url)
                response.raise_for_status()
                return round((perf_counter()-start)*1000,3)
            await read()
            values = []
            for _ in range(10):
                values.extend(await asyncio.gather(*(read() for _ in range(10))))
            data[label] = dict(ms=values, p95=sorted(values)[94], median=sum(sorted(values)[49:51])/2)
    previous = {}
    for label, query in [('first','HTTPX 0.28.1 报 httpx.PoolTimeout'),
                         ('compare','对比上一轮，HTTPX 0.28.1 现在报 httpx.ReadTimeout')]:
        start = perf_counter()
        previous = await run_turn(query, previous)
        data[label] = dict(seconds=perf_counter()-start, calls=len(previous['tool_calls']),
                           errors=previous['errors'], comparison=previous['comparison'])
    print(json.dumps(data, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    asyncio.run(main())
