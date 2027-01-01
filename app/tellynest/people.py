"""0.70: people pages: everything someone has made, what's in the library first, then what isn't.

Who made each title in the library is kept in credits, by TMDB's number for the person, so two people with the same name aren't mixed up.
A person's whole list is fetched when their page is first opened and kept a month. On a server with its own jobs (/config/host-jobs)
tools/people.py asks TMDB and holds the key; anywhere else this does it itself, with the free key from Settings > Connections (/config/tmdb-key.json)."""
import json
import logging
import os
import re
import sys
import threading
import time

from . import arrs, db, filmography

log = logging.getLogger("tellynest")
DAY = 86400
FRESH, OLD, DROP = 30 * DAY, 90 * DAY, 150 * DAY            # a person, a title's credits; TMDB allows six months
ALIVE, TRIES, SOON = 21 * 60, 3, 3600
BATCH, IDLE = 12, 150                                        # for people who are waiting, and the slow round through the library
_soon, _state = threading.Event(), {"note": ""}
_at = lambda name: os.path.join(db.DATA, name)


# ---------- is there anything to ask TMDB with ----------
def key():
    try:
        with open(_at("tmdb-key.json")) as f:
            k = json.load(f).get("key", "")
        return k if filmography.KEY.fullmatch(k) else ""
    except (OSError, ValueError, AttributeError, TypeError):
        return ""


def ready():
    if arrs.host_jobs():
        try:
            return time.time() - os.stat(_at("people-job")).st_mtime < ALIVE
        except OSError:
            return False
    return bool(key())


def save_key(k):
    if arrs.host_jobs():
        raise PermissionError("This server's own job looks after TMDB here.")
    k = (k or "").strip()
    if not k:
        try:
            os.unlink(_at("tmdb-key.json"))
        except FileNotFoundError:
            pass
        return "Taken away."
    if not filmography.KEY.fullmatch(k):
        raise ValueError("That isn't a TMDB key. Copy the API key or the API read access token from your TMDB account.")
    try:
        filmography.client(k)("configuration")
    except filmography.Refused:
        raise ValueError("TMDB doesn't accept that key.") from None
    except filmography.Fail as e:
        raise ValueError(f"{e} Try again in a minute.") from None
    fd = os.open(_at("tmdb-key.json.tmp"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"key": k}, f)
    os.replace(_at("tmdb-key.json.tmp"), _at("tmdb-key.json"))
    _state["note"] = ""
    _soon.set()
    return "Connected to TMDB."


def status(c):
    n = c.execute(f"SELECT count(*), sum(EXISTS(SELECT 1 FROM credited WHERE key=t.key)) FROM titles t WHERE {OWNED}").fetchone()
    return {"host": arrs.host_jobs(), "on": ready(), "key": bool(key()), "titles": n[0], "done": n[1] or 0, "note": _state["note"]}


# ---------- asking ----------
OWNED = "EXISTS(SELECT 1 FROM files WHERE title_id=t.id AND root NOT LIKE '%:%')"


def want(c, job):
    """Put it at the front. False when it has failed too often lately, so nobody waits for nothing."""
    now = int(time.time())
    r = c.execute("SELECT tries, at FROM pjobs WHERE job=?", (job,)).fetchone()
    if r and r["tries"] >= TRIES:
        if now - r["at"] < SOON:
            return False
        c.execute("DELETE FROM pjobs WHERE job=?", (job,))
    c.execute("INSERT OR IGNORE INTO pjobs(job, at, tries) VALUES(?,?,0)", (job, now))
    return True


def poke():
    try:
        with open(_at("people-wanted"), "w") as f:
            f.write("1")
    except OSError:
        log.warning("couldn't leave a note for the people job")
    _soon.set()


def crew(c, key):
    """{name in small letters: pid} for the cast, and the crew of one title as [{pid, name, job}]"""
    rows = c.execute("SELECT * FROM credits WHERE key=? ORDER BY ord", (key,)).fetchall()
    cast = {}
    for r in rows:
        if r["job"] == "Cast":
            cast.setdefault(r["name"].lower(), r["pid"])
    order = list(filmography.MOST)
    return cast, sorted(({"pid": r["pid"], "name": r["name"], "job": r["job"]} for r in rows if r["job"] != "Cast"), key=lambda x: order.index(x["job"]))


def done_title(c, key):
    return c.execute("SELECT tmdb FROM credited WHERE key=?", (key,)).fetchone()


def find(c, name, key):
    """Which person was clicked: the one in that title. Without a title, only when nobody else has the name."""
    if key:
        r = c.execute("SELECT DISTINCT pid FROM credits WHERE key=? AND name=?", (key, name)).fetchall()
        if r:
            return r[0]["pid"]
    r = c.execute("SELECT DISTINCT pid FROM credits WHERE name=?", (name,)).fetchall()
    return r[0]["pid"] if len(r) == 1 and not key else None


def known(c, pid):
    """Is it someone in this library? Nobody else can be asked about."""
    return c.execute("SELECT name, photo FROM credits WHERE pid=? ORDER BY photo='' LIMIT 1", (pid,)).fetchone()


def saved(c, pid):
    r = c.execute("SELECT data, at FROM people WHERE pid=?", (pid,)).fetchone()
    return (json.loads(r["data"]), r["at"]) if r else (None, 0)


_plain = lambda t: re.sub(r"[^a-z0-9]+", "", (t or "").lower())


def page(c, pid, libs, hide, child):
    """Everything about one person that this viewer may see. child: only what's in the library, and nothing about the rest."""
    roots = json.dumps(libs)
    rows = [dict(r) for r in c.execute("""SELECT t.id, t.key, t.title, t.kind, t.year, t.cinema, t.rating, x.tmdb FROM titles t LEFT JOIN credited x ON x.key=t.key
            WHERE EXISTS(SELECT 1 FROM files WHERE title_id=t.id AND root IN (SELECT value FROM json_each(?)))""", (roots,)) if r["id"] not in hide]
    by = {r["key"]: r for r in rows}
    num = {("m" if r["kind"] == "film" else "t", r["tmdb"]): r for r in rows if r["tmdb"]}
    num |= {("m", int(r["key"][10:])): r for r in rows if re.fullmatch(r"film:tmdb:\d+", r["key"])}
    names = {(r["kind"] == "film", _plain(r["title"]), r["year"]): r for r in rows if not r["tmdb"]}       # series that haven't been looked up yet
    data, at = saved(c, pid)
    mine, missing, side = {}, [], 0
    for r in c.execute("SELECT key, job, role FROM credits WHERE pid=? ORDER BY ord", (pid,)):
        if r["key"] in by:
            m = mine.setdefault(r["key"], {"id": by[r["key"]]["id"], "role": "", "jobs": [], "year": by[r["key"]]["year"], "date": by[r["key"]]["cinema"] or "", "rating": by[r["key"]]["rating"], "side": False})
            if r["job"] == "Cast":
                m["role"] = r["role"]
                m["side"] = bool(filmography.SELF.match(r["role"]))
            else:
                m["jobs"].append(r["job"])
                m["side"] = False
    for i in (data or {}).get("titles", []):
        own = num.get((i["t"], i["id"])) or names.get((i["t"] == "m", _plain(i["title"]), i["year"]))
        if own:
            m = mine.setdefault(own["key"], {"id": own["id"], "role": "", "jobs": [], "year": own["year"], "date": "", "rating": own["rating"], "side": False})
            m.update(role=m["role"] or i["role"], jobs=m["jobs"] or i["jobs"], date=i["date"] or m["date"], side=i["side"])
        elif not child:
            missing.append({k: i[k] for k in ("t", "id", "title", "date", "year", "poster", "rating", "role", "jobs", "side")})
    have = list(mine.values())
    who = known(c, pid)
    out = {"pid": pid, "name": (data or {}).get("name") or (who["name"] if who else ""), "photo": (data or {}).get("photo") or (who["photo"] if who else ""),
           "titles": sorted(have, key=lambda m: m["date"] or str(m["year"] or ""), reverse=True), "missing": missing, "fresh": bool(data) and time.time() - at < FRESH, "known": bool(data),
           "about": {k: data[k] for k in ("bio", "born", "died", "place", "known")} if data else None}
    if not child and data:
        out["total"] = sum(not x["side"] for x in have + missing)
    near = {}
    for r in c.execute("SELECT pid, name, photo, key FROM credits WHERE key IN (SELECT DISTINCT key FROM credits WHERE pid=?) AND pid<>?", (pid, pid)):
        if r["key"] in by:
            near.setdefault(r["pid"], {"pid": r["pid"], "name": r["name"], "photo": r["photo"], "keys": set()})["keys"].add(r["key"])
    out["with"] = [{k: n[k] for k in ("pid", "name", "photo")} | {"n": len(n["keys"])} for n in sorted(near.values(), key=lambda n: (-len(n["keys"]), not n["photo"], n["name"])) if len(n["keys"]) > 1][:14]
    return out


def missing_title(c, pid, t, ident):
    """One title out of that person's list, as it was saved: nothing the browser says about it is believed"""
    data, _ = saved(c, pid)
    return next((i for i in (data or {}).get("titles", []) if i["t"] == t and i["id"] == ident), None)


def title_key(c, t, ident):
    """The library's own kind of number for it: (key, tvdb), or (None, None) while a series hasn't been looked up"""
    if t == "m":
        return f"film:tmdb:{ident}", None
    r = c.execute("SELECT tvdb FROM tvids WHERE tmdb=?", (ident,)).fetchone()
    if not r:
        return None, None
    return (f"show:tvdb:{r['tvdb']}", r["tvdb"]) if r["tvdb"] else (f"show:tmdb:{ident}", None)


GENRES = {28: "Action", 12: "Adventure", 16: "Animation", 35: "Comedy", 80: "Crime", 99: "Documentary", 18: "Drama", 10751: "Family", 14: "Fantasy", 36: "History", 27: "Horror", 10402: "Music", 9648: "Mystery",
          10749: "Romance", 878: "Science Fiction", 10770: "TV Movie", 53: "Thriller", 10752: "War", 37: "Western", 10759: "Action & Adventure", 10762: "Children", 10763: "News", 10764: "Reality",
          10765: "Sci-Fi & Fantasy", 10766: "Soap", 10767: "Talk show", 10768: "War & Politics"}


def genres(ids):
    return [GENRES[i] for i in ids if i in GENRES][:3]


# ---------- whoever asks TMDB: take what's waiting, bring back what it said ----------
def pending(idle=False):
    now = int(time.time())
    with db.conn() as c:
        out = [r["job"] for r in c.execute("SELECT job FROM pjobs WHERE tries<? ORDER BY tries, CASE substr(job,1,1) WHEN 'c' THEN 1 ELSE 0 END, at DESC LIMIT ?", (TRIES, BATCH))]
        if not out and idle:
            out = ["c:" + r["key"] for r in c.execute(f"""SELECT t.key FROM titles t LEFT JOIN credited x ON x.key=t.key WHERE {OWNED} AND (t.key LIKE 'film:tmdb:%' OR t.key LIKE 'show:tvdb:%' OR t.key LIKE 'show:tmdb:%')
                   AND (x.key IS NULL OR x.at<?) AND NOT EXISTS(SELECT 1 FROM pjobs WHERE job='c:'||t.key) ORDER BY x.at IS NOT NULL, x.at, t.added DESC LIMIT ?""", (now - OLD, IDLE))]
        c.execute("DELETE FROM people WHERE at<?", (now - DROP,))
        c.execute("DELETE FROM pjobs WHERE tries>=? AND at<?", (TRIES, now - DAY))
    return out


def done(rows):
    now = int(time.time())
    with db.conn() as c:
        for x in rows:
            job, got = str(x.get("job") or ""), x.get("got")
            if not x.get("ok"):
                c.execute("INSERT INTO pjobs(job, at, tries) VALUES(?,?,1) ON CONFLICT(job) DO UPDATE SET tries=tries+1, at=excluded.at", (job, now))
                continue
            c.execute("DELETE FROM pjobs WHERE job=?", (job,))
            if job[:2] == "c:":
                c.execute("DELETE FROM credits WHERE key=?", (got["key"],))
                c.executemany("INSERT OR IGNORE INTO credits(key, pid, ord, name, job, role, photo) VALUES(?,?,?,?,?,?,?)", [(got["key"], *p) for p in got["people"]])
                c.execute("INSERT OR REPLACE INTO credited VALUES(?,?,?)", (got["key"], got["tmdb"], now))
            elif job[:2] == "p:":
                pid = int(job[2:])
                c.execute("INSERT OR REPLACE INTO people VALUES(?,?,?)", (pid, json.dumps(got or {"pid": pid, "name": "", "photo": "", "bio": "", "born": "", "died": "", "place": "", "known": "", "titles": []}), now))
            elif job[:2] == "s:":
                c.execute("INSERT OR REPLACE INTO tvids VALUES(?,?)", (got["tmdb"], got["tvdb"]))


def once(k, idle=False):
    jobs = pending(idle)
    if jobs:
        get = filmography.client(k)
        for i in range(0, len(jobs), BATCH):
            said = [filmography.work(get, j) for j in jobs[i:i + BATCH]]
            done(said)
            if not any(x["ok"] for x in said):         # TMDB is away: leave the rest for later
                return False
            if idle and pending():                     # someone's waiting: the round through the library can go on afterwards
                break
    return bool(jobs)


def run_forever(stop):
    if arrs.host_jobs():
        return
    while not stop.is_set():
        k = key()
        _state["note"] = _state["note"] if k else ""
        try:
            while k and not stop.is_set() and once(k):
                pass
            if k and once(k, idle=True):
                continue
        except filmography.Refused as e:
            _state["note"] = str(e)
            log.warning("people pages: %s", e)
            _soon.wait(1800)
        except Exception:
            log.exception("people pages")
        _soon.wait(60)
        _soon.clear()


if __name__ == "__main__":                    # the NAS side
    if sys.argv[1:] in (["pending"], ["pending", "idle"]):
        print(json.dumps(pending(len(sys.argv) > 2)))
    elif sys.argv[1:] == ["done"]:
        done(json.load(sys.stdin))
    else:
        sys.exit("pending [idle] or done")
