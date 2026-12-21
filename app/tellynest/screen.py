"""0.52: screen time for profiles inside an account (children). Off unless a parent sets it.

Counted on the server: every few seconds, each profile that's being sent video (any device, Chromecast and AirPlay too) gets the
time since the last count, once however many screens it's on. At the limit, or at bedtime, its streams are stopped and new ones
refused, so it works on the Apple TV without an app update. The day starts again at midnight (the server's own time)."""
import logging
import re
import time

from . import db, media

log = logging.getLogger(__name__)
FED = 60                        # a stream that got a piece in the last minute is being watched (a paused one soon stops asking)
TICK = 10
MORE = 30                       # minutes a parent's PIN adds
MINUTES = (15, 30, 45, 60, 90, 120, 150, 180, 240, 300, 360)
TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def _day(now):
    return time.strftime("%Y-%m-%d", time.localtime(now))


def _mins(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def in_bedtime(start, end, now):
    if not (start and end) or start == end:
        return False
    t = time.localtime(now)
    m, a, b = t.tm_hour * 60 + t.tm_min, _mins(start), _mins(end)
    return a <= m < b if a < b else m >= a or m < b           # 19:30-07:00 goes past midnight


def _row(c, user):
    return c.execute("SELECT username, parent, st_weekday, st_weekend, bed_from, bed_to FROM users WHERE username=?", (user,)).fetchone()


def limited(r):
    return bool(r and r["parent"] and (r["st_weekday"] is not None or r["st_weekend"] is not None or (r["bed_from"] and r["bed_to"])))


def state(user, now=None):
    """{"limited", "left" (seconds, None = no daily limit), "reason" (why it can't play now, or None), "used", "limit", "bed"}"""
    now = now or time.time()
    with db.conn() as c:
        r = _row(c, user)
        if not limited(r):
            return {"limited": False}
        u = c.execute("SELECT secs, extra, until FROM screen_time WHERE username=? AND day=?", (r["username"], _day(now))).fetchone()
    used, extra, until = (u["secs"], u["extra"], u["until"]) if u else (0, 0, 0)
    limit = r["st_weekend"] if time.localtime(now).tm_wday >= 5 else r["st_weekday"]
    left = None if limit is None else max(0, int((limit + extra) * 60 - used))
    bed = in_bedtime(r["bed_from"], r["bed_to"], now) and now >= until    # a parent's extra 30 minutes also gets past bedtime, for those 30 minutes
    reason = "It's bedtime. Tellynest is off until " + r["bed_to"] + "." if bed else "Time's up for today." if left == 0 else None
    return {"limited": True, "left": left, "reason": reason, "used": int(used), "limit": limit, "extra": extra,
            "bed": f"{r['bed_from']}–{r['bed_to']}" if r["bed_from"] and r["bed_to"] else None}


def blocked(user):
    return state(user).get("reason")


def more(user, minutes=MORE):
    with db.conn() as c:
        day = _day(time.time())
        c.execute("INSERT OR IGNORE INTO screen_time VALUES(?,?,0,0,0)", (user, day))
        c.execute("UPDATE screen_time SET extra=extra+?, until=? WHERE username=? AND day=?", (minutes, int(time.time()) + minutes * 60, user, day))


def set_limits(c, user, weekday, weekend, bed_from, bed_to):
    for m in (weekday, weekend):
        if m is not None and m not in MINUTES:
            raise ValueError("Pick a time from the list.")
    bed_from, bed_to = (bed_from or "").strip(), (bed_to or "").strip()
    if bool(bed_from) != bool(bed_to) or any(x and not TIME.fullmatch(x) for x in (bed_from, bed_to)):
        raise ValueError("Bedtime needs a start and an end, like 19:30 and 07:00.")
    c.execute("UPDATE users SET st_weekday=?, st_weekend=?, bed_from=?, bed_to=? WHERE username=?", (weekday, weekend, bed_from, bed_to, user))


# ---------- the count ----------
def tick(now=None, last=None):
    """Add the time since the last count to each limited profile being sent video; stop the ones that have run out."""
    now = now or time.time()
    gap = min(max(0.0, now - (last or now - TICK)), 3 * TICK)
    watching = {s.user.lower(): s.user for s in list(media.sessions.values()) if now - getattr(s, "fed", 0) < FED}
    stop = []
    if watching:
        with db.conn() as c:
            for user in watching.values():
                r = _row(c, user)
                if not limited(r):
                    continue
                day = _day(now)
                c.execute("INSERT OR IGNORE INTO screen_time VALUES(?,?,0,0,0)", (r["username"], day))
                c.execute("UPDATE screen_time SET secs=secs+? WHERE username=? AND day=?", (gap, r["username"], day))
                stop.append(r["username"])
            c.execute("DELETE FROM screen_time WHERE day<?", (_day(now - 40 * 86400),))
    for user in stop:
        why = state(user, now).get("reason")
        if why:
            log.info("screen time: stopping %s (%s)", user, why)
            media.stop_user(user)


def tick_forever(stopped):
    last = time.time()
    while not stopped.wait(TICK):
        now = time.time()
        try:
            tick(now, last)
        except Exception:
            log.exception("screen time")
        last = now
