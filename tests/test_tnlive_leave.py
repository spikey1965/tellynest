import asyncio

from tnlive import addon
from tnlive.proxy import Session


def test_a_viewer_who_goes_mid_piece_gives_the_connection_back():
    async def run():
        s, q = Session(1), asyncio.Queue()
        s.clients[q] = "x"; q.put_nowait(b"a" * 1000); stuck = asyncio.Event()
        async def receive(): await asyncio.Event().wait()
        async def send(m):
            if m["type"] == "http.response.body": stuck.set(); await asyncio.Event().wait()      # the viewer stopped reading
        r = addon._Channel(s, q); t = asyncio.create_task(r({"type": "http", "asgi": {"spec_version": "2.3"}}, receive, send))
        await asyncio.wait_for(stuck.wait(), 2); assert s.clients
        t.cancel(); await asyncio.gather(t, return_exceptions=True)
        assert not s.clients and s.linger                       # gone at once, and the short wait before closing has begun
        s.linger.cancel(); await r.body_iterator.aclose()
    asyncio.run(run())


def test_the_converted_version_and_the_channel_under_it_dont_wait_one_after_the_other(monkeypatch):
    m = addon.manager
    async def run(other):
        base, v, q = Session(1), None, asyncio.Queue()
        v = Session(1, "aac", parent=base); v.pq = asyncio.Queue(); base.clients[v.pq] = "aac"; base.variant_qs[v.pq] = v; v.clients[q] = "x"
        if other: base.clients[asyncio.Queue()] = "someone else"
        base.task = asyncio.create_task(asyncio.Event().wait()); v.task = asyncio.create_task(m._run_variant(v)); await asyncio.sleep(0.05)
        m.leave(v, q); assert not base.task.done(); await asyncio.sleep(0.45)
        done = base.task.done(); base.task.cancel(); v.task.cancel(); await asyncio.gather(base.task, v.task, return_exceptions=True)
        if base.linger: base.linger.cancel()
        return done
    monkeypatch.setattr("tnlive.config.LINGER", 0.3)
    assert asyncio.run(run(False)) is True          # one wait, then both are gone
    assert asyncio.run(run(True)) is False          # someone else is watching the channel: it stays
