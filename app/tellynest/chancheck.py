"""0.61: does a channel really work? A few seconds of it are fetched through the same shared connections as watching it, and its real
picture size is read. This proves a picture is coming, not what is in it.

One channel is tested at a time, never with the last free IPTV connection, and not when a recording is about to start."""
import json
import subprocess
import threading
import time
import urllib.error
import urllib.request

from . import db, live, media, settings

FIRST, MOST, LONGEST = 1_500_000, 48_000_000, 9        # bytes before the first look, bytes at most, seconds: a 4K channel sends 4 MB a second
GOOD, BAD = 300, 120                            # how long an answer is believed
SOON = 180
_one = threading.Lock()
_known = {}


def _used(cid):
    """(is this channel open already, channels open, the most allowed)"""
    most = settings.get("streams")
    if live.builtin():
        from tnlive import db as tdb
        from tnlive.proxy import manager
        on = {s.channel_id for s in list(manager.sessions.values()) if not s.done and s.parent is None}
        with tdb.conn() as c:
            for r in c.execute("""SELECT DISTINCT src.id, src.max_streams FROM channel_streams cs JOIN streams s ON s.id=cs.stream_id JOIN sources src ON src.id=s.source_id
                                  WHERE cs.channel_id=? AND src.enabled=1 AND src.max_streams>0""", (cid,)):
                most = min(most, r["max_streams"])
    else:
        with media._lock:
            on = {s.channel["id"] for s in media.sessions.values() if s.live}
        with db.conn() as c:
            on |= {r["channel"] for r in c.execute("SELECT DISTINCT channel FROM recordings WHERE status='recording'")}
    return cid in on, len(on), most


def _room(cid):
    from . import recorder
    open_, used, most = _used(cid)
    if open_:
        return True
    with db.conn() as c:
        now = time.time()
        if c.execute("SELECT 1 FROM recordings WHERE status='scheduled' AND start BETWEEN ? AND ?", (now - 3600, now + SOON + recorder.pad()[0])).fetchone():
            return False
    return most - used >= 2


def _look(data):
    """The picture's height and frames a second, or None when there's no picture in it"""
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-probesize", "60M", "-analyzeduration", "12M", "-select_streams", "v:0", "-show_entries", "stream=width,height,avg_frame_rate", "-of", "json", "-"], input=data, capture_output=True, timeout=15).stdout
        s = json.loads(out or "{}").get("streams", [])
        return (s[0]["height"], round(media.rate(s[0].get("avg_frame_rate")) or 0)) if s and s[0].get("height") else None
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
        return None


def check(cid):
    """{"state": "ok" | "bad" | "busy", "height", "fps"}. busy: not tested, because the connections are needed."""
    now = time.time()
    k = _known.get(cid)
    if k and k[0] > now:
        return k[1]
    if not _one.acquire(timeout=25):
        return {"state": "busy"}
    try:
        end = time.time() + 8                   # the last one tested lets go of its connection a few seconds later
        while not _room(cid):
            if time.time() > end:
                return {"state": "busy"}
            time.sleep(0.5)
        data, t, look, pic = bytearray(), time.time(), FIRST, None
        try:
            with urllib.request.urlopen(live.stream_url(cid), timeout=15) as r:
                # the picture's size only comes with a full frame, which can be seconds apart: look, and read on until it's there
                while len(data) < MOST and time.time() - t < LONGEST and (b := r.read1(65536)):
                    data += b
                    if len(data) >= look:
                        if pic := _look(bytes(data)):
                            break
                        look = len(data) * 2
        except urllib.error.HTTPError as e:
            if "connections in use" in e.read(500).decode("utf-8", "replace"):
                return {"state": "busy"}
        except OSError:
            pass
        if not pic and len(data) > 50_000:
            pic = _look(bytes(data))
        out = {"state": "ok", "height": pic[0], "fps": pic[1]} if pic else {"state": "bad"}
        if len(_known) > 2000:
            _known.clear()
        _known[cid] = (time.time() + (GOOD if pic else BAD), out)
        return out
    finally:
        _one.release()
