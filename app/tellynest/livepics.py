"""0.54: small copies of the pictures on live sport cards (from the TV guide or Sportarr), made in the background.

A picture's address is only ever fetched here, never by the browser: the card asks /api/live/pic/<id>. Each copy is a 320 px
(1280 px for the banner) JPEG in art/live/, made with ffmpeg from at most 2 MB of a real picture (JPEG, PNG, WebP or GIF). A picture nobody has asked
for in 30 days is removed; one that fails three times is left alone."""
import hashlib
import logging
import os
import re
import subprocess
import threading
import time
import urllib.request

from . import db

log = logging.getLogger("tellynest")
MOST = 2 * 1024 * 1024
KEEP = 30 * 86400
TRIES = 3
ID = re.compile(r"[0-9a-f]{20}")
_wake = threading.Event()
MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"GIF87a", b"GIF89a")


def folder():
    return os.path.join(db.DATA, "art", "live")


def path(pid):
    return os.path.join(folder(), pid + ".jpg")


def _id(url):
    return hashlib.sha256(url.encode()).hexdigest()[:20]


def want(c, url, now=None, wide=False):
    """The picture's id when its small copy is ready, else None (and it's made soon). Only http(s) addresses."""
    if not isinstance(url, str) or not re.match(r"https?://[^\s]{3,1000}$", url):
        return None
    now = int(now or time.time())
    pid = _id("wide " + url if wide else url)
    r = c.execute("SELECT made, used FROM live_pics WHERE id=?", (pid,)).fetchone()
    if not r:
        c.execute("INSERT OR IGNORE INTO live_pics(id, url, made, tries, used, wide) VALUES(?,?,0,0,?,?)", (pid, url, now, int(wide)))
        _wake.set()
        return None
    if r["used"] < now - 3600:
        c.execute("UPDATE live_pics SET used=? WHERE id=?", (now, pid))
    return pid if r["made"] and os.path.exists(path(pid)) else None


def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Tellynest"})
    with urllib.request.urlopen(req, timeout=15) as r:
        data = r.read(MOST + 1)
    if len(data) > MOST:
        raise ValueError("too big")
    if not (data.startswith(MAGIC) or data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
        raise ValueError("not a picture")
    return data


def make(pid, url, wide=False):
    os.makedirs(folder(), exist_ok=True)
    src, dst = path(pid) + ".src", path(pid)
    try:
        with open(src, "wb") as f:
            f.write(_get(url))
        subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", src, "-vf", f"scale='min({1280 if wide else 320},iw)':-2", "-frames:v", "1", "-q:v", "5", "-f", "image2", dst + ".part"],
                       check=True, timeout=30, capture_output=True)
        os.replace(dst + ".part", dst)
        return True
    finally:
        for p in (src, dst + ".part"):
            if os.path.exists(p):
                os.remove(p)


def once(now=None):
    now = int(now or time.time())
    with db.conn() as c:
        jobs = [dict(r) for r in c.execute("SELECT id, url, wide FROM live_pics WHERE made=0 AND tries<? ORDER BY used DESC LIMIT 40", (TRIES,))]
    for j in jobs:
        try:
            ok = make(j["id"], j["url"], j["wide"])
        except Exception as e:
            ok = False
            log.debug("live picture %s: %s", j["id"], type(e).__name__)
        with db.conn() as c:
            c.execute("UPDATE live_pics SET made=?, tries=tries+? WHERE id=?", (now if ok else 0, 0 if ok else 1, j["id"]))
    with db.conn() as c:
        old = [r["id"] for r in c.execute("SELECT id FROM live_pics WHERE used<?", (now - KEEP,))]
        for pid in old:
            if os.path.exists(path(pid)):
                os.remove(path(pid))
        c.executemany("DELETE FROM live_pics WHERE id=?", [(p,) for p in old])
    return len(jobs)


def run_forever(stop):
    while not stop.is_set():
        try:
            once()
        except Exception:
            log.exception("live pictures")
        _wake.wait(600)
        _wake.clear()
