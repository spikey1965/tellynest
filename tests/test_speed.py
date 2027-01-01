"""0.77: Check my connection"""
import http.server
import threading
import time

import pytest

from tellynest import chancheck, live, main, speed
from test_player import env, web  # noqa: F401


def packet(t, pid=256):
    """One TS packet that carries the channel's clock"""
    n = int(t * 90000)
    return bytes([0x47, pid >> 8, pid & 255, 0x30, 183, 0x10, n >> 25 & 255, n >> 17 & 255, n >> 9 & 255, n >> 1 & 255, (n & 1) << 7, 0]) + b"\xff" * 176


def test_clock():
    c = speed.Clock(); data = b"".join(packet(100 + i / 10) for i in range(51)); assert c.feed(data) == pytest.approx(5, abs=.01)
    a, b = speed.Clock(), b"junk" + data
    for i in range(0, len(b), 77): a.feed(b[i:i + 77])                       # in odd pieces, and starting out of step
    assert a.secs == pytest.approx(5, abs=.11)
    c.feed(packet(9000) + packet(9001) + packet(3) + packet(4)); assert c.secs == pytest.approx(7, abs=.01)           # jumps count as nothing
    c.feed(packet(50, pid=300) + packet(60, pid=300)); assert c.secs == pytest.approx(7, abs=.01)                     # another programme's clock
    assert speed.Clock().feed(b"") == 0 and speed.Clock().feed(b"\x00" * 5000) == 0


def play(steps, end=40):
    p = speed.Player(0)
    for now, have in steps: p.tick(now, have)
    p.tick(end, steps[-1][1]); return p


def test_player():
    p = play([(t / 2, 5 + t / 2) for t in range(80)]); assert p.stops == 0 and p.stalled == 0 and p.began == 0
    p = play([(0, 30)] + [(t, 30) for t in range(1, 29)] + [(29, 60)]); assert p.stalled == 0                          # a burst every half minute is enough
    p = play([(0, 18), (30, 48)]); assert p.stops == 1 and p.stalled == pytest.approx(12) and p.have == 48              # 18 seconds in hand, then nothing for 30
    p = play([(0, 1), (20, 2)]); assert p.began is None


def R(**k): return {"why": "", "bytes": 9, "sound": True, "start": 2.0, "stalled": 0.0, "gap": .5} | k


def test_what_it_says():
    s = lambda **k: speed.said(R(**k))[:2]
    assert s() == ("good", "Steady") and s(gap=9) == ("mid", "It comes in bursts") and s(start=15) == ("mid", "Slow to start")
    assert s(stalled=12.2) == ("bad", "It stops and starts") and s(start=None) == ("bad", "It wouldn't have started")
    assert s(sound=False) == ("bad", "Broken sound") and s(sound=None) == ("good", "Steady")
    assert s(why="none")[0] == "bad" and s(bytes=0) == ("bad", "Nothing came") and s(why="busy") == ("mid", "Not tested")


@pytest.fixture()
def provider(monkeypatch):
    """A provider that sends what the test says: [(seconds to wait, seconds of TV)]"""
    plan = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            if not plan: self.send_response(404); self.end_headers(); return
            self.send_response(200); self.end_headers(); t = 10.0
            try:
                for wait, secs in plan:
                    time.sleep(wait); self.wfile.write(b"".join(packet(t + i / 10) * 9 for i in range(int(secs * 10)))); self.wfile.flush(); t += secs
            except OSError: pass

        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(live, "stream_url", lambda cid: f"http://127.0.0.1:{srv.server_address[1]}/x"); monkeypatch.setattr(speed, "LENGTH", 6); monkeypatch.setattr(speed, "WAIT", 3)
    monkeypatch.setattr(chancheck, "_room", lambda cid: True); monkeypatch.setattr(chancheck, "_look", lambda d: (1080, 25)); monkeypatch.setattr(speed, "_sound", lambda d: True)
    yield plan
    srv.shutdown()


def test_whole_run(provider):
    def go(plan): provider[:] = plan; j = {"name": "Test", "running": True}; speed._run(1, j); assert not j["running"]; return j
    j = go([(0, 5)] + [(.25, .5)] * 30); assert j["title"] == "Steady" and j["height"] == 1080 and len(j["bars"]) == 3 and min(j["bars"]) > 0 and j["mbit"] > 0
    j = go([(0, 3.5), (5.2, 6)]); assert j["title"] == "It stops and starts"
    j = go([(0, 1)]); assert j["title"] == "It wouldn't have started"                         # it hung up
    assert go([])["title"] == "Nothing came"


def test_busy_isnt_tested(provider, monkeypatch):
    provider[:] = [(0, 5)]; monkeypatch.setattr(chancheck, "_room", lambda cid: False); j = {"name": "T"}; speed._run(1, j); assert j["title"] == "Not tested" and j["bars"] == []


def test_pieces(web):
    r = web.get("/api/speed?mb=2"); assert r.status_code == 200 and len(r.content) == 2 << 20 and "no-store" in r.headers["cache-control"] and "content-encoding" not in r.headers
    assert web.get("/api/speed?mb=33").status_code == 422 and web.get("/api/speed?mb=0").status_code == 422 and speed._busy["n"] == 0
    speed._busy["n"] = 3
    try: assert web.get("/api/speed").status_code == 429
    finally: speed._busy["n"] = 0


def test_who_may(web):
    assert main.TV_MAY.fullmatch("/api/speed") and main.TV_MAY.fullmatch("/api/speed/live") and not main.TV_MAY.fullmatch("/api/speed/other")
    assert web.post("/api/speed/live", json={"channel": 999999}).status_code == 400
    assert web.get("/api/speed/live", headers={main.OUTSIDE: "1"}).status_code == 403                # nobody is an admin from outside
