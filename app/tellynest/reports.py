"""0.50: "Something's wrong". Anyone can report a file; the admin sees them in Settings > Reports and can check the file,
have Radarr/Sonarr find a new copy, search again, or dismiss it with a reply. The person who reported it hears back in the bell.

The fixing itself is done by tools/fixes.py on the NAS (it holds the Radarr/Sonarr keys, the player never does):
it asks `python3 -m tellynest.reports pending` for jobs and answers with `... done`."""
import json
import logging
import queue
import subprocess
import threading
import time

from . import alerts, db

log = logging.getLogger(__name__)

REASONS = {"noplay": "Won't play", "language": "Wrong language", "sync": "Sound out of sync", "picture": "Bad picture",
           "wrong": "Wrong film or episode", "subs": "Subtitles wrong or missing", "other": "Something else"}
ARR = {"movies": "Radarr", "movie4k": "Radarr 4K", "tv": "Sonarr", "tv4k": "Sonarr 4K"}      # only these can be fixed by Radarr/Sonarr
ACTIVE = ("open", "fixing")
KEEP = 90 * 86400
STALE_JOB = 15 * 60


def name_of(title, season, ep):
    return f"{title} S{season} E{ep}" if season is not None and ep is not None else title


def _notice(c, username, key, text):
    t = c.execute("SELECT id FROM titles WHERE key=?", (key,)).fetchone()
    c.execute("INSERT INTO notices(username, key, title_id, text, at, seen) VALUES(?,?,?,?,?,0)",
              (username, key, t["id"] if t else None, text, int(time.time())))


def make(c, username, who, f, reason, note):
    """f: a library file row (with key, title). Returns (report id, first report for this file?)"""
    note = " ".join((note or "").split())[:300]
    if reason not in REASONS:
        raise ValueError("Pick what's wrong.")
    if reason == "other" and not note:
        raise ValueError("Say what's wrong in a few words.")
    now = int(time.time())
    title = name_of(f["title"], f["season"], f["ep"])
    mine = c.execute("SELECT id FROM reports WHERE username=? AND path=? AND state IN ('open','fixing')", (username, f["path"])).fetchone()
    if mine:                                    # the same person again: keep one report, with what they said last
        c.execute("UPDATE reports SET reason=?, note=?, updated=? WHERE id=?", (reason, note, now, mine["id"]))
        return mine["id"], False
    others = c.execute("SELECT 1 FROM reports WHERE path=? AND state IN ('open','fixing')", (f["path"],)).fetchone()
    cur = c.execute("""INSERT INTO reports(username, who, key, title, root, path, size, season, ep, reason, note, state, created, updated)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,'open',?,?)""",
                    (username, who, f["key"], title, f["root"], f["path"], f["size"], f["season"], f["ep"], reason, note, now, now))
    return cur.lastrowid, not others


def tell_admin(title, who, reason, note):
    try:
        if alerts.saved().get("token"):
            alerts.send("Tellynest: problem reported", f"{who}: {title}. {REASONS[reason]}." + (f" \"{note}\"" if note else ""), 5)
    except Exception:
        log.warning("couldn't send the report to Gotify", exc_info=True)


def mine(c, username, key):
    return [dict(r) for r in c.execute("""SELECT id, season, ep, reason, state, reply, updated FROM reports WHERE username=? AND key=?
                                          AND (state IN ('open','fixing') OR updated>?) ORDER BY updated DESC""",
                                       (username, key, int(time.time()) - 7 * 86400))]


def _facts(probe):
    """'HEVC 1080p · English EAC3 2.0 · 2 subtitle tracks · 43 min' from what the scan already knows"""
    try:
        p = json.loads(probe or "")
    except ValueError:
        return ""
    v, out = p.get("video") or {}, []
    if v:
        out.append(f"{(v.get('codec') or '?').upper()} {v.get('h') or '?'}p" + (" HDR" if v.get("hdr") else "") + (" Dolby Vision" if v.get("dv") else ""))
    a = p.get("audio") or []
    if a:
        out.append(", ".join(f"{x.get('lang') or '?'} {(x.get('codec') or '?').upper()} {x.get('ch') or '?'}ch" for x in a[:3]) + (f" +{len(a) - 3}" if len(a) > 3 else ""))
    s = p.get("subs") or []
    out.append(f"{len(s)} subtitle track{'s' if len(s) != 1 else ''}")
    if p.get("duration"):
        out.append(f"{round(p['duration'] / 60)} min")
    return " · ".join(out)


def listing(c):
    """Settings > Reports: one card per file still being dealt with, then the last ones finished"""
    groups = {}
    for r in c.execute("SELECT * FROM reports WHERE state IN ('open','fixing') ORDER BY created"):
        g = groups.setdefault(r["path"], {"path": r["path"], "key": r["key"], "title": r["title"], "root": r["root"], "size": r["size"],
                                          "state": "open", "check": None, "job": "", "can_fix": r["root"] in ARR, "fixer": ARR.get(r["root"], ""), "people": []})
        g["people"].append({"id": r["id"], "who": r["who"] or r["username"], "reason": REASONS.get(r["reason"], r["reason"]), "note": r["note"], "at": r["created"]})
        if r["state"] == "fixing":
            g["state"] = "fixing"
        if r["checked"]:
            g["check"] = json.loads(r["checked"])
        g["job"] = r["job"] or g["job"]
        g["id"] = r["id"]
    for g in groups.values():
        f = c.execute("SELECT f.probe, t.id FROM files f JOIN titles t ON t.id=f.title_id WHERE f.path=?", (g["path"],)).fetchone()
        g["facts"], g["title_id"], g["here"] = (_facts(f["probe"]), f["id"], True) if f else ("", None, False)
        if not g["title_id"]:
            t = c.execute("SELECT id FROM titles WHERE key=?", (g["key"],)).fetchone()
            g["title_id"] = t["id"] if t else None
        j = c.execute("SELECT state FROM fixjobs WHERE path=? ORDER BY id DESC LIMIT 1", (g["path"],)).fetchone()
        g["sending"] = bool(j and j["state"] in ("queued", "claimed"))
    done = [dict(r) | {"reason": REASONS.get(r["reason"], r["reason"])} for r in c.execute(
        "SELECT id, who, username, title, reason, state, reply, job, updated FROM reports WHERE state IN ('fixed','dismissed') ORDER BY updated DESC LIMIT 20")]
    return {"open": list(groups.values()), "done": done}


def _group(c, rid):
    r = c.execute("SELECT * FROM reports WHERE id=?", (rid,)).fetchone()
    if not r:
        raise LookupError
    return r, c.execute("SELECT * FROM reports WHERE path=? AND state IN ('open','fixing')", (r["path"],)).fetchall()


def act(c, rid, what, reply=""):
    """what: replace (new copy) / search / dismiss. Acts for everyone who reported the same file."""
    r, rows = _group(c, rid)
    if not rows:
        raise ValueError("That report has already been dealt with.")
    now = int(time.time())
    if what == "dismiss":
        reply = " ".join((reply or "").split())[:300] or "We had a look and couldn't find a problem."
        for x in rows:
            c.execute("UPDATE reports SET state='dismissed', reply=?, updated=? WHERE id=?", (reply, now, x["id"]))
            _notice(c, x["username"], x["key"], f"About {x['title']}: {reply}")
        return
    if what not in ("replace", "search"):
        raise ValueError("That isn't something it can do.")
    if r["root"] not in ARR:
        raise ValueError("This file didn't come from Radarr or Sonarr, so they can't fix it.")
    if c.execute("SELECT 1 FROM fixjobs WHERE path=? AND state IN ('queued','claimed')", (r["path"],)).fetchone():
        raise ValueError("That's already on its way.")
    c.execute("INSERT INTO fixjobs(path, root, key, season, ep, what, state, note, at) VALUES(?,?,?,?,?,?,'queued','',?)",
              (r["path"], r["root"], r["key"], r["season"], r["ep"], what, now))
    for x in rows:
        if x["state"] != "fixing":
            _notice(c, x["username"], x["key"], f"Being fixed: {x['title']}")
        c.execute("UPDATE reports SET state='fixing', job='Sending it to ' || ?, updated=? WHERE id=?", (ARR[r["root"]], now, x["id"]))


# ---------- the NAS side asks for jobs and says how they went ----------
def pending():
    now = int(time.time())
    with db.conn() as c:
        for j in c.execute("SELECT * FROM fixjobs WHERE state='claimed' AND at<?", (now - STALE_JOB,)).fetchall():
            _finish(c, j, False, "That didn't finish. Try again.")
        rows = [dict(j) for j in c.execute("SELECT id, path, root, key, season, ep, what FROM fixjobs WHERE state='queued' ORDER BY id")]
        c.executemany("UPDATE fixjobs SET state='claimed', at=? WHERE id=?", [(now, j["id"]) for j in rows])
    return rows


def _finish(c, j, ok, note):
    now = int(time.time())
    c.execute("UPDATE fixjobs SET state=?, note=?, at=? WHERE id=?", ("done" if ok else "failed", note, now, j["id"]))
    if ok:
        c.execute("UPDATE reports SET job=?, updated=? WHERE path=? AND state='fixing'", (note, now, j["path"]))
    else:                                       # back to the admin; the person who reported it isn't bothered
        c.execute("UPDATE reports SET state='open', job=?, updated=? WHERE path=? AND state='fixing'", ("Didn't work: " + note, now, j["path"]))


def done(rows):
    with db.conn() as c:
        for x in rows:
            j = c.execute("SELECT * FROM fixjobs WHERE id=? AND state='claimed'", (x["id"],)).fetchone()
            if j:
                _finish(c, j, bool(x.get("ok")), str(x.get("note") or "")[:400])
        c.execute("DELETE FROM fixjobs WHERE state IN ('done','failed') AND at<?", (int(time.time()) - KEEP,))


# ---------- after a scan: a new file where the reported one was means it's fixed ----------
def after_scan():
    now, fixed = int(time.time()), 0
    with db.conn() as c:
        for r in c.execute("SELECT * FROM reports WHERE state IN ('open','fixing')").fetchall():
            if r["season"] is None:
                have = c.execute("SELECT f.path, f.size FROM files f JOIN titles t ON t.id=f.title_id WHERE t.key=? AND f.root=? AND f.season IS NULL",
                                 (r["key"], r["root"])).fetchall()
            else:
                have = c.execute("""SELECT f.path, f.size FROM files f JOIN titles t ON t.id=f.title_id WHERE t.key=? AND f.root=? AND f.season=?
                                    AND f.ep<=? AND COALESCE(f.ep_end, f.ep)>=?""", (r["key"], r["root"], r["season"], r["ep"], r["ep"])).fetchall()
            if not have or any(h["path"] == r["path"] and h["size"] == r["size"] for h in have):
                continue                        # still the same file, or nothing there yet (removed, new copy on its way)
            c.execute("UPDATE reports SET state='fixed', updated=? WHERE id=?", (now, r["id"]))
            _notice(c, r["username"], r["key"], f"Fixed, play it again: {r['title']}")
            fixed += 1
        c.execute("DELETE FROM reports WHERE state IN ('fixed','dismissed') AND updated<?", (now - KEEP,))
    if fixed:
        log.info("reports: %d fixed by a new file", fixed)
    return fixed


# ---------- Check file: what's in it, and can 30 seconds of it be decoded. One at a time, at low priority ----------
_jobs = queue.Queue()
_worker = None
_wlock = threading.Lock()


def check_file(path, timeout=240):
    out = {"at": int(time.time()), "ok": False, "lines": []}
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name,height,channels:stream_tags=language",
                            "-of", "json", path], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        out["lines"] = ["The file couldn't be read in time."]
        return out
    if r.returncode:
        out["lines"] = ["The file couldn't be read: " + (r.stderr.strip().splitlines() or ["no reason given"])[-1][:200]]
        return out
    try:
        d = json.loads(r.stdout)
    except ValueError:
        d = {}
    streams = d.get("streams") or []
    dur = float((d.get("format") or {}).get("duration") or 0)
    kinds = [s.get("codec_type") for s in streams]
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    sums = ([f"{(v.get('codec_name') or '?').upper()} {v.get('height') or '?'}p"] if v else []) + \
        [", ".join(f"{(s.get('tags') or {}).get('language') or '?'} {(s.get('codec_name') or '?').upper()} {s.get('channels') or '?'}ch" for s in streams if s.get("codec_type") == "audio")] + \
        [f"{kinds.count('subtitle')} subtitle track{'s' if kinds.count('subtitle') != 1 else ''}"] + ([f"{round(dur / 60)} min"] if dur else [])
    out["lines"].append(" · ".join(x for x in sums if x))
    if "video" not in kinds:
        out["lines"].append("No picture in this file.")
    if "audio" not in kinds:
        out["lines"].append("No sound in this file.")
    start = max(0.0, dur * 0.1) if dur > 60 else 0.0
    try:
        t0 = time.time()
        r = subprocess.run(["nice", "-n", "15", "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-threads", "2", "-ss", f"{start:.0f}", "-t", "30",
                            "-i", path, "-map", "0:v:0?", "-map", "0:a?", "-f", "null", "-"], capture_output=True, text=True, timeout=timeout)
        errs = [x for x in r.stderr.splitlines() if x.strip()]
        took = time.time() - t0
    except subprocess.TimeoutExpired:
        out["lines"].append("Decoding 30 seconds took too long, so it was stopped.")
        return out
    except OSError:
        out["lines"].append("The check couldn't run.")
        return out
    m = int(start // 60)
    if r.returncode or errs:
        out["lines"].append(f"30 seconds from {m} min in: {len(errs)} error{'s' if len(errs) != 1 else ''} while decoding.")
        out["lines"] += [e[:200] for e in errs[:3]]
    else:
        out["lines"].append(f"30 seconds from {m} min in decoded cleanly ({took:.0f} s).")
    out["ok"] = not (r.returncode or errs) and "video" in kinds and "audio" in kinds
    return out


def _work():
    while True:
        path = _jobs.get()
        try:
            res = check_file(path)
        except Exception:
            log.exception("check file")
            res = {"at": int(time.time()), "ok": False, "lines": ["The check went wrong."]}
        with db.conn() as c:
            c.execute("UPDATE reports SET checked=? WHERE path=? AND state IN ('open','fixing')", (json.dumps(res), path))


def queue_check(c, path):
    global _worker
    c.execute("UPDATE reports SET checked=? WHERE path=? AND state IN ('open','fixing')", (json.dumps({"checking": True}), path))
    with _wlock:
        if not _worker or not _worker.is_alive():
            _worker = threading.Thread(target=_work, name="report-check", daemon=True)
            _worker.start()
    _jobs.put(path)


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["pending"]:
        print(json.dumps(pending()))
    elif sys.argv[1:] == ["done"]:
        done(json.load(sys.stdin))
