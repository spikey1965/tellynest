"""Small pictures for skipping through a film, and where a show's opening music is. Made at night, when nobody is watching.

One file at a time, at low priority. It stops as soon as somebody starts watching, and carries on later.
Pictures go in <data>/posters/previews: the NAS backup leaves out folders called posters, and these can be made again."""
import hashlib
import json
import logging
import os
import re
import shutil
import statistics
import struct
import subprocess
import threading
import time
from collections import Counter

from . import db, media, settings

log = logging.getLogger("tellynest.previews")
EVERY, SIDE, WIDE = 10, 10, 320                 # a picture every 10 s, 10 x 10 to a sheet
NIGHT = range(0, 6)                             # hours
TRIES = 3
ITEM = 4096 / 3 / 11025                         # seconds each number in a sound print stands for
SHORT, LONG = 15, 120                           # seconds an opening can last
TAIL, CREDITS = 360, 330                        # the end of an episode, and how long its credits can last
state = {"doing": None}


def name(f):
    """The same file keeps its pictures; a replaced one gets new ones."""
    return hashlib.sha1(f"{f['path']}|{f['size']}|{f['mtime']}".encode(), usedforsecurity=False).hexdigest()[:24]


def folder(n=""):
    return os.path.join(db.DATA, "posters", "previews", n)


def known(f):
    """What the player needs: the sheets, and [start, stop] of the opening and of the credits. Any can be None."""
    if f.get("id", 0) < 0 or not f.get("mtime"):
        return None, None, None                       # a recording
    with db.conn() as c:
        r = c.execute("SELECT * FROM made WHERE name=?", (name(f),)).fetchone()
    return (json.loads(r["sheets"]) if r and r["sheets"] else None), (json.loads(r["intro"]) if r and r["intro"] else None), (json.loads(r["credits"]) if r and r["credits"] else None)


CLOSING = re.compile(r"(?i)\b(end(ing)?|closing)?[ -]*credits?\b|\boutro\b|\bend titles?\b|^ending$")
MAYBE = 30                                      # seconds before the end, when there's nothing to go by


def guess(f, length, chapters=()):
    """[start, stop] of an episode's credits when they couldn't be heard: from the file's own chapters, else as long as in
    the same season, else as in the rest of the show, else the last half minute. None for anything that isn't an episode."""
    if f.get("id", 0) < 0 or f.get("kind") != "show" or f.get("root") not in ("tv", "tv4k") or not length or length <= 180:
        return None
    fits = lambda left: 10 <= left <= min(CREDITS, length * .35)
    for ch in reversed(chapters or ()):
        if CLOSING.search(ch["title"]) and "open" not in ch["title"].lower() and fits(length - ch["t"]):
            return [round(ch["t"], 1), round(length, 1)]
    with db.conn() as c:
        rows = {name(r): r for r in c.execute("SELECT path, size, mtime, season, json_extract(probe, '$.duration') d FROM files WHERE title_id=? AND id<>? AND root IN ('tv', 'tv4k')", (f["title_id"], f["id"]))}
        found = c.execute("SELECT name, credits FROM made WHERE credits<>'' AND name IN (SELECT value FROM json_each(?))", (json.dumps(list(rows)),)).fetchall()
    same, show = [], []
    for r in found:
        e = rows[r["name"]]
        left = (e["d"] or 0) - json.loads(r["credits"])[0]
        if fits(left):
            show.append(left)
            if e["season"] == f["season"]:
                same.append(left)
    left = statistics.median(same) if len(same) > 1 else statistics.median(show) if len(show) > 2 else MAYBE
    return [round(length - left, 1), round(length, 1)]


def film_parts(f, length, chapters=()):
    """[[start, stop], ...] of a film's credits, first to last: from Plex when it knows them, else the film's own chapter. Between two there's a scene."""
    if f.get("id", 0) < 0 or f.get("kind") != "film" or ":" in (f.get("root") or ":") or not length or length < 1200:
        return []
    named = [ch["t"] for ch in chapters or () if CLOSING.search(ch["title"]) and "open" not in ch["title"].lower() and ch["t"] > length * .7]
    with db.conn() as c:
        r = c.execute("SELECT parts FROM film_credits WHERE name=?", (name(f),)).fetchone()
    parts = []
    for start, stop in json.loads(r["parts"]) if r else ():
        stop = min(stop, length)
        # a credits chapter a little later is the safer of the two: nothing of the film is lost
        start = min((t for t in named if start < t < min(stop - 20, start + 150)), default=start)
        if start > length * .7 and stop - start >= 8:
            parts.append([round(start, 1), round(stop, 1)])
    if not parts and named and length - named[-1] >= 20:
        parts = [[round(named[-1], 1), round(length, 1)]]
    return parts


def last_part(parts, length):
    """The credits nothing comes after, for a player that only knows how to skip to the end; or None"""
    return parts[-1] if parts and length - parts[-1][1] <= 8 and length - parts[-1][0] >= 20 else None


def keep(n, **kv):
    with db.conn() as c:
        c.execute("INSERT OR IGNORE INTO made(name) VALUES(?)", (n,))
        c.execute(f"UPDATE made SET {', '.join(k + '=?' for k in kv)} WHERE name=?", (*kv.values(), n))


class Stopped(Exception):
    pass


def run(args, go_on):
    """Run ffmpeg gently, and stop it when somebody wants to watch."""
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, preexec_fn=lambda: os.nice(19))
    out, end = [], time.time() + 1800
    reader = threading.Thread(target=lambda: out.append(p.stdout.read()), daemon=True)
    reader.start()
    try:
        while True:
            try:
                p.wait(0.5)
                break
            except subprocess.TimeoutExpired:
                if not go_on():
                    raise Stopped
                if time.time() > end:
                    return None
        reader.join(10)
        return out[0] if p.returncode == 0 and out else None
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


def sheet_args(path, p, out, card):
    v = p["video"]
    vf = [f"fps=1/{EVERY}:start_time=0", f"scale=w={WIDE}:h='trunc({WIDE}/dar/2)*2'", "setsar=1", media.TONEMAP if v["hdr"] else "format=yuv420p", f"tile={SIDE}x{SIDE}"]
    return ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", "-threads", "2", *(["-hwaccel", "cuda"] if card else []), "-skip_frame", "nokey", "-i", path,
            "-map", f"0:{v['index']}", "-an", "-sn", "-dn", "-vf", ",".join(vf), "-fps_mode", "passthrough", "-c:v", "mjpeg", "-pix_fmt", "yuvj420p", "-q:v", "6", "-start_number", "0", os.path.join(out, "%d.jpg")]


def pictures(f, p, go_on):
    """The sheets' facts, "" when this file can't have any, None when it went wrong"""
    if p["video"]["dv"] == 5 or p["duration"] < 60:
        return ""                                # Dolby Vision only: the colours would be wrong
    n = name(f)
    tmp = folder(n + ".tmp")
    card = settings.get("convert")["engine"] != "cpu" and p["video"]["codec"] in media.CUDA
    try:
        for way in ([True, False] if card else [False]):
            shutil.rmtree(tmp, ignore_errors=True)
            os.makedirs(tmp)
            if run(sheet_args(f["path"], p, tmp, way), go_on) is not None and os.path.exists(os.path.join(tmp, "0.jpg")):
                break
        else:
            return None
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", os.path.join(tmp, "0.jpg")], capture_output=True, text=True, timeout=30)
        w, h = (int(x) // SIDE for x in r.stdout.strip().split(",")[:2])
        shutil.rmtree(folder(n), ignore_errors=True)
        os.replace(tmp, folder(n))
        return {"every": EVERY, "side": SIDE, "w": w, "h": h, "sheets": len(os.listdir(folder(n))), "v": n[:8]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def sound_print(f, p, go_on, tail=False):
    """Numbers that describe how the first ten minutes sound, or the last six; b"" when there's nothing to go on"""
    a = media.pick_audio(p["audio"])
    if not a or p["duration"] < 300:
        return b""
    return run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-threads", "2", *(["-ss", str(tail_start(p))] if tail else ["-t", str(int(min(600, p["duration"] * .35)))]), "-i", f["path"], "-map", f"0:{a['index']}", "-vn", "-sn", "-dn",
                "-ac", "1", "-ar", "11025", "-f", "chromaprint", "-fp_format", "raw", "pipe:1"], go_on)


def tail_start(p):
    return round(max(p["duration"] - TAIL, p["duration"] * .65), 1)


def numbers(blob):
    return struct.unpack(f"<{len(blob) // 4}I", blob[:len(blob) // 4 * 4])


def same_part(a, b):
    """(start, stop) in seconds within a of the longest stretch that b has too, or None"""
    where, votes = {}, Counter()
    for n, x in enumerate(b):
        where.setdefault(x, []).append(n)
    for n, x in enumerate(a):
        spots = where.get(x, ())
        if len(spots) < 20:                      # silence is everywhere
            for m in spots:
                votes[m - n] += 1
    quiet_ = {x for x, spots in where.items() if len(spots) >= 20}
    best, gap = None, int(2 / ITEM)
    for shift, _ in votes.most_common(6):
        first = last = None
        hits = 0
        for n in range(max(0, -shift), min(len(a), len(b) - shift) + gap + 2):
            if n < len(a) and 0 <= n + shift < len(b) and b[n + shift] not in quiet_ and (a[n] ^ b[n + shift]).bit_count() <= 6:
                first, last, hits = n if first is None else first, n, hits + 1
            elif first is not None and n - last > gap:
                size = last - first + 1
                if hits > size * .6 and len(set(a[first:last + 1])) > size * .3 and (not best or size > best[1] - best[0]):
                    best = (first, last + 1)
                first, hits = None, 0
    return (best[0] * ITEM, best[1] * ITEM) if best and (best[1] - best[0]) * ITEM >= SHORT else None


def opening(mine, others, longest=LONG):
    """[start, stop] when enough other episodes share the same stretch. One repeated scene isn't an opening."""
    found = [s for s in (same_part(mine, o) for o in others) if s and s[1] - s[0] <= longest]
    need = 2 if len(others) > 1 else 1
    best = []
    for s in found:
        near = [x for x in found if abs(x[0] - s[0]) < 8 and abs(x[1] - s[1]) < 8]
        best = max(best, near, key=len)
    if len(best) < need:
        return None
    mid = len(best) // 2
    return [round(sorted(x[0] for x in best)[mid], 1), round(sorted(x[1] for x in best)[mid], 1)]


def find_openings(season, go_on):
    """season: its files, in order. Looks at the ones not looked at yet."""
    _find(season, go_on, "print", "intro", "seen", LONG)
    _find(season, go_on, "tail", "credits", "tail_seen", CREDITS)


def _find(season, go_on, blob, what, seen, longest):
    with db.conn() as c:
        rows = {f["id"]: c.execute("SELECT * FROM made WHERE name=?", (name(f),)).fetchone() for f in season}
    have = [(f, rows[f["id"]], numbers(rows[f["id"]][blob])) for f in season if rows[f["id"]] and rows[f["id"]][blob]]
    for f, r, mine in have:
        others = sorted((x for x in have if x[0]["ep"] != f["ep"]), key=lambda x: abs(x[0]["ep"] - f["ep"]))[:8]
        # with few episodes to go by, look again when there are more
        if r[what] is not None and r[seen] >= len(others) or not others:
            continue
        if not go_on():
            raise Stopped
        s = opening(mine, [o for _, _, o in others], longest)
        if s and blob == "tail":
            # credits run to the end, give or take a logo. Anything else the ends share is left alone.
            s = [round(x + r["tail_at"], 1) for x in s] if len(mine) * ITEM - s[1] < 45 else None
        keep(name(f), **{what: json.dumps(s) if s else "", seen: len(others)})


def work():
    """Groups of files still to do: (urgent, files). A season goes together. What people are in the middle of comes first, then the newest."""
    with db.conn() as c:
        rows = [dict(r) for r in c.execute("""SELECT f.*, t.key, t.kind, t.title FROM files f JOIN titles t ON t.id=f.title_id
                                              WHERE f.root IN (SELECT value FROM json_each(?)) ORDER BY f.season, f.ep, f.id""", (json.dumps(settings.libs_on(c)),))]
        done = {r["name"]: r for r in c.execute("SELECT name, sheets, intro, tries, print IS NOT NULL AND tail IS NOT NULL p FROM made")}
        started = {r["key"]: r["u"] for r in c.execute("SELECT key, MAX(updated) u FROM progress GROUP BY key")}
        on = {(r["key"], r["season"]) for r in c.execute("SELECT key, season FROM progress WHERE updated > ?", (time.time() - 30 * 86400,))}
    groups = {}
    for f in rows:
        groups.setdefault((f["key"], f["season"] or 0), []).append(f)
    order = sorted(groups, key=lambda g: (g in on, started.get(g[0], 0) if g in on else max(f["mtime"] for f in groups[g])), reverse=True)

    def todo(f):
        r = done.get(name(f))
        return not r or r["tries"] < TRIES and (r["sheets"] is None or f["kind"] == "show" and not r["p"])
    return [(g in on or n < 20, groups[g]) for n, g in enumerate(order) if any(todo(f) for f in groups[g])], sum(not todo(f) for f in rows), len(rows)


def do(f, go_on):
    n = name(f)
    with db.conn() as c:
        r = c.execute("SELECT * FROM made WHERE name=?", (n,)).fetchone()
    tries = r["tries"] if r else 0
    if tries >= TRIES:
        return
    try:
        p = media.probe(f)
        got = {}
        if f["kind"] == "show" and (not r or r["print"] is None):
            got["print"] = sound_print(f, p, go_on)
        if f["kind"] == "show" and (not r or r["tail"] is None):
            got["tail"], got["tail_at"] = sound_print(f, p, go_on, True), tail_start(p)
        if not r or r["sheets"] is None:
            s = pictures(f, p, go_on)
            got["sheets"] = s and json.dumps(s)
        bad = any(x is None for x in got.values())
    except Stopped:
        raise
    except Exception as e:
        log.info("%s: %s", f["title"], type(e).__name__)
        got, bad = {}, True
    keep(n, **{k: v for k, v in got.items() if v is not None}, tries=tries + bad)


def tidy():
    """Forget files that have gone or been replaced."""
    with db.conn() as c:
        now = {name(r) for r in c.execute("SELECT path, size, mtime FROM files WHERE root NOT LIKE '%:%'")}
        if not now:
            return
        c.executemany("DELETE FROM made WHERE name=?", [(r["name"],) for r in c.execute("SELECT name FROM made").fetchall() if r["name"] not in now])
    for n in os.listdir(folder()) if os.path.isdir(folder()) else ():
        if n not in now:
            shutil.rmtree(folder(n), ignore_errors=True)


def quiet():
    """Nobody is watching or recording."""
    if media.sessions:
        return False
    with db.conn() as c:
        return not c.execute("SELECT 1 FROM recordings WHERE status='recording'").fetchone()


def round_(stopped):
    """Do what can be done now. Returns when there's nothing left for this time of day."""
    last = [0, True]

    def allowed(urgent):
        def go_on():
            if stopped.is_set() or media.sessions:
                return False
            if time.time() - last[0] > 5:
                last[:] = time.time(), settings.get("previews") and quiet()
            return last[1] and (urgent or time.localtime().tm_hour in NIGHT)
        return go_on
    tidy()
    for urgent, files in work()[0]:
        go_on = allowed(urgent)
        for f in files:
            if not go_on():
                return
            state["doing"] = f["title"]
            do(f, go_on)
        if files[0]["kind"] == "show":
            find_openings(files, go_on)


def run_forever(stopped):
    while not stopped.wait(120):
        try:
            if settings.get("previews") and quiet():
                round_(stopped)
        except Stopped:
            pass
        except Exception:
            log.exception("preview pictures")
        finally:
            state["doing"] = None
