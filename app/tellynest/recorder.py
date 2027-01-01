"""Records Live TV. The stream is saved exactly as Tunerkit sends it, in parts if it drops out, then joined into one .mkv.

Recording continues after a restart of the player. Rows that were cancelled or deleted stay (hidden), so a series
doesn't book the same episode again."""
import json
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


def has_any(user, admin):
    """0.61: has this person any finished recordings? Their page stays when live TV is taken away."""
    with db.conn() as c:
        return c.execute(f"SELECT 1 FROM recordings WHERE status='done'{'' if admin else ' AND ' + MINE} LIMIT 1", {"u": user}).fetchone() is not None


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


def is_sport(title, chname, cat=""):
    """0.55: a sport recording, decided when it's booked: live sport on a sports channel, or a boxing/UFC fight on any channel"""
    return bool(live.sport_title(title) and live.is_sport_channel(chname) or live.fight_title(title, cat))


# ---------- 0.58: a sports folder for each account, with a limit ----------
GB = 1_000_000_000
RATE = 3.5 * GB                 # an hour of sport, until there are enough recordings here to measure it


def in_folder(r):
    """What counts towards someone's sports folder: anything from a sports channel, replays and highlights too, and fights on any channel.
    Wider than the sport flag, which decides what the daily job deletes."""
    return bool(r["sport"]) or live.is_sport_channel(r["chname"])


def _wants_folder(p):
    """The same for a programme in the guide"""
    return live.is_sport_channel(p["name"]) or is_sport(p["title"], p["name"], p["cat"] if "cat" in p.keys() else "")


def _account(c, user):
    """The account a name belongs to: a profile shares its account's folder."""
    r = c.execute("SELECT username, parent FROM users WHERE username=?", (user,)).fetchone()
    return (r["parent"] or r["username"]) if r else user


def folder(user):
    """Sport/<name>, inside the recordings folder. The name can't lead anywhere else."""
    return os.path.join("Sport", re.sub(r"[^\w.-]", "_", user).strip(".") or "_")


def make_folders():
    """Every account has its sports folder, a new one within a minute."""
    with db.conn() as c:
        names = [r["username"] for r in c.execute("SELECT username FROM users WHERE parent IS NULL")]
    for n in names:
        os.makedirs(os.path.join(DIR, folder(n)), exist_ok=True)


def renamed(old):
    """The old sports folder goes if it's empty. One with recordings stays: they're found by where they are."""
    try:
        os.rmdir(os.path.join(DIR, folder(old)))
    except OSError:
        pass


def _rate(c):
    """Bytes for an hour of sport, from the last recordings here"""
    rows = [r for r in c.execute("SELECT size, dur, sport, chname FROM recordings WHERE size>0 AND dur>600 ORDER BY start DESC LIMIT 200") if in_folder(r)][:20]
    return min(max(sum(r["size"] for r in rows) / sum(r["dur"] for r in rows) * 3600, GB), 12 * GB) if len(rows) >= 3 else RATE


def _guess(c, r):
    """What a booked programme will take, with its early start and late finish"""
    return int((r["stop"] - r["start"] + sum(pad())) / 3600 * _rate(c))


def sport_use(user, c=None):
    """How full someone's sports folder is: finished recordings, and what the booked ones will take."""
    if c is None:
        with db.conn() as c:
            return sport_use(user, c)
    who = _account(c, user)
    rows = [r for r in c.execute(f"""SELECT * FROM recordings WHERE status IN ('scheduled','recording','done') AND ({MINE}
                        OR username COLLATE NOCASE IN (SELECT username FROM users WHERE parent=:u COLLATE NOCASE)) ORDER BY start DESC""", {"u": who}) if in_folder(r)]
    used = sum(r["size"] for r in rows if r["status"] == "done")
    booked = 0
    for r in rows:
        if r["status"] == "recording":
            now = sum(os.path.getsize(p) for p in _parts(r["id"]))
            used, booked = used + now, booked + max(0, _guess(c, r) - now)
        elif r["status"] == "scheduled":
            booked += _guess(c, r)
    u = c.execute("SELECT sport_gb FROM users WHERE username=?", (who,)).fetchone()
    limit = (u["sport_gb"] if u else 100) * GB
    keep = settings.get("sport_keep", c)
    return {"name": who, "used": used, "booked": booked, "limit": limit, "hours": round(max(0, limit - used - booked) / _rate(c), 1) if limit else None,
            "items": [{"id": r["id"], "title": live.sport_title(r["title"]) or live.fight_title(r["title"]) or r["title"], "sub": r["sub"], "chname": r["chname"], "start": r["start"], "dur": r["dur"],
                       "size": r["size"] or (_guess(c, r) if r["status"] == "scheduled" else 0), "status": r["status"], "sport": bool(r["sport"]), "deletes": deletes_at(r, keep), "pic": picture(r)} | _shared(c, r, who) for r in rows]}


def _shared(c, r, user):
    """For the pages: who else has it, and who's keeping it"""
    ppl, by = people(c, r), [x.lower() for x in _keepers(r)]
    mine = user.lower() in [x.lower() for x in ppl]
    return {"mine": mine, "with": [x for x in ppl if x.lower() != user.lower()] if mine else ppl[1:], "kept": (user if mine else r["username"]).lower() in by,
            "held": bool(by) and mine and user.lower() not in by}


def _no_room(c, user, p):
    """Why this sport programme doesn't fit in someone's folder, or None"""
    d = sport_use(user, c)
    need = _guess(c, p)
    if not d["limit"] or d["used"] + d["booked"] + need <= d["limit"]:
        return None
    left, size = max(0, d["limit"] - d["used"] - d["booked"]) / GB, d["limit"] // GB
    return (f"Your sports folder is full ({size} GB). Delete something first." if left < 1 else
            f"This needs about {need / GB:.0f} GB and your sports folder has {left:.0f} GB left of {size}. Delete something first, or cancel a booking.")


# ---------- 0.59: people who record the same programme share one recording ----------
MINE = "(username=:u COLLATE NOCASE OR id IN (SELECT rid FROM rec_shares WHERE username=:u COLLATE NOCASE AND gone=0))"


def people(c, r):
    """Everyone whose list a recording is on, the owner first"""
    return [r["username"]] + [x["username"] for x in c.execute("SELECT username FROM rec_shares WHERE rid=? AND gone=0 ORDER BY rowid", (r["id"],)) if x["username"].lower() != r["username"].lower()]


def on_it(c, r, user):
    return user.lower() in [x.lower() for x in people(c, r)]


def _keepers(r):
    by = json.loads(r["kept_by"])
    return by or ([r["username"]] if r["kept"] else [])         # kept before 0.59: by the owner


def _join(c, user, r):
    c.execute("INSERT OR REPLACE INTO rec_shares(rid, username, gone) VALUES(?,?,0)", (r["id"], user))


def leave(c, r, user):
    """Take a shared recording off one person's list. Returns who still has it; nobody = it wasn't shared, and nothing was done."""
    others = [x for x in people(c, r) if x.lower() != user.lower()]
    if not others or not on_it(c, r, user):
        return []
    c.execute("INSERT OR REPLACE INTO rec_shares(rid, username, gone) VALUES(?,?,1)", (r["id"], user))
    if r["username"].lower() == user.lower():               # the next person takes it over
        c.execute("DELETE FROM rec_shares WHERE rid=? AND username=?", (r["id"], others[0]))
        c.execute("UPDATE recordings SET username=? WHERE id=?", (others[0], r["id"]))
    by = [x for x in _keepers(r) if x.lower() != user.lower()]
    c.execute("UPDATE recordings SET kept=?, kept_by=? WHERE id=?", (int(bool(by)), json.dumps(by), r["id"]))
    c.execute("DELETE FROM progress WHERE key=? AND username=?", (f"rec:{r['id']}", user))
    return others


def drop(c, user, every=False):
    """Someone who can't record any more: their bookings go, except for the others on them. every: a deleted account, off finished ones too."""
    for r in c.execute(f"SELECT * FROM recordings WHERE {MINE}" + ("" if every else " AND status='scheduled'"), {"u": user}).fetchall():
        if not leave(c, r, user) and r["status"] == "scheduled":
            c.execute("UPDATE recordings SET status='cancelled' WHERE id=?", (r["id"],))
    if every:
        c.execute("DELETE FROM rec_shares WHERE username=?", (user,))


def _add(c, user, p, note=""):
    old = c.execute("SELECT id, username FROM recordings WHERE channel=? AND start=?", (p["channel"], p["start"])).fetchone()
    if old:                 # cancelled or deleted by whoever had it before: it doesn't go back on their list
        c.execute("UPDATE rec_shares SET gone=1 WHERE rid=?", (old["id"],))
        if old["username"].lower() != user.lower():
            c.execute("INSERT OR REPLACE INTO rec_shares(rid, username, gone) VALUES(?,?,1)", (old["id"], old["username"]))
        c.execute("DELETE FROM rec_shares WHERE rid=? AND username=?", (old["id"], user))
    c.execute("""INSERT INTO recordings(username, channel, chname, title, sub, descr, start, stop, status, error, sport) VALUES(?,?,?,?,?,?,?,?,'scheduled',?,?)
                 ON CONFLICT(channel, start) DO UPDATE SET username=excluded.username, stop=excluded.stop, status='scheduled', error=excluded.error,
                 path='', size=0, dur=0, began=0, sport=excluded.sport, kept=0, kept_by='[]', warned=0 WHERE status IN ('cancelled','deleted','failed')""",
              (user, p["channel"], p["name"], p["title"], p["sub"], p["descr"], p["start"], p["stop"], note, int(is_sport(p["title"], p["name"], p["cat"] if "cat" in p.keys() else ""))))


PROG = "SELECT p.*, ch.name FROM live_prog p JOIN live_channels ch ON ch.id=p.channel WHERE "


def book(user, channel, start, series, extra=False):
    """Returns whose recording it shares, or None for a new one"""
    shares = None
    with _lock, db.conn() as c:
        p = c.execute(PROG + "p.channel=? AND p.start=?", (channel, start)).fetchone()
        if (not p or channel in settings.get("hidden", c)) and extra and not series:      # 0.56: an admin, from Sports search
            from . import chansearch
            p = chansearch.addon_programme(channel, start)
        elif p and channel in settings.get("hidden", c):
            p = None
        if not p:
            raise ValueError("That programme is no longer in the guide. Refresh the page.")
        if p["stop"] <= time.time():
            raise ValueError("That programme has finished.")
        have = c.execute("SELECT * FROM recordings WHERE channel=? AND start=? AND status IN ('scheduled','recording','done')", (channel, start)).fetchone()
        mine = have and on_it(c, have, user)
        if mine and not series:
            raise ValueError("There's already a recording of that programme. Delete it first to record it again." if have["status"] == "done"
                             else "That programme is already being recorded.")
        if not mine:
            if not have and _clash(c, channel, p["start"], p["stop"]):              # sharing one needs no stream of its own
                raise ValueError("Other channels are already being recorded at that time, and that uses all your IPTV streams.")
            if _wants_folder(p) and (full := _no_room(c, user, p)):
                raise ValueError(full)
            if have:
                shares = have["username"]
                _join(c, user, have)
            else:
                _add(c, user, p)
        if series:
            c.execute("INSERT OR IGNORE INTO rec_rules(username, channel, chname, title) VALUES(?,?,?,?)", (user, channel, p["name"], p["title"]))
    if series:
        match_rules()
    return shares


def match_rules():
    """Book every coming episode of the series people asked for, leaving out repeats they already have. One someone else has booked is shared."""
    now = int(time.time())
    with _lock, db.conn() as c:
        for r in c.execute("SELECT * FROM rec_rules").fetchall():
            u = r["username"]
            same = lambda x: (x["sub"], x["descr"]) if x["sub"] or x["descr"] else x["start"]
            rows = c.execute("SELECT * FROM recordings WHERE channel=? AND title=?", (r["channel"], r["title"])).fetchall()
            off = {x["rid"] for x in c.execute("SELECT rid FROM rec_shares WHERE username=?", (u,))}            # on it, or took it off their list
            own = [x for x in rows if x["id"] in off or x["username"].lower() == u.lower()]
            theirs = [x for x in rows if x not in own and x["status"] in ("scheduled", "recording") and x["stop"] > now]
            had = {same(x) for x in own if x["status"] in ("scheduled", "recording", "done", "deleted")}
            known = {x["start"] for x in own} | {x["start"] for x in rows if x["status"] == "done"}
            for p in c.execute(PROG + "p.channel=? AND p.title=? AND p.start>? ORDER BY p.start", (r["channel"], r["title"], now)).fetchall():
                if p["start"] in known or same(p) in had:
                    continue
                if _wants_folder(p) and _no_room(c, u, p):      # tried again with the next guide, in case there's room by then
                    key = f"full:{p['channel']}:{p['start']}"
                    if not c.execute("SELECT 1 FROM notices WHERE key=? AND username=?", (key, u)).fetchone():
                        c.execute("INSERT INTO notices(username, key, title_id, text, at, seen) VALUES(?,?,NULL,?,?,0)",
                                  (u, key, f"{p['title']} on {time.strftime('%A', time.localtime(p['start']))} isn't booked: your sports folder is full. Delete something to make room.", now))
                    continue
                if x := next((x for x in theirs if same(x) == same(p) or x["start"] == p["start"]), None):
                    _join(c, u, x)
                else:
                    _add(c, u, p, "Clashes with other recordings, so it may not work." if _clash(c, p["channel"], p["start"], p["stop"]) else "")
                had.add(same(p))


def remove(rid, user=None):
    """Cancel a booking, stop a recording (and keep what there is), or delete a finished one. When it's shared, a person on it only takes it off
    their own list. Returns who still has it."""
    with _lock:
        with db.conn() as c:
            r = c.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
            if r and user and (still := leave(c, r, user)):
                return still
        if not r:
            return []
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
        return []


def _record(r):
    rid, end, why = r["id"], r["stop"] + pad()[1], ""
    try:
        os.makedirs(os.path.join(DIR, ".parts"), exist_ok=True)
        if in_folder(r) and not r["began"]:               # one that has started is always finished, even if it goes a little over
            with _lock, db.conn() as c:
                full = [x for x in people(c, r) if (d := sport_use(x, c))["limit"] and d["used"] >= d["limit"]]
                for x in full:
                    c.execute("INSERT INTO notices(username, key, title_id, text, at, seen) VALUES(?,?,NULL,?,?,0)", (x, f"recfull:{rid}", f"{r['title']} wasn't recorded: your sports folder is full.", int(time.time())))
                    log.info("recording %s not started for %s: their sports folder is full", rid, x)
                    now = c.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
                    if not leave(c, now, x):            # nobody else is on it
                        c.execute("UPDATE recordings SET status='failed', error='Your sports folder was full.' WHERE id=?", (rid,))
                        return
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
    if in_folder(r):
        with db.conn() as c:
            name = os.path.join(folder(_account(c, r["username"])), name)
        os.makedirs(os.path.dirname(os.path.join(DIR, name)), exist_ok=True)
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


def _playing():
    return {-s.file["id"] for s in list(media.sessions.values()) if type(s.file["id"]) is int and s.file["id"] < 0}


def _gone(rid, why):
    """Delete one finished recording for the clean-up, and note it for Settings > Activity. Not while it plays."""
    with db.conn() as c:
        r = c.execute("SELECT * FROM recordings WHERE id=? AND status='done' AND kept=0", (rid,)).fetchone()
    if not r or rid in _playing():
        return False
    f = os.path.realpath(os.path.join(DIR, r["path"])) if r["path"] else ""
    if f and not f.startswith(os.path.realpath(DIR) + os.sep):
        log.warning("recording %s not deleted: its file isn't in the recordings folder", rid)
        return False
    try:
        remove(rid)
    except OSError as e:
        log.warning("recording %s couldn't be deleted: %s", rid, type(e).__name__)
        return False
    with db.conn() as c:
        c.execute("INSERT INTO rec_deleted(rid, username, title, chname, size, recorded, at, why) VALUES(?,?,?,?,?,?,?,?)",
                  (rid, r["username"], r["title"], r["chname"], r["size"], r["start"], int(time.time()), why))
    log.info("recording %s deleted: %s", rid, why)
    return True


def tidy():
    """Delete finished recordings older than the admin wants to keep. Only ones made here, never a kept one, never one that's playing."""
    keep = settings.get("dvr")["keep"]
    if not keep:
        return
    with db.conn() as c:
        old = [r["id"] for r in c.execute("SELECT id FROM recordings WHERE status='done' AND kept=0 AND stop<?", (time.time() - keep * 86400,))]
    for rid in old:
        _gone(rid, f"Older than {keep} days")


# ---------- 0.55: sport recordings go after a while (Settings > Live TV & DVR), unless someone pressed Keep ----------
WARN = 3 * 86400
SOON = 7 * 86400


def deletes_at(r, keep=None):
    """When the daily job will delete this recording, or None"""
    keep = settings.get("sport_keep") if keep is None else keep
    if not keep or not r["sport"] or r["kept"] or r["status"] != "done":
        return None
    return r["stop"] + keep * 86400


def flag_old():
    """Recordings from before 0.55 get their sport flag once, from their title and channel"""
    with db.conn() as c:
        rows = c.execute("SELECT id, title, chname FROM recordings WHERE sport=0 AND status IN ('scheduled','recording','done')").fetchall()
        c.executemany("UPDATE recordings SET sport=1 WHERE id=?", [(r["id"],) for r in rows if is_sport(r["title"], r["chname"])])


def warn(now=None):
    """A bell notice, once, 3 days before a sport recording goes"""
    now = int(now or time.time())
    keep = settings.get("sport_keep")
    if not keep:
        return 0
    n = 0
    with db.conn() as c:
        for r in c.execute("SELECT * FROM recordings WHERE status='done' AND sport=1 AND kept=0 AND warned=0").fetchall():
            at = deletes_at(r, keep)
            if at and at - now <= WARN:
                when = time.strftime("%A", time.localtime(at)) if at - now > 86400 else "tomorrow" if at - now > 0 else "today"
                c.executemany("INSERT INTO notices(username, key, title_id, text, at, seen) VALUES(?,?,?,?,?,0)",
                          [(who, f"rec:{r['id']}", None, f"Your recording of {live.sport_title(r['title']) or live.fight_title(r['title']) or r['title']} will be deleted {'on ' + when if when not in ('today', 'tomorrow') else when}. Press Keep in Recordings to hold on to it.", now) for who in people(c, r)])
                c.execute("UPDATE recordings SET warned=1 WHERE id=?", (r["id"],))
                n += 1
    return n


def sport_tidy(now=None):
    """The daily job: sport recordings past their time. Never one that's recording, kept or being watched."""
    now = int(now or time.time())
    keep = settings.get("sport_keep")
    gone = 0
    if keep:
        with db.conn() as c:
            rows = c.execute("SELECT * FROM recordings WHERE status='done' AND sport=1 AND kept=0").fetchall()
        for r in rows:
            at = deletes_at(r, keep)
            if at and at <= now:
                gone += _gone(r["id"], f"Sport, older than {keep} days")
    with db.conn() as c:
        c.execute("DELETE FROM rec_deleted WHERE at<?", (now - 90 * 86400,))
    return gone


def keep(rid, on, user):
    """A shared one stays for as long as anyone on it keeps it. An admin who isn't on it answers for the owner."""
    with _lock, db.conn() as c:
        r = c.execute("SELECT * FROM recordings WHERE id=?", (rid,)).fetchone()
        who = user if on_it(c, r, user) else r["username"]
        by = [x for x in _keepers(r) if x.lower() != who.lower()] + ([who] if on else [])
        c.execute("UPDATE recordings SET kept=?, kept_by=?, warned=CASE WHEN ? THEN warned ELSE 0 END WHERE id=?", (int(bool(by)), json.dumps(by), int(bool(by)), rid))


def run_forever(stopped):
    seen, tidied, daily, made = None, 0, "", 0
    try:
        flag_old()
    except Exception:
        log.exception("recorder: sport flags")
    while not stopped.wait(3):
        try:
            if not enabled():
                continue
            if live.state["last"] != seen:           # a fresh guide
                seen = live.state["last"]
                match_rules()
            tick()
            if time.time() - made > 60:
                made = time.time()
                make_folders()
            if time.time() - tidied > 3600:
                tidied = time.time()
                tidy()
                tidy_pictures()
                warn()
            today = time.strftime("%Y-%m-%d")
            if daily != today and time.strftime("%H:%M") >= "04:30":       # once a day, after the 03:00 backup
                daily = today
                sport_tidy()
        except Exception:
            log.exception("recorder")


def shutdown():
    _stopping.set()


def listing(user, admin):
    with db.conn() as c:
        mine = "" if admin else " AND username=:u"
        rec = "" if admin else f" AND {MINE}"
        rows = [dict(r) for r in c.execute(f"SELECT * FROM recordings WHERE status NOT IN ('cancelled','deleted'){rec} ORDER BY start", {"u": user})]
        rules = [dict(r) for r in c.execute(f"SELECT * FROM rec_rules WHERE 1{mine} ORDER BY title", {"u": user})]
        pos = {r["key"]: r for r in c.execute("SELECT * FROM progress WHERE username=? AND key LIKE 'rec:%'", (user,))}
        for r in rows:
            r.update(_shared(c, r, user))
    keep = settings.get("sport_keep")
    for r in rows:
        p = pos.get(f"rec:{r['id']}")
        r["pos"], r["seen"] = (p["pos"], bool(p["done"])) if p else (0, False)
        r["deletes"] = None if r["held"] else deletes_at(r, keep)
        r["sport"] = bool(r["sport"])
        r["pic"] = picture(r)
        r.pop("path")
        r.pop("kept_by")
        r.pop("warned", None)
    return {"items": rows, "rules": rules, "free": shutil.disk_usage(DIR).free if enabled() else 0}


# ---------- 0.76: a picture of someone's own choosing for a recording ----------
def picture_path(rid):
    return os.path.join(db.DATA, "art", "custom", f"recording-{int(rid)}.jpg")


def picture(r):
    return f"/api/recordings/{r['id']}/picture?v={r['pic']}" if r["pic"] else ""


def set_picture(rid, raw):
    p = picture_path(rid)
    if raw:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".part", "wb") as f:
            f.write(raw)
        os.replace(p + ".part", p)
    elif os.path.exists(p):
        os.remove(p)
    with db.conn() as c:
        c.execute("UPDATE recordings SET pic=? WHERE id=?", (int(time.time()) if raw else 0, rid))


def tidy_pictures():
    """Pictures of recordings that have been deleted"""
    with db.conn() as c:
        for r in c.execute("SELECT id FROM recordings WHERE pic>0 AND status NOT IN ('scheduled','recording','done')").fetchall():
            if os.path.exists(picture_path(r["id"])):
                os.remove(picture_path(r["id"]))
            c.execute("UPDATE recordings SET pic=0 WHERE id=?", (r["id"],))


def schedule(channel, user=""):
    now = int(time.time())
    with db.conn() as c:
        ch = c.execute("SELECT id, num, name, logo FROM live_channels WHERE id=?", (channel,)).fetchone()
        if not ch or channel in settings.get("hidden", c):
            return None
        booked = {s for ch_, s in live.booked(c, user) if ch_ == channel}
        progs = [{k: r[k] for k in ("start", "stop", "title", "sub", "descr")} | {"rec": r["start"] in booked}
                 for r in c.execute("SELECT * FROM live_prog WHERE channel=? AND stop>? ORDER BY start", (channel, now))]
    return {"channel": dict(ch), "programmes": progs}


def as_file(c, rid, user, admin):
    """A finished recording in the shape the player uses for library files. Its id is negative, so the two never mix."""
    r = c.execute("SELECT * FROM recordings WHERE id=? AND status='done'", (rid,)).fetchone()
    if not r or not (admin or on_it(c, r, user)):
        return None
    path = os.path.join(DIR, r["path"])
    return {"id": -rid, "path": path, "size": r["size"], "mtime": r["start"], "probe": None, "season": None, "ep": None, "ep_end": None,
            "key": f"rec:{rid}", "title": r["title"], "kind": "recording"}
