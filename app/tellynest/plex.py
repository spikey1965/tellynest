"""Brings over what people have watched in Plex. Reads a copy of Plex's database, so Plex itself is never touched.

Both name the same files, so a film or episode is matched by its folder and file name."""
import glob
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
from contextlib import contextmanager

from . import db, library

log = logging.getLogger("tellynest.plex")
DIR = os.environ.get("TELLYNEST_PLEX", "/plex")
NAME = "com.plexapp.plugins.library.db"
KEEP = 600                      # seconds the answer is remembered
_lock = threading.Lock()
_got = {"at": 0, "people": None, "made": 0}


def available():
    return os.path.isfile(os.path.join(DIR, NAME))


def _try_copy(to):
    """Copy the live database with its newest changes. False when Plex was tidying it up meanwhile."""
    src = os.path.join(DIR, NAME)
    stat = lambda: (lambda s: (s.st_mtime_ns, s.st_size))(os.stat(src))
    before = stat()
    shutil.copyfile(src, to)
    if os.path.exists(src + "-wal"):
        shutil.copyfile(src + "-wal", to + "-wal")
    if stat() != before:
        return False
    c = sqlite3.connect(to)
    try:
        # only what's read here: Plex has its own sorting rules, which make a check of everything fail
        c.execute("SELECT SUM(LENGTH(guid) + metadata_type + COALESCE(duration, 0)) FROM metadata_items").fetchone()
        return all(c.execute(f"PRAGMA quick_check({t})").fetchone()[0] == "ok" for t in ("accounts", "metadata_item_settings", "media_items", "media_parts"))
    except sqlite3.DatabaseError:
        return False
    finally:
        c.close()


@contextmanager
def _open():
    """(connection, when it's from)"""
    tmp = os.path.join(db.DATA, "plex-copy")
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, mode=0o700)
    try:
        path, made = os.path.join(tmp, "plex.db"), int(time.time())
        for _ in range(3):
            for f in glob.glob(path + "*"):
                os.unlink(f)
            if _try_copy(path):
                break
        else:                       # Plex keeps a finished copy every few days
            old = sorted(x for x in glob.glob(os.path.join(DIR, NAME + "-20*")) if re.search(r"db-\d{4}-\d\d-\d\d$", x))
            if not old:
                raise ValueError("Plex is busy. Try again in a few minutes.")
            for f in glob.glob(path + "*"):
                os.unlink(f)
            shutil.copyfile(old[-1], path)
            made = int(os.stat(old[-1]).st_mtime)
        c = sqlite3.connect(path)
        try:
            yield c, made
        finally:
            c.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def where(path):
    """[(title key, season, episode)] for a file, named the way the library does it"""
    parts = os.path.relpath(path, library.MEDIA).split(os.sep)
    root = {library.folder(r): r for r, _ in library.ROOTS}.get(parts[0])
    kind = dict(library.ROOTS).get(root)
    if not kind or len(parts) < 3 or library.is_extra(os.sep.join(parts[2:])):
        return []
    key = library.parse_folder(parts[1], kind)[0]
    if kind == "film":
        return [(key, 0, 0)]
    e = library.parse_episode(parts[-1])
    return [(key, e[0], n) for n in range(e[1], e[2] + 1)] if e else []


def people():
    """{Plex's number: {name, seen: {(key, season, ep): (pos, dur, done, when)}}} for everyone who has watched something we have"""
    with _lock:
        if _got["people"] is not None and time.time() - _got["at"] < KEEP:
            return _got["people"]
        if not available():
            raise ValueError("Plex's data isn't connected to Tellynest.")
        with db.conn() as c:
            mine = {r["key"] for r in c.execute("SELECT key FROM titles")}
        out, now = {}, int(time.time())
        with _open() as (c, made):
            names = dict(c.execute("SELECT id, name FROM accounts WHERE name<>''"))
            for who, count, offset, when, path, ms in c.execute(
                    """SELECT s.account_id, s.view_count, s.view_offset, s.last_viewed_at, p.file, COALESCE(p.duration, e.duration)
                       FROM metadata_item_settings s JOIN metadata_items e ON e.guid=s.guid AND e.metadata_type IN (1, 4)
                       JOIN media_items i ON i.metadata_item_id=e.id JOIN media_parts p ON p.media_item_id=i.id
                       WHERE s.view_count>0 OR s.view_offset>0"""):
                if who not in names or not path:
                    continue
                pos, dur, when = (offset or 0) / 1000, (ms or 0) / 1000, min(int(when or 1), now)
                # part way through something seen before only counts while it's recent
                part = 30 <= pos < dur * .93 and (not count or when > now - 90 * 86400)
                if not part and not count and pos < max(dur * .93, 30):
                    continue
                row = (pos, dur, 0, when) if part else (0, dur or 1, 1, when)
                for spot in where(path):
                    if spot[0] in mine:
                        seen = out.setdefault(who, {"name": names[who], "seen": {}})["seen"]
                        seen[spot] = max(row, seen.get(spot, row), key=lambda x: (x[3], x[2]))
        _got.update(at=time.time(), people=out, made=made)
        return out


def listing():
    p = people()
    return {"people": sorted(({"id": k, "name": v["name"], "watched": sum(x[2] for x in v["seen"].values()), "part": sum(not x[2] for x in v["seen"].values())} for k, v in p.items()),
                             key=lambda x: -x["watched"]), "made": _got["made"]}


def bring(username, who, found=None, since=0):
    """Bring a Plex user's history into an account or profile. For each film or episode the newer of the two wins, so something
    finished in Plex after starting it here is marked as watched, and the other way round nothing is undone. since: only what Plex
    did after the last catch-up, so something marked unwatched here (which removes it) doesn't come back from old Plex history. Returns how many changed."""
    p = (found if found is not None else people()).get(who)
    if not p:
        raise ValueError("That Plex user has nothing to bring over.")
    with db.conn() as c:
        u = c.execute("SELECT username FROM users WHERE username=?", (username,)).fetchone()
        if not u:
            raise ValueError("That account doesn't exist.")
        before = c.total_changes
        c.executemany("""INSERT INTO progress VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(username, key, season, ep) DO UPDATE SET
                         pos=excluded.pos, dur=excluded.dur, done=excluded.done, updated=excluded.updated WHERE excluded.updated>progress.updated""",
                      [(u["username"], *spot, *row) for spot, row in p["seen"].items() if row[3] > since])
        n = c.total_changes - before
        c.execute("UPDATE users SET plex_at=? WHERE username=?", (int(time.time()), u["username"]))
        return n


def link(username, who):
    """Which Plex user an account or profile follows. None stops it."""
    with db.conn() as c:
        if not c.execute("UPDATE users SET plex_at=CASE WHEN plex IS ? THEN plex_at ELSE 0 END, plex=? WHERE username=?", (who, who, username)).rowcount:
            raise ValueError("That account doesn't exist.")
        asked = c.execute("SELECT username, plex_ask FROM users WHERE username=?", (username,)).fetchone()
        if who is not None and asked["plex_ask"]:           # what they asked for: tell them, and tidy the admins' bells
            c.execute("UPDATE users SET plex_ask=0 WHERE username=?", (username,))
            c.execute("DELETE FROM notices WHERE key=?", ("plexask:" + asked["username"],))
            c.execute("INSERT INTO notices(username, key, title_id, text, at, seen) VALUES(?,'plexlinked',NULL,'Your Plex history has been brought over.',?,0)", (asked["username"], int(time.time())))


def ask(username, on):
    """Someone would like their Plex history. An admin says which Plex user they are, so nobody can pick someone else's"""
    with db.conn() as c:
        u = c.execute("SELECT username, parent, display FROM users WHERE username=?", (username,)).fetchone()
        c.execute("UPDATE users SET plex_ask=? WHERE username=?", (int(time.time()) if on else 0, username))
        c.execute("DELETE FROM notices WHERE key=?", ("plexask:" + u["username"],))
        if on:
            name = f"{u['parent']} › {u['display']}" if u["parent"] else u["username"]
            c.executemany("INSERT INTO notices(username, key, title_id, text, at, seen) VALUES(?,?,NULL,?,?,0)",
                          [(a["username"], "plexask:" + u["username"], f"{name} would like their Plex history. Choose who they are in Settings > Users & sharing.", int(time.time()))
                           for a in c.execute("SELECT username FROM users WHERE role='admin' AND parent IS NULL").fetchall()])


def credits():
    """{(folder, file name): [[start, stop], ...]} in seconds: where Plex found a film's credits. More than one when there's a scene in between."""
    out = {}
    with _lock, _open() as (c, _):
        for path, start, stop in c.execute("""SELECT mp.file, g.time_offset, g.end_time_offset FROM taggings g JOIN tags t ON t.id=g.tag_id AND t.tag_type=12
                JOIN metadata_items m ON m.id=g.metadata_item_id AND m.metadata_type=1 JOIN media_items mi ON mi.metadata_item_id=m.id JOIN media_parts mp ON mp.media_item_id=mi.id
                WHERE g.text='credits' AND g.time_offset IS NOT NULL AND g.end_time_offset > g.time_offset
                AND (SELECT COUNT(*) FROM media_items x WHERE x.metadata_item_id=m.id)=1 ORDER BY g.time_offset"""):       # with two versions of a film, it doesn't say which one it means
            out.setdefault(tuple(path.replace("\\", "/").split("/")[-2:]), []).append([start / 1000, stop / 1000])
    return out


def keep_credits():
    """Note the credits of the films in the library. Returns how many are known."""
    from . import previews
    found = credits()
    with db.conn() as c:
        films = [dict(r) for r in c.execute("SELECT f.path, f.size, f.mtime FROM files f JOIN titles t ON t.id=f.title_id WHERE t.kind='film' AND f.root NOT LIKE '%:%'")]
        rows = [(previews.name(f), json.dumps(found[k])) for f in films if (k := tuple(f["path"].split("/")[-2:])) in found]
        if rows:                        # nothing at all: more likely a change in Plex than every film gone
            c.execute("DELETE FROM film_credits")
            c.executemany("INSERT OR REPLACE INTO film_credits VALUES(?,?)", rows)
    return len(rows)


def nightly(username, on):
    with db.conn() as c:
        c.execute("UPDATE users SET plex_off=? WHERE username=?", (int(not on), username))


def sync_all():
    """Everyone linked to a Plex user who hasn't switched it off for themselves, with one read of Plex's data. Returns {username: changed}."""
    with db.conn() as c:
        linked = [(r["username"], r["plex"], r["plex_at"]) for r in c.execute("SELECT username, plex, plex_at FROM users WHERE plex IS NOT NULL AND plex_off=0")]
    if not linked or not available():
        return {}
    found, out = people(), {}
    for username, who, at in linked:
        try:
            out[username] = bring(username, who, found, at)
        except ValueError:
            out[username] = 0           # nothing in Plex for them yet
    return out


def run_forever(stopped):
    """Every night at 04:00, after the 03:00 backup, while it's switched on in Settings"""
    from . import settings
    last = looked = None
    while not stopped.wait(300):
        try:                            # 0.75.6: once after a start, then every morning when Plex has done its own work of the night
            today = time.strftime("%Y-%m-%d")
            if looked != today and (looked is None or time.localtime().tm_hour >= 6) and available():
                looked = today
                log.info("credits of %d films known from Plex", keep_credits())
        except Exception as e:
            log.warning("film credits from Plex: %s", e if isinstance(e, ValueError) else type(e).__name__)
        try:
            today = time.strftime("%Y-%m-%d")
            if time.localtime().tm_hour == 4 and last != today and settings.get("plex_sync"):
                last = today
                done = sync_all()
                log.info("nightly Plex sync: %d linked, %d changed", len(done), sum(done.values()))
        except Exception:
            log.exception("nightly Plex sync")


def bring_later(username, who):
    def go():
        try:
            log.info("%s: %s brought over from Plex", username, bring(username, who))
        except Exception as e:
            log.warning("Plex history for %s: %s", username, e if isinstance(e, ValueError) else type(e).__name__)
    threading.Thread(target=go, daemon=True).start()
