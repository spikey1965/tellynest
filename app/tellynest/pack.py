"""0.70: Pack for a trip. Films and the next unwatched episodes as ordinary MP4 files, to download and play without internet.

They're made one at a time, in the background, and only while nobody's video or channel needs converting. The files are in a hidden
folder next to the recordings: never in /transcode (emptied at every start) or /config (copied by backups and snapshots)."""
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import threading
import time

from . import db, media, recorder, settings

log = logging.getLogger("tellynest.pack")
GB = 1_000_000_000
QUALITY = {"720": "720p, for a laptop or tablet", "480": "480p, for a phone"}
SOUND = 160                             # kbit/s
MIN_FREE = 50 * GB                      # the recorder needs 20 of these
MOST = 40                               # things in one go
STUCK = 600                             # seconds without getting any further
SUBTITLES = None                        # main fills this in: (file, probe, languages) -> (WebVTT text, language, on at the start) or None
now = {"id": None, "part": 0.0, "resting": False}
_wake, _lock, _halt = threading.Event(), threading.Lock(), set()


def folder():
    return os.path.join(recorder.DIR, ".packs")


def file(pid):
    return os.path.join(folder(), f"{int(pid)}.mp4")


def why_not():
    """Why nothing can be packed here, in words, or None"""
    if not settings.get("pack")["on"]:
        return "Packing for a trip is switched off on this server."
    if settings.get("encode")["never"]:
        return "Converting is switched off on this server, so nothing can be packed."
    if not (os.path.isdir(recorder.DIR) and os.access(recorder.DIR, os.W_OK)):
        return "This server has no recordings folder to keep packed files in."
    return None


def qualities():
    top = settings.get("convert")["quality"]
    return [k for k in QUALITY if not top or int(k) <= top]


# ---------- how it would be made ----------
def plan(p, size, quality):
    """(copy the picture or make a new one, height, kbit/s, bytes). A file that's already small enough keeps its picture."""
    v, (height, kbps) = p["video"], media.QUALITY[quality]
    if v["dv"] == 5:
        raise media.CantPlay("Only in Dolby Vision, which can't be packed.")
    if p["duration"] < 1:
        raise media.CantPlay("This file doesn't say how long it is.")
    if v["codec"] == "h264" and v["pix"] in ("yuv420p", "yuvj420p") and not v["interlaced"] and media.size_of(v) <= height + 8 and size * 8 / p["duration"] / 1000 <= kbps * 1.25:
        return "copy", v["h"], kbps, int(size)
    kbps = min(kbps, max(500, int(size * 8 / p["duration"] / 1000 * 1.1)))              # never bigger than it was
    return "convert", height, kbps, int((kbps + SOUND) * 1000 / 8 * p["duration"] * 1.02)


def best(files):
    """The copy to pack from: an ordinary one before 4K, because it's less work and looks the same at this size"""
    def score(f):
        v = (json.loads(f["probe"]) if f["probe"] else {}).get("video") or {}
        return (v.get("dv") == 5, bool(f["uhd"]), bool(v.get("hdr")) or bool(re.search(r"\b(HDR|DV)", f["label"] or "")), -(f["size"] or 0))
    return min(files, key=score)


def args(src, p, mode, height, kbps, audio, engine, out, sub=None):
    """The ffmpeg line: the same picture work as for watching, but into one MP4"""
    a = media.ffmpeg_args(src, p, mode, height, kbps, audio, 0, engine, "/nowhere", look=settings.get("encode")["look"])
    a = a[:a.index("-max_muxing_queue_size")]
    if "-c:a" in a:                                        # always AAC stereo: every phone plays it, and it's small
        i = a.index("-c:a")
        a[i:] = ["-c:a", "aac", "-b:a", f"{SOUND}k", "-ac", "2", "-ar", "48000"]
    if mode == "copy" and "-c:v" in a:
        a += ["-avoid_negative_ts", "make_zero"]
    if sub:
        i = a.index("-i") + 2
        a[i:i] = ["-i", sub[0]]
        a.remove("-sn")
        j = a.index("-dn")
        a[j:j] = ["-map", "1:0"]
        a += ["-c:s", "mov_text", "-metadata:s:s:0", f"language={sub[1]}", "-disposition:s:0", "default" if sub[2] else "0"]
    if audio and media.language(audio["lang"]):
        a += ["-metadata:s:a:0", "language=" + media.language(audio["lang"])]
    return a + ["-progress", out + ".progress", "-max_muxing_queue_size", "1024", "-movflags", "+faststart", "-f", "mp4", out]


# ---------- what's kept ----------
def used(c, user=None):
    """Bytes packed, and still to be packed: one person's, or everybody's"""
    return c.execute("SELECT COALESCE(sum(CASE state WHEN 'ready' THEN size ELSE est END), 0) FROM packed WHERE state<>'failed'" + (" AND username=?" if user else ""), (user,) if user else ()).fetchone()[0]


def room(c, user):
    """How much more this person may pack"""
    s = settings.get("pack")
    free = shutil.disk_usage(recorder.DIR).free - MIN_FREE - c.execute("SELECT COALESCE(sum(est), 0) FROM packed WHERE state IN ('queued','working')").fetchone()[0]
    return max(0, min(s["each"] * GB - used(c, user), s["all"] * GB - used(c), free))


def add(c, user, langs, rows, quality):
    """rows: [(file, title words, bytes)]"""
    c.execute("BEGIN IMMEDIATE")
    if sum(r[2] for r in rows) > room(c, user):
        raise ValueError("There isn't room for all of that. Pick less, choose 480p, or remove something you've packed before.")
    at, n = int(time.time()), 0
    for f, words, est in rows:
        if c.execute("SELECT 1 FROM packed WHERE username=? AND path=? AND state<>'failed'", (user, f["path"])).fetchone():
            continue
        c.execute("DELETE FROM packed WHERE username=? AND path=?", (user, f["path"]))
        c.execute("INSERT INTO packed(username, key, title, season, ep, ep_end, path, quality, langs, state, est, at) VALUES(?,?,?,?,?,?,?,?,?,'queued',?,?)",
                  (user, f["key"], words, f["season"], f["ep"], f["ep_end"], f["path"], quality, json.dumps(langs), est, at))
        n += 1
    return n


def remove(c, user, pid):
    r = c.execute("SELECT * FROM packed WHERE id=? AND username=?", (pid, user)).fetchone()
    if r:
        c.execute("DELETE FROM packed WHERE id=?", (pid,))
        _halt.add(pid)
        _wake.set()
    return r


def drop_file(pid):
    """After the row has really gone"""
    if now["id"] != pid:                       # the worker clears up after itself
        _unlink(file(pid))
        _halt.discard(pid)


def _unlink(p):
    try:
        os.unlink(p)
    except OSError:
        pass


def tidy(start=False):
    """Out of date, or nobody's any more. At a start, what was half made begins again."""
    with db.conn() as c:
        if start:
            c.execute("UPDATE packed SET state='queued' WHERE state='working'")
        c.execute("DELETE FROM packed WHERE state IN ('ready','failed') AND until<?", (int(time.time()),))
        c.execute("DELETE FROM packed WHERE username NOT IN (SELECT username FROM users)")
        keep = {r["id"] for r in c.execute("SELECT id FROM packed")}
        ready = {r["id"] for r in c.execute("SELECT id FROM packed WHERE state='ready'")}
    if not os.path.isdir(folder()):
        return
    for n in os.listdir(folder()):
        m = re.fullmatch(r"(\d+)\.(mp4|part|part\.progress|vtt)", n)
        if m and int(m[1]) != now["id"] and (int(m[1]) not in keep or start and (m[2] != "mp4" or int(m[1]) not in ready)):
            _unlink(os.path.join(folder(), n))


# ---------- making them ----------
def busy():
    """Someone is watching something that needs converting: that goes first"""
    return any(s.mode in ("convert", "live") for s in list(media.sessions.values()))


def _engines(mode, p):
    if mode == "copy":
        return ["copy"]
    v = p["video"]
    if not media.card() or settings.get("convert")["engine"] == "cpu":
        return ["cpu"]
    return (["gpu"] if v["codec"] in media.CUDA and not (v["codec"] == "h264" and "10" in v["pix"]) else []) + ["nvenc", "cpu"]


def _far(path):
    """Seconds made so far, from ffmpeg's own notes"""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.fstat(f.fileno()).st_size - 2000))
            got = re.findall(rb"out_time_us=(\d+)", f.read())
        return int(got[-1]) / 1e6 if got else 0
    except OSError:
        return 0


def _run(cmd, pid, duration, stop):
    """Run it, resting whenever someone's video needs the card. Only time spent working counts as being stuck."""
    out, far, still = cmd[-1], 0.0, 0.0
    with open(out + ".log", "wb") as err:
        proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=err)
    try:
        while proc.poll() is None:
            if stop.is_set() or pid in _halt:
                raise InterruptedError()
            if (wait := busy()) != now["resting"]:
                proc.send_signal(signal.SIGSTOP if wait else signal.SIGCONT)
                now["resting"] = wait
            time.sleep(TICK)
            if now["resting"]:
                continue
            f = _far(out + ".progress")
            still = 0 if f > far else still + TICK
            far, now["part"] = f, min(0.99, f / duration)
            if still > STUCK:
                raise OSError("stuck")
        with open(out + ".log", errors="replace") as e:
            return proc.returncode, e.read()[-300:].strip()
    finally:
        now["resting"] = False
        if proc.poll() is None:
            proc.kill()                 # ends a resting one too
            proc.wait()
        for x in (".progress", ".log"):
            _unlink(out + x)


TICK = 0.5


def subs_off(path):
    """ffmpeg always switches the first subtitles in an MP4 on. This switches them off: still there to pick, not shown by themselves."""
    def boxes(f, start, end):
        while start + 8 <= end:
            f.seek(start)
            h = f.read(16)
            n, head = int.from_bytes(h[:4]), 8
            if n == 1:
                n, head = int.from_bytes(h[8:16]), 16
            if n < head:
                return
            yield h[4:8], start + head, start + n
            start += n
    inside = lambda f, box, name: next(((a, b) for k, a, b in boxes(f, *box) if k == name), None)
    with open(path, "r+b") as f:
        moov = inside(f, (0, os.fstat(f.fileno()).st_size), b"moov")
        for kind, a, b in list(boxes(f, *moov)) if moov else []:
            mdia, tkhd = (inside(f, (a, b), n) for n in (b"mdia", b"tkhd")) if kind == b"trak" else (None, None)
            hdlr = mdia and inside(f, mdia, b"hdlr")
            if not hdlr or not tkhd:
                continue
            f.seek(hdlr[0] + 8)
            if f.read(4) in (b"sbtl", b"text", b"subt"):
                f.seek(tkhd[0] + 3)                     # the last byte of the flags; its first bit is "switched on"
                flags = f.read(1)[0]
                f.seek(tkhd[0] + 3)
                f.write(bytes([flags & 0xFE]))


def make(r, stop):
    """One file. Returns its size and length."""
    with db.conn() as c:
        f = c.execute("SELECT f.*, t.key, t.title, t.kind FROM files f JOIN titles t ON t.id=f.title_id WHERE f.path=?", (r["path"],)).fetchone()
    if not f or not os.path.exists(r["path"]):
        raise media.CantPlay("It's been replaced or removed since. Pack it again.")
    f = dict(f)
    p = media.probe(f)
    mode, height, kbps, est = plan(p, f["size"], r["quality"])
    if shutil.disk_usage(recorder.DIR).free < est + MIN_FREE / 2:
        raise media.CantPlay("The server's disk is too full.")
    langs = json.loads(r["langs"])
    audio = media.pick_audio(p["audio"], None, langs.get("audio") if langs.get("audio") != "file" else "")
    os.makedirs(folder(), exist_ok=True)
    out, vtt = os.path.join(folder(), f"{r['id']}.part"), os.path.join(folder(), f"{r['id']}.vtt")
    try:
        sub = None
        try:
            if SUBTITLES and (got := SUBTITLES(f, p, langs)):
                with open(vtt, "w", encoding="utf-8") as h:
                    h.write(got[0])
                sub = (vtt, got[1], got[2])
        except Exception:
            log.exception("subtitles for a trip")               # without them is better than not at all
        said = ""
        for engine in _engines(mode, p):
            for s in [sub, None] if sub else [None]:
                cmd = args(r["path"], p, mode, height, kbps, audio, engine, out, s)
                code, said = _run((["nice", "-n", "15"] if engine == "cpu" else []) + cmd, r["id"], p["duration"], stop)
                if not code:
                    q = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out], capture_output=True, text=True, timeout=120)
                    got = float(q.stdout.strip() or 0) if not q.returncode else 0
                    if abs(got - p["duration"]) <= max(5, p["duration"] * .02):
                        if s and not s[2]:
                            subs_off(out)
                        size = os.path.getsize(out)
                        os.replace(out, file(r["id"]))
                        return size, got
                    said = f"came out {got:.0f} s long instead of {p['duration']:.0f}"
                log.warning("packing %s with %s failed: %s", os.path.basename(r["path"]), engine, said)
        raise media.CantPlay("This one couldn't be converted.")
    finally:
        _unlink(out)
        _unlink(vtt)


def once(stop):
    """The next one in the queue. True when there was one."""
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT * FROM packed WHERE state='queued' ORDER BY id LIMIT 1").fetchone()
        if not r or why_not():
            return False
        c.execute("UPDATE packed SET state='working' WHERE id=?", (r["id"],))
    now.update(id=r["id"], part=0.0, resting=False)
    until, new = int(time.time()) + settings.get("pack")["keep"] * 86400, None
    try:
        size, dur = make(dict(r), stop)
        new = ("ready", "", size, dur)
    except InterruptedError:
        pass                            # taken off the list, or the server is stopping: tidy() puts it back
    except media.CantPlay as e:
        new = ("failed", str(e), 0, 0)
    except Exception:
        log.exception("packing for a trip")
        new = ("failed", "Something went wrong. Try it again.", 0, 0)
    finally:
        now["id"] = None
        _halt.discard(r["id"])
    if new:
        with db.conn() as c:
            left = c.execute("UPDATE packed SET state=?, note=?, size=?, dur=?, until=? WHERE id=?", (*new, until, r["id"])).rowcount
        if not left:
            _unlink(file(r["id"]))      # taken off in the last moment
    return True


def run_forever(stop):
    tidy(True)
    last = 0
    while not stop.is_set():
        try:
            if time.time() - last > 60:
                last = time.time()
                tidy()
            if not busy() and once(stop):
                continue
        except Exception:
            log.exception("packing for a trip")
        _wake.wait(5)
        _wake.clear()


def listing(c, user):
    out = []
    for r in c.execute("SELECT * FROM packed WHERE username=? ORDER BY state='ready' DESC, id", (user,)):
        out.append({k: r[k] for k in ("id", "title", "season", "ep", "ep_end", "quality", "state", "note", "dur")} | {"size": r["size"] or r["est"], "until": r["until"], "key": r["key"],
                   "part": round(now["part"], 3) if r["id"] == now["id"] else 0, "resting": r["state"] == "working" and now["resting"]})
    return out


def wake():
    _wake.set()
