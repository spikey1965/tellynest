"""0.76.0-beta6: a viewer isn't cut off when the provider sends the first half minute of a channel at once"""
import asyncio

import pytest

from tnlive import proxy


def setup():
    m, s, q = proxy.Manager(), proxy.Session(1), proxy.ViewerQueue()
    s.clients[q] = "viewer"; s.channel_name = "Test"
    return m, s, q


def test_burst_in_small_chunks():
    async def go():
        m, s, q = setup(); left = []; m.leave = lambda s, q: left.append(q)
        for _ in range(2000): m._send(s, b"x" * 12000)                      # 24 MB in small pieces, before the viewer has read anything
        assert not left and q.qsize() == 2000 and q.bytes == 24_000_000
        got = [await q.get() for _ in range(2000)]; assert sum(map(len, got)) == 24_000_000 and q.bytes == 0 and q.empty()
        for _ in range(3000): m._send(s, b"x" * 65536); await q.get()       # one that keeps up is never dropped
        assert not left
    asyncio.run(go())


def test_a_viewer_who_stops_reading_is_still_dropped():
    async def go():
        m, s, q = setup(); left = []; m.leave = lambda s, q: (left.append(q), s.clients.pop(q, None)); n = 0
        while not left and n < 5000: m._send(s, b"x" * 65536); n += 1
        assert n == 64 * 2**20 // 65536 + 1 and left == [q]
        assert q.qsize() == 1 and q.bytes == 0 and await q.get() is None     # its memory is given back, and it's told it's over
    asyncio.run(go())


def test_queue_counts_only_data():
    async def go():
        q = proxy.ViewerQueue(); q.put_nowait(None); q.put_nowait(proxy.NEW_STREAM); q.put_nowait(b"abc"); assert q.bytes == 3
        await q.get(); await q.get(); assert q.bytes == 3; await q.get(); assert q.bytes == 0
        with pytest.raises(asyncio.QueueEmpty): q.get_nowait()
    asyncio.run(go())
