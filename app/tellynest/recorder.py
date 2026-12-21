"""Records Live TV. The stream is saved exactly as Tunerkit sends it, in parts if it drops out, then joined into one .mkv.

Recording continues after a restart of the player. Rows that were cancelled or deleted stay (hidden), so a series
doesn't book the same episode again."""
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

from . import db, live, media, settings

log = logging.getLogger("tellynest.recorder")
DIR = os.environ.get("TELLYNEST_RECORDINGS", "/recordings")
MIN_FREE = 20_000_000_000
RETRY = 5
active, halt = {}, set()
_stopping = threading.Event()
_lock = threading.Lock()


def enabled():
    return os.path.isdir(DIR) and os.access(DIR, os.W_OK) and bool(live.playlist_url())


def pad():
    """Seconds to start early and stop late"""
    s = settings.get("dvr")
    return s["early"] * 60, s["late"] * 60


def _parts(rid):
    d = os.path.join(DIR, ".parts")
    return sorted(os.path.join(d, n) for n in os.listdir(d) if n.startswith(f"{rid}-") and n.endswith(".ts")) if os.path.isdir(d) else []


def _set(rid, **kv):
    with db.conn() as c:
        c.execute(f"UPDATE recordings SET {', '.join(k + '=?' for k in kv)} WHERE id=?", (*kv.values(), rid))


def _clash(c, channel, start, stop):
    """True when other channels already being recorded at that time use every IPTV stream."""
    rows = c.execute("SELECT DISTINCT channel FROM recordings WHERE status IN ('scheduled','recording') AND channel<>? AND start<? AND stop>?",
                     (channel, stop, start)).fetchall()
    return len(rows) >= settings.get("streams", c)


def _add(c, user, p, note=""):
    c.execute("""INSERT INTO recordings(username, channel, chname, title, sub, descr, start, stop, status, error) VALUES(?,?,?,?,?,?,?,?,'scheduled',?)
                 ON CONFLICT(channel, start) DO UPDATE SET username=excluded.username, stop=excluded.stop, status='scheduled', error=excluded.error,
                 path='', size=0, dur=0, began=0 WHERE status IN ('cancelled','deleted','failed')""",
              (user, p["channel"], p["name"], p["title"], p["sub"], p["descr"], p["start"], p["stop"], note))


PROG = "SELECT p.*, ch.name FROM live_prog p JOIN live_channels ch ON ch.id=p.channel WHERE "


def book(user, channel, start, series):
    with _lock, db.conn() as c:
        p = c.execute(PROG + "p.channel=? AND p.start=?", (channel, start)).fetchone()
        if not p or channel in settings.get("hidden", c):
            raise ValueError("That programme is no longer in the guide. Refresh the page.")
        if p["stop"] <= time.time():
            raise ValueError("That programme has finished.")
        have = c.execute("SELECT status FROM recordings WHERE channel=? AND start=? AND status IN ('scheduled','recording','done')", (channel, start)).fetchone()
        if have and not series:
            raise ValueError("There's already a recording of that programme. Delete it first to record it again." if have["status"] == "done"
                             else "That programme is already being recorded.")
        if not have:
            if _clash(c, channel, p["start"], p["stop"]):
                raise ValueError("Other channels are already being recorded at that time, and that uses all your IPTV streams.")
            _add(c, user, p)
        if series:
            c.execute("INSERT OR IGNORE INTO rec_rules(username, channel, chname, title) VALUES(?,?,?,?)", (user, channel, p["name"], p["title"]))
    if series:
        match_rules()


def match_rules():
    """Book every coming episode of the series people asked for, leaving out repeats they already have."""
    now = int(time.time())
    with _lock, db.conn() as c:
        for r in c.execute("SELECT * FROM rec_rules").fetchall():
            same = lambda x: (x["sub"], x["descr"]) if x["sub"] or x["descr"] else x["start"]
            rows = c.execute("SELECT * FROM recordings WHERE channel=? AND title=?", (r["channel"], r["title"])).fetchall()
            had = {same(x) for x in rows if x["status"] in ("scheduled", "recording", "done", "deleted")}
            known = {x["start"] for x in rows}
            for p in c.execute(PROG + "p.channel=? AND p.title=? AND p.start>? ORDER BY p.start", (r["channel"], r["title"], now)).fetchall():
                if p["start"] in known or same(p) in had:
                    continue
                _add(c, r["username"], p, "Clashes with other recordings, so it may not work." if _clash(c, p["channel"], p["start"], p["stop"]) else "")
                had.add(same(p))


def remove(rid):
    """Cancel a booking, stop a recording (and keep what there is), or delete a finished one."""
    with _lock:
        with db.conn() as c:
            r = c.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
        if not r:
            return
        if r["status"] == "recording":
            halt.add(rid)
        elif r["status"] == "scheduled":
            _set(rid, status="cancelled")
        else:
            if r["path"]:
                f = os.path.realpath(os.path.join(DIR, r["path"]))
                if f.startswith(os.path.realpath(DIR) + os.sep) and os.path.isfile(f):
                    os.unlink(f)
            for p in _parts(rid):
                os.unlink(p)
            _set(rid, status="deleted", path="")
            with db.conn() as c:
                c.execute("DELETE FROM progress WHERE key=?", (f"rec:{rid}",))


def _record(r):
    rid, end, why = r["id"], r["stop"] + pad()[1], ""
    try:
        os.makedirs(os.path.join(DIR, ".parts"), exist_ok=True)
        _set(rid, status="recording", began=r["began"] or int(time.time()), error="")
        going = lambda: time.time() < end and rid not in halt and not _stopping.is_set()
        while going():
            if shutil.disk_usage(DIR).free < MIN_FREE:
                why = "There isn't enough free disk space."
                break
            try:
                with urllib.request.urlopen(live.stream_url(r["channel"]), timeout=30) as s, \
                        open(os.path.join(DIR, ".parts", f"{rid}-{time.time_ns()}.ts"), "wb") as f:
                    full = 0
                    while going() and (b := s.read(65536)):
                        f.write(b)
                        full += len(b)
                        if full > 500_000_000:          # look at the disk now and then
                            full = 0
                            if shutil.disk_usage(DIR).free < MIN_FREE:
                                break
            except urllib.error.HTTPError as e:
                text = e.read(500).decode("utf-8", "replace")
                why = "All your IPTV streams were in use." if "connections in use" in text else "The channel wasn't broadcasting."
            except OSError as e:
                why = "The stream dropped out."
                log.warning("recording %s: %s", rid, live.clean(e))
            if going():
                _stopping.wait(RETRY)
        if not _stopping.is_set():
            _finish(rid, why)
    except Exception as e:
        log.exception("recording %s", rid)
        _set(rid, status="failed", error=f"Something went wrong ({type(e).__name__}).")
    finally:
        halt.discard(rid)
        with _lock:
            active.pop(rid, None)


def _finish(rid, why=""):
    with db.conn() as c:
        r = dict(c.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone())
    parts = [p for p in _parts(rid) if os.path.getsize(p) > 100_000]
    if not parts:
        for p in _parts(rid):
            os.unlink(p)
        log.warning("recording of %s on %s failed: %s", r.get("title") or "a programme", r.get("chname") or "a channel", why or "No picture came from the channel.")
        return _set(rid, status="failed", error=why or "No picture came from the channel.")
    tidy = lambda s, n: re.sub(r"\s+", " ", re.sub(r"[^\w \-.,&()!']", "", s)).strip(" .")[:n]
    name = " - ".join(filter(None, [tidy(r["title"], 80) or "Recording", tidy(r["sub"], 60)])) + time.strftime(f" (%Y-%m-%d %H%M) [{rid}].mkv", time.localtime(r["start"]))
    tmp = os.path.join(DIR, ".parts", f"{rid}.mkv")
    x = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-fflags", "+genpts+discardcorrupt", "-i", "concat:" + "|".join(parts),
                        "-map", "0:v:0", "-map", "0:a?", "-c", "copy", "-metadata", f"title={r['title']}", tmp], capture_output=True, text=True)
    d = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", tmp], capture_output=True, text=True).stdout.strip()
    if x.returncode or not re.fullmatch(r"[\d.]+", d):
        log.warning("joining recording %s: %s", rid, x.stderr[-300:])
        return _set(rid, status="failed", error="The recording couldn't be put together. The raw parts are still in the .parts folder.")
    os.replace(tmp, os.path.join(DIR, name))
    for p in _parts(rid):
        os.unlink(p)
    got, want = float(d), min(r["stop"], int(time.time())) - max(r["start"], r["began"])
    note = f"Only {round(got / 60)} of {round(want / 60)} minutes were recorded. {why}".strip() if want > 120 and got < want * 0.9 else ""
    _set(rid, status="done", path=name, size=os.path.getsize(os.path.join(DIR, name)), dur=got, error=note)
    log.info("recording %s finished: %.0f min, %d part(s)", rid, got / 60, len(parts))


def tick():
    now, (early, after) = time.time(), pad()
    with db.conn() as c:
        due = [dict(r) for r in c.execute("SELECT * FROM recordings WHERE status IN ('scheduled','recording') AND start<=?", (now + early,))]
        c.execute("DELETE FROM recordings WHERE status='cancelled' AND stop<?", (now - 86400,))
    for r in due:
        with _lock:
            if r["id"] in active:
                continue
            with db.conn() as c:        # it may have finished or been cancelled since the list was read
                r = c.execute("SELECT * FROM recordings WHERE id=? AND status IN ('scheduled','recording')", (r["id"],)).fetchone()
            if not r:
                continue
            r = dict(r)
            late = now >= r["stop"] + after           # the player was off when it ended
            t = threading.Thread(target=_late if late else _record, args=(r,), daemon=True)
            active[r["id"]] = t
        t.start()


def _late(r):
    try:
        _finish(r["id"], "The player was switched off at the time.")
    except Exception:
        log.exception("late recording")
        _set(r["id"], status="failed", error="Something went wrong.")
    finally:
        with _lock:
            active.pop(r["id"], None)


def tidy():
    """Delete finished recordings older than the admin wants to keep. Only ones made here, and never one that's playing."""
    keep = settings.get("dvr")["keep"]
    if not keep:
        return
    with db.conn() as c:
        old = [r["id"] for r in c.execute("SELECT id FROM recordings WHERE status='done' AND stop<?", (time.time() - keep * 86400,))]
    playing = {-s.file["id"] for s in list(media.sessions.values()) if type(s.file["id"]) is int and s.file["id"] < 0}
    for rid in old:
        if rid not in playing:
            try:
                remove(rid)
                log.info("recording %s deleted: older than %s days", rid, keep)
            except OSError as e:
                log.warning("recording %s couldn't be deleted: %s", rid, type(e).__name__)


def run_forever(stopped):
    seen, tidied = None, 0
    while not stopped.wait(3):
        try:
            if not enabled():
                continue
            if live.state["last"] != seen:           # a fresh guide
                seen = live.state["last"]
                match_rules()
            tick()
            if time.time() - tidied > 3600:
                tidied = time.time()
                tidy()
        except Exception:
            log.exception("recorder")


def shutdown():
    _stopping.set()


def listing(user, admin):
    with db.conn() as c:
        mine = "" if admin else " AND username=:u"
        rows = [dict(r) for r in c.execute(f"SELECT * FROM recordings WHERE status NOT IN ('cancelled','deleted'){mine} ORDER BY start", {"u": user})]
        rules = [dict(r) for r in c.execute(f"SELECT * FROM rec_rules WHERE 1{mine} ORDER BY title", {"u": user})]
        pos = {r["key"]: r for r in c.execute("SELECT * FROM progress WHERE username=? AND key LIKE 'rec:%'", (user,))}
    for r in rows:
        p = pos.get(f"rec:{r['id']}")
        r["pos"], r["seen"] = (p["pos"], bool(p["done"])) if p else (0, False)
        r.pop("path")
    return {"items": rows, "rules": rules, "free": shutil.disk_usage(DIR).free if enabled() else 0}


def schedule(channel):
    now = int(time.time())
    with db.conn() as c:
        ch = c.execute("SELECT id, num, name, logo FROM live_channels WHERE id=?", (channel,)).fetchone()
        if not ch or channel in settings.get("hidden", c):
            return None
        booked = {r["start"] for r in c.execute("SELECT start FROM recordings WHERE channel=? AND status IN ('scheduled','recording')", (channel,))}
        progs = [{k: r[k] for k in ("start", "stop", "title", "sub", "descr")} | {"rec": r["start"] in booked}
                 for r in c.execute("SELECT * FROM live_prog WHERE channel=? AND stop>? ORDER BY start", (channel, now))]
    return {"channel": dict(ch), "programmes": progs}


def as_file(c, rid, user, admin):
    """A finished recording in the shape the player uses for library files. Its id is negative, so the two never mix."""
    r = c.execute("SELECT * FROM recordings WHERE id=? AND status='done'", (rid,)).fetchone()
    if not r or not (admin or r["username"].lower() == user.lower()):
        return None
    path = os.path.join(DIR, r["path"])
    return {"id": -rid, "path": path, "size": r["size"], "mtime": r["start"], "probe": None, "season": None, "ep": None, "ep_end": None,
            "key": f"rec:{rid}", "title": r["title"], "kind": "recording"}
