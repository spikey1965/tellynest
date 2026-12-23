"""The Transcoding page (0.62): what's being converted now, a test of the graphics card, and sample pictures of the HDR looks.
The samples come from a film in this library and stay in /config/looks. Nothing here changes a file."""
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import time

from . import db, media, settings

LOOKS = os.path.join(db.DATA, "looks")
WIDE = 640
_test, _look = threading.Lock(), threading.Lock()


def rows():
    """Everything playing, and how the converted ones are doing. ahead is seconds ready before the viewer needs them."""
    out = []
    for s in list(media.sessions.values()):
        r = {"sid": s.id, "user": s.user, "what": s.label, "live": s.live, "copy": s.mode == "copy", "engine": s.engine, "height": s.height, "kbps": s.kbps, "why": s.why, "resting": s.paused, "ahead": None}
        if not s.live:
            r["ahead"] = sum(n > s.want for n in s.segments()) * 4
        out.append(r)
    return out


def space():
    """Where the unfinished video goes: (its folder, what it holds now, what's free)"""
    used = 0
    os.makedirs(media.WORK, exist_ok=True)
    for d, _, names in os.walk(media.WORK):
        for n in names:
            try:
                used += os.path.getsize(os.path.join(d, n))
            except OSError:
                pass
    return {"folder": media.WORK, "used": used, "free": shutil.disk_usage(media.WORK).free}


def _speed(engine, clip, p, folder):
    """How many times faster than watching: 0 when it doesn't work"""
    out = os.path.join(folder, engine)
    os.makedirs(out)
    began = time.time()
    try:
        r = subprocess.run(media.ffmpeg_args(clip, p, "convert", 720, 4000, None, 0, engine, out), capture_output=True, text=True, timeout=60)
    except subprocess.TimeoutExpired:
        return 0
    if r.returncode:
        media.log.warning("conversion test, %s: %s", engine, r.stderr.strip()[-300:])
        return 0
    return round(p["duration"] / max(time.time() - began, 0.01), 1)


def test():
    """Make a short video, then convert it the way a film is: once by the card (reading, resizing and writing it), once by the processor"""
    os.makedirs(media.WORK, exist_ok=True)
    if not _test.acquire(blocking=False):
        raise ValueError("A test is already running.")
    folder = tempfile.mkdtemp(prefix="test-", dir=media.WORK)
    try:
        clip, secs = os.path.join(folder, "clip.mkv"), 20
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc2=s=1920x1080:r=25:d={secs}", "-c:v", "libx264", "-preset", "ultrafast", "-threads", "4",
                            "-pix_fmt", "yuv420p", clip], capture_output=True, text=True, timeout=90)
        if r.returncode:
            media.log.warning("conversion test: %s", r.stderr.strip()[-300:])
            raise ValueError("The test video couldn't be made. Check that there's free space in the temporary folder.")
        p = {"duration": secs, "video": {"index": 0, "codec": "h264", "pix": "yuv420p", "w": 1920, "h": 1080, "hdr": False, "interlaced": False, "dv": None}}
        card = media.card()
        return {"card": card, "gpu": _speed("gpu", clip, p, folder) if card else None, "cpu": _speed("cpu", clip, p, folder)}
    except subprocess.TimeoutExpired:
        raise ValueError("The test took too long. The server is very busy.")
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        _test.release()


def _facts():
    try:
        with open(os.path.join(LOOKS, "about.json"), encoding="utf-8") as f:
            a = json.load(f)
        return a if all(os.path.exists(os.path.join(LOOKS, f"{a['id']}-{k}.jpg")) for k in media.LOOKS) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def looks(another=False):
    """Sample pictures of an HDR film in each look: {id, film}, or None without an HDR film. Made once; another makes new ones."""
    have = _facts()
    if have and not another:
        return have
    if not _look.acquire(blocking=False):
        raise ValueError("The sample pictures are already being made.")
    try:
        with db.conn() as c:
            films = [dict(r) for r in c.execute("SELECT f.id, f.path, f.probe, t.title FROM files f JOIN titles t ON t.id=f.title_id WHERE t.kind='film' AND f.probe LIKE '%\"hdr\": true%' "
                                                "AND f.root IN (SELECT value FROM json_each(?)) ORDER BY RANDOM() LIMIT 12", (json.dumps(settings.libs_on(c)),))]
        tried = 0
        for f in films:
            p = json.loads(f["probe"])
            if p["video"].get("dv") == 5 or not os.path.exists(f["path"]) or have and have["film"] == f["title"]:
                continue
            tried += 1
            if tried > 3:
                break
            if got := _make(f, p):
                return got
        return have
    finally:
        _look.release()


def _make(f, p):
    """Three moments of the film; the one with the most to see is kept"""
    os.makedirs(LOOKS, exist_ok=True)
    folder, names = tempfile.mkdtemp(dir=LOOKS), list(media.LOOKS)
    try:
        jobs = []
        for i, part in enumerate((0.25, 0.45, 0.6)):
            split = f"[0:{p['video']['index']}]scale={WIDE}:-2,split={len(names)}" + "".join(f"[i{n}]" for n in names) + ";" + ";".join(f"[i{n}]{media.tonemap(n)}[o{n}]" for n in names)
            a = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-threads", "2", "-ss", f"{p['duration'] * part:.0f}", "-i", f["path"], "-filter_complex", split]
            for n in names:
                a += ["-map", f"[o{n}]", "-frames:v", "1", "-q:v", "3", "-f", "image2", "-update", "1", os.path.join(folder, f"{i}-{n}.jpg")]
            jobs.append(subprocess.Popen(a, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        end = time.time() + 45
        for j in jobs:
            try:
                j.wait(max(1, end - time.time()))
            except subprocess.TimeoutExpired:
                j.kill()
                j.wait()
        size = lambda i: min((os.path.getsize(x) if os.path.exists(x := os.path.join(folder, f"{i}-{n}.jpg")) else 0) for n in names)
        best = max(range(3), key=size)
        if not size(best):
            return None
        old, a = _facts(), {"id": secrets.token_hex(6), "film": f["title"]}
        for n in names:
            os.replace(os.path.join(folder, f"{best}-{n}.jpg"), os.path.join(LOOKS, f"{a['id']}-{n}.jpg"))
        with open(os.path.join(LOOKS, "about.part"), "w", encoding="utf-8") as out:
            json.dump(a, out)
        os.replace(os.path.join(LOOKS, "about.part"), os.path.join(LOOKS, "about.json"))
        for n in names if old else []:
            try:
                os.unlink(os.path.join(LOOKS, f"{old['id']}-{n}.jpg"))
            except OSError:
                pass
        return a
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def picture(sample, look):
    """The file of one sample picture, or None"""
    a = _facts()
    return os.path.join(LOOKS, f"{a['id']}-{look}.jpg") if a and a["id"] == sample and look in media.LOOKS else None
