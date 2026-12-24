"""Send clouds to a running API and see how it holds up.

Usage: python scripts/load.py <address> <test name> [count] [fault]
Faults: none, widths (twice too wide), units (speed in metres per second)
"""

import asyncio
import sys
import time

import httpx

AT_ONCE = 10


def broken(cloud: dict[str, float], fault: str) -> dict[str, float]:
    if fault == "widths":
        return cloud | {"half_width": min(90.0, cloud["half_width"] * 2)}
    if fault == "units":
        return cloud | {"speed": cloud["speed"] * 1000}
    return cloud


async def main(address: str, name: str, count: int = 200, fault: str = "none") -> None:
    async with httpx.AsyncClient(base_url=address, headers={"X-Test": name}, timeout=30) as http:
        clouds = (await http.get("/data/sample.json")).json()
        gate = asyncio.Semaphore(AT_ONCE)

        async def send(i: int) -> None:
            async with gate:
                await http.post("/v1/what-if", json=broken(clouds[i % len(clouds)], fault))

        began = time.perf_counter()
        await asyncio.gather(*(send(i) for i in range(count)))
        took = time.perf_counter() - began
        seen = (await http.get("/v1/watch", params={"test": name})).json()
    rang = [g["name"] for g in seen["gauges"] if g["value"] is not None and g["value"] > g["limit"]]
    print(f"{count} requests in {took:.1f} s, {count / took:.0f} a second")
    print(f"median {seen['median_ms']} ms, 1 in 20 over {seen['slow_ms']} ms")
    print(f"failed {seen['failed']}, refused {seen['refused']}, alarms: {rang or 'none'}")


if __name__ == "__main__":
    extra = sys.argv[3:]
    count = int(extra[0]) if extra else 200
    asyncio.run(main(sys.argv[1], sys.argv[2], count, extra[1] if len(extra) > 1 else "none"))
