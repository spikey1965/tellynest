"""0.77: Check my connection. Two tests that say where a picture that stops and starts comes from.

This device: it fetches pieces that can't be squeezed smaller, and times them itself. Nothing leaves the house for it.
The live TV provider: one channel is read for 40 seconds through the same connections as watching it. Each piece of a channel says which
moment of TV it belongs to, so what arrived can be held against the clock: would a player have run dry, and for how long?"""
import asyncio
import logging
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request

from . import chancheck, db, live

log = logging.getLogger("tellynest")
BLOCK, MOST = os.urandom(1 << 20), 32               # 1 MB, and the biggest piece in MB
LENGTH, WAIT, READY, HEAD = 40, 60, 3.0, 10_000_000     # seconds watched; for the channel to start; of TV a player waits for before it (re)starts; bytes kept to look at
_busy = {"n": 0}
_lock = threading.Lock()
_job = {}


async def piece(mb):
    for _ in range(mb):
        yield BLOCK
        await asyncio.sleep(0)


class Clock:
    """Seconds of TV in a transport stream, from its own clock (PCR). A jump in it, such as another stream taking over, counts as nothing."""

    def __init__(self):
        self.left, self.pid, self.last, self.secs = b"", None, None, 0.0

    def feed(self, data):
        d = self.left + data
        i, n = 0, len(d)
        while i + 188 <= n:
            if d[i] != 0x47:                        # out of step: on to the next place two packets start
                i = d.find(b"\x47", i + 1)
                while i >= 0 and i + 188 < n and d[i + 188] != 0x47:
                    i = d.find(b"\x47", i + 1)
                if i < 0:
                    i = n
                continue
            if d[i + 3] & 0x20 and d[i + 4] >= 7 and d[i + 5] & 0x10:
                pid = (d[i + 1] & 0x1F) << 8 | d[i + 2]
                if self.pid in (None, pid):
                    b = d[i + 6:i + 11]
                    t = (b[0] << 25 | b[1] << 17 | b[2] << 9 | b[3] << 1 | b[4] >> 7) / 90000
                    if self.last is not None and 0 < t - self.last < 10:
                        self.secs += t - self.last
                    self.pid, self.last = pid, t
            i += 188
        self.left = d[i:]
        return self.secs


class Player:
    """A player without a screen: it starts with a few seconds in hand, stops when it runs out, and starts again the same way."""

    def __init__(self, at):
        self.at, self.have, self.used, self.playing, self.began, self.stalled, self.stops = at, 0.0, 0.0, False, None, 0.0, 0

    def tick(self, now, have):
        gone, self.at = now - self.at, now
        if self.playing:
            self.used += gone
            if self.used > self.have:
                self.stalled += self.used - self.have
                self.used, self.playing = self.have, False
                self.stops += 1
        elif self.began is not None:
            self.stalled += gone
        self.have = have
        if not self.playing and self.have - self.used >= READY:
            self.playing = True
            if self.began is None:
                self.began = now


def _sound(head):
    """Does the channel have sound that can be played? None when it has no sound at all."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-probesize", "60M", "-analyzeduration", "12M", "-select_streams", "a:0", "-show_entries", "stream=codec_name", "-of", "csv=p=0", "-"], input=head, capture_output=True, timeout=20)
        if not r.stdout.strip():
            return None
        r = subprocess.run(["ffmpeg", "-v", "quiet", "-i", "-", "-map", "0:a:0", "-t", "5", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], input=head, capture_output=True, timeout=20)
        return len(r.stdout) > 8000
    except (OSError, subprocess.TimeoutExpired):
        return None


def said(r):
    """(good, middling or bad; what to call it; what it means)"""
    n = round(r["stalled"])
    if r["why"] == "busy":
        return "mid", "Not tested", "All your TV connections are needed right now, or a recording starts soon. Try again later."
    if r["why"] or not r["bytes"]:
        return "bad", "Nothing came", "Your TV provider didn't send this channel. Try another one. If they all do this, it's the provider or your broadband."
    if r["sound"] is False:
        return "bad", "Broken sound", "This channel's sound can't be played, so the channel won't start. That's in what your provider sends."
    if r["start"] is None:
        return "bad", "It wouldn't have started", "Too little came from your TV provider in 40 seconds to start the picture."
    if n >= 2:
        return "bad", "It stops and starts", f"The picture would have stopped for {n} seconds out of {LENGTH}. This is between your TV provider and your home, not your TV or Wi-Fi."
    if r["start"] >= 12:
        return "mid", "Slow to start", f"It took {round(r['start'])} seconds to get going, then it was steady."
    if r["gap"] >= 4:
        return "mid", "It comes in bursts", f"Nothing came for {round(r['gap'])} seconds at one point, but enough had arrived before that to keep playing."
    return "good", "Steady", "Your TV provider is sending this channel well. If it still stops, test the device you're watching on."


def _read(cid, got, stop):
    try:
        with urllib.request.urlopen(live.stream_url(cid), timeout=WAIT) as r:
            while not stop.is_set() and (b := r.read1(65536)):
                got.append((time.monotonic(), b))
    except urllib.error.HTTPError as e:
        got.append((time.monotonic(), "busy" if "connections in use" in e.read(500).decode("utf-8", "replace") else "none"))
        return
    except OSError:
        pass
    got.append((time.monotonic(), ""))


def _watch(cid, job):
    got, stop, t0 = [], threading.Event(), time.monotonic()
    threading.Thread(target=_read, args=(cid, got, stop), daemon=True).start()
    clock, head, r, first, last, p, over = Clock(), bytearray(), {"bytes": 0, "gap": 0.0, "stalled": 0.0, "start": None, "why": "", "sound": None, "height": 0, "bars": []}, None, None, None, False
    bars = [0] * (LENGTH // 2)
    try:
        while not over:
            time.sleep(0.1)
            now = time.monotonic()
            while got:
                at, b = got.pop(0)
                if isinstance(b, str):
                    r["why"], over = b if first is None else "", True
                    if first is None and not b:
                        r["why"] = "none"
                    break
                if first is None:
                    first = last = at
                    p = Player(at)
                if at - first >= LENGTH:
                    continue
                r["gap"], last = max(r["gap"], at - last), at
                r["bytes"] += len(b)
                bars[int((at - first) // 2)] += len(b)
                if len(head) < HEAD:
                    head += b
                p.tick(at, clock.feed(b))
            if first is None:
                over = over or now - t0 > WAIT
                continue
            job["left"] = max(0, round(LENGTH - (now - first)))
            if now - first >= LENGTH:
                over = True
        if first is not None:                       # a stream that ended early is as good as one that went quiet
            p.tick(first + LENGTH, clock.secs)
            r["gap"] = max(r["gap"], first + LENGTH - last)
            r["stalled"], r["start"] = p.stalled, p.began and p.began - t0
    finally:
        stop.set()
    job["left"] = 0
    if r["bytes"] > 50_000:
        pic = chancheck._look(bytes(head))
        r["height"], r["sound"] = pic[0] if pic else 0, _sound(bytes(head))
    r["bars"] = [round(b * 8 / 2e6, 1) for b in bars]
    return r


def _run(cid, job):
    if not chancheck._one.acquire(timeout=25):
        r = {"why": "busy"}
    else:
        try:
            r = _watch(cid, job) if chancheck._room(cid) else {"why": "busy"}
        except Exception:
            log.exception("speed: the channel test stopped")
            r = {"why": "none"}
        finally:
            chancheck._one.release()
    r = {"bytes": 0, "gap": 0.0, "stalled": 0.0, "start": None, "sound": None, "height": 0, "bars": []} | r
    mark, title, text = said(r)
    job.update(running=False, left=0, mark=mark, title=title, text=text, bars=r["bars"], height=r["height"], mbit=round(r["bytes"] * 8 / LENGTH / 1e6, 1))
    log.info("speed: %s: %s, %s Mbit/s, longest wait %.1f s, stopped %.1f s", job["name"], title, job["mbit"], r["gap"], r["stalled"])


def start(cid):
    """Begin with a channel, or carry on with the test that's running"""
    with _lock:
        if _job.get("running"):
            return now()
        with db.conn() as c:
            r = c.execute("SELECT name FROM live_channels WHERE id=?", (cid,)).fetchone()
        if not r or not live.playlist_url():
            raise ValueError("That channel is no longer in the list.")
        _job.clear()
        _job.update(channel=cid, name=r["name"], running=True, left=LENGTH, at=int(time.time()))
        threading.Thread(target=_run, args=(cid, _job), daemon=True).start()
    return now()


def now():
    return dict(_job)
