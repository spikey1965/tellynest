"""Download progress and "Ready to watch" notices (0.49.0).

What Radarr and Sonarr are downloading comes from queue.json, written every minute by a job on the NAS (tools/arr_queue.py),
so the arrs' keys never come into the player. Without that file (a fresh install) there are simply no badges.

Wants: a title someone asked for (a request, or a watchlist add) that isn't in the library yet. When it arrives, they get
a notice (the bell, top right) and the admin a Gotify message. Things already in the library never make a notice, and a
show that's already here doesn't make one for each new episode."""
import json
import logging
import os
import threading
import time

from . import alerts, asks, auth, db, library, settings

log = logging.getLogger(__name__)
STALE = 20 * 60                 # older than this, the NAS job has stopped: show nothing rather than an old percentage
KEEP = 30 * 86400               # notices, and wants that came true, are kept 30 days
RANK = ("downloading", "importing", "waiting", "stuck", "failed", "searching")
SHORT = {"downloading": "", "importing": "Adding", "waiting": "Waiting", "stuck": "Held up", "failed": "Retrying", "searching": "Searching"}
_cache = {"at": None, "data": {"made": 0, "items": [], "missing": []}}
_lock = threading.Lock()


def _path():
    return os.path.join(db.DATA, "queue.json")


def data():
    """The last queue.json, or an empty one when it's missing, broken or too old."""
    p = _path()
    with _lock:
        try:
            at = os.stat(p).st_mtime
            if at != _cache["at"]:
                with open(p) as f:
                    d = json.load(f)
                if isinstance(d, dict) and isinstance(d.get("items"), list) and isinstance(d.get("missing"), list):
                    _cache.update(at=at, data=d)
        except (OSError, ValueError):
            _cache.update(at=None, data={"made": 0, "items": [], "missing": []})
        d = _cache["data"]
    return d if time.time() - (d.get("made") or 0) < STALE else {"made": 0, "items": [], "missing": []}


def nice_time(secs):
    if secs is None:
        return ""
    if secs < 60:
        return "under a minute"
    m = round(secs / 60)
    if m < 90:
        return f"about {m} min"
    if secs < 2 * 86400:
        h, m = divmod(m, 60)
        return f"about {h} h {m} min" if m else f"about {h} h"
    return f"about {round(secs / 86400)} days"


def _said(b):
    s, n = b["state"], b.get("n", 1)
    if s == "downloading":
        what = f"Downloading {n} episodes" if n > 1 else "Downloading"
        return f"{what} · {b['pct']}%" + (f" · {nice_time(b['secs'])}" if b.get("secs") else "")
    return {"importing": "Downloaded, adding it to the library now", "waiting": "Waiting to download", "stuck": "Downloaded, but it's held up",
            "failed": "That download failed, looking for another", "searching": "Not found yet, still looking"}[s]


def _merge(rows):
    """One badge for a title from its queue records: the furthest-along state wins. A season pack is one download
    shown on every episode, so size and time are counted once per download."""
    best = min(rows, key=lambda r: RANK.index(r["state"]))["state"]
    mine = [r for r in rows if r["state"] == best]
    by_dl = {}
    for r in mine:
        by_dl.setdefault(r["id"], r)
    size = sum(r["size"] for r in by_dl.values())
    left = sum(min(r["left"], r["size"]) for r in by_dl.values())
    secs = [r["secs"] for r in by_dl.values() if r.get("secs")]
    eps = sorted({(r["s"], r["e"]) for r in mine if r.get("e") is not None})
    b = {"state": best, "pct": max(0, min(100, int(100 * (size - left) / size))) if size else 0, "secs": max(secs) if secs else None,
         "n": len(eps) or 1, "eps": [{"s": s, "e": e} for s, e in eps]}
    return b | {"said": _said(b), "short": f"{b['pct']}%" if best == "downloading" else SHORT[best]}


def badges(libs, have=frozenset()):
    """{key: badge} for what these libraries hold. have = keys already in this person's library: those never say
    "still looking" (a film missing only in 4K, or an old gap in a show, isn't news)."""
    d, out, rows = data(), {}, {}
    for r in d["items"]:
        if r.get("lib") in libs and r.get("state") in RANK and r.get("key"):
            rows.setdefault(r["key"], []).append(r)
    for k, rs in rows.items():
        out[k] = _merge(rs)
    for m in d["missing"]:
        k = m.get("key")
        if k and m.get("lib") in libs and k not in out and k not in have:
            b = {"state": "searching", "pct": 0, "secs": None, "n": 1, "eps": []}
            out[k] = b | {"said": _said(b), "short": SHORT["searching"]}
    return out


def active_keys():
    return {r["key"] for r in data()["items"] if r.get("key")}


# ---------- wants and notices ----------
def _real(c, key, libs):
    """Is it in these libraries for real (not just a trailer or a coming-soon placeholder)?"""
    return c.execute("""SELECT t.id FROM titles t JOIN files f ON f.title_id=t.id WHERE t.key IN (SELECT value FROM json_each(?)) AND f.root IN (SELECT value FROM json_each(?)) LIMIT 1""",
                     (json.dumps(sorted(asks.same(c, key))), json.dumps(libs))).fetchone()


def _libs(c, username):
    r = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    if not r:
        return None, None
    base = c.execute("SELECT * FROM users WHERE username=?", (r["parent"],)).fetchone() if r["parent"] else r
    if not base:
        return None, None
    on = settings.libs_on(c)
    return [x for x in auth._public(base)["libs"] if x in on], r


def want(c, username, key, title=None):
    """Someone asked for it. If it's already here for them there's nothing to wait for."""
    if not title:
        r = c.execute("SELECT title FROM titles WHERE key=?", (key,)).fetchone()
        title = r["title"] if r else ""
    libs, _ = _libs(c, username)
    done = 1 if libs is None or _real(c, key, libs) else 0
    c.execute("INSERT INTO wants(username, key, title, since, done) VALUES(?,?,?,?,?) ON CONFLICT(username, key) DO NOTHING",
              (username, key, (title or "")[:200], int(time.time()), done))


def unwant(c, username, key):
    c.execute("DELETE FROM wants WHERE username=? AND key=? AND done=0", (username, key))


def seed():
    """Fill wants from what was asked for before 0.49.0. Anything already here is marked done, so the first scan after the
    update doesn't announce a pile of old arrivals."""
    with db.conn() as c:
        names = {**{r["key"]: r["title"] for r in c.execute("SELECT key, title FROM titles")},
                 **{r["key"]: r["title"] for r in c.execute("SELECT key, title FROM requests")}}
        found = {}
        try:
            from . import discover
            found = {k: i["title"] for k, i in discover.items().items()}
        except Exception:
            pass
        for r in c.execute("SELECT username, key FROM watchlist").fetchall():
            want(c, r["username"], r["key"], names.get(r["key"]) or found.get(r["key"], ""))
        for r in c.execute("SELECT username, key, title FROM requests WHERE state<>'failed'").fetchall():
            want(c, r["username"], r["key"], r["title"])


def check():
    """After a scan: anything someone was waiting for that's now in their library makes a notice."""
    arrived = {}
    now = int(time.time())
    with db.conn() as c:
        for w in c.execute("SELECT rowid, * FROM wants WHERE done=0").fetchall():
            libs, who = _libs(c, w["username"])
            if libs is None:
                c.execute("DELETE FROM wants WHERE rowid=?", (w["rowid"],))
                continue
            t = c.execute("""SELECT t.id, t.key, t.title, t.cert FROM titles t JOIN files f ON f.title_id=t.id
                             WHERE t.key IN (SELECT value FROM json_each(?)) AND f.root IN (SELECT value FROM json_each(?)) LIMIT 1""", (json.dumps(sorted(asks.same(c, w["key"]))), json.dumps(libs))).fetchone()
            if not t:
                continue
            c.execute("UPDATE wants SET done=1, since=? WHERE rowid=?", (now, w["rowid"]))
            if t["key"] != w["key"]:                 # 0.76: on the watchlist by its number, in the library by its folder's name
                c.execute("UPDATE OR IGNORE watchlist SET key=? WHERE username=? AND key=?", (t["key"], w["username"], w["key"]))
                c.execute("DELETE FROM watchlist WHERE username=? AND key=?", (w["username"], w["key"]))
            if who["parent"] and not auth.age_ok(t["cert"], who["maxage"], bool(who["unrated"])):
                continue                    # above this profile's age limit: it can't open it, so it isn't told
            c.execute("INSERT INTO notices(username, key, title_id, text, at, seen) VALUES(?,?,?,?,?,0)",
                      (w["username"], t["key"], t["id"], f"Ready to watch: {t['title']}", now))
            arrived.setdefault(t["title"], []).append(who["display"] or w["username"])
        c.execute("DELETE FROM notices WHERE at<?", (now - KEEP,))
        c.execute("DELETE FROM wants WHERE done=1 AND since<?", (now - KEEP,))
    for title, people in arrived.items():
        log.info("ready to watch: %s (asked for by %s)", title, ", ".join(people))
        try:
            if alerts.saved().get("token"):
                alerts.send("Tellynest: ready to watch", f"{title} is in the library (asked for by {', '.join(people)}).", 4)
        except Exception:
            pass
    return len(arrived)


def notices(c, username):
    rows = [dict(r) for r in c.execute("SELECT id, key, title_id, text, at, seen, link FROM notices WHERE username=? ORDER BY at DESC, id DESC LIMIT 30", (username,))]
    return {"items": [{k: r[k] for k in ("id", "title_id", "text", "at", "link")} | {"seen": bool(r["seen"])} for r in rows],
            "unread": sum(1 for r in rows if not r["seen"])}


def seen(c, username):
    c.execute("UPDATE notices SET seen=1 WHERE username=? AND seen=0", (username,))


# ---------- the watcher: when something leaves the queue, scan at once so it shows up (and its notice goes out) ----------
def watch_forever(stop, every=20):
    before = active_keys()
    owed = False
    while not stop.wait(every):
        try:
            now = active_keys()
            if before - now:
                owed = True                 # finished (or removed): worth a look either way, a scan is ~3 s
            before = now
            if owed and library.scan():     # False while another scan runs: try again next time round
                owed = False
        except Exception:
            log.exception("download watcher")
