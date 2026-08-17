from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any

_subscribers: dict[str, list[asyncio.Queue]] = defaultdict(list)


def subscribe(topic: str = "cases") -> asyncio.Queue:
    q: asyncio.Queue = asyncio.Queue()
    _subscribers[topic].append(q)
    return q


def unsubscribe(q: asyncio.Queue, topic: str = "cases") -> None:
    if q in _subscribers[topic]:
        _subscribers[topic].remove(q)


async def publish(event: dict[str, Any], topic: str = "cases") -> None:
    for q in list(_subscribers[topic]):
        await q.put(event)
