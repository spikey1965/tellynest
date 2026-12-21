"""SQLite storage (WAL). One short connection per unit of work."""
import hashlib
import os
import sqlite3
from contextlib import contextmanager

DATA = os.environ.get("TELLYNEST_DATA", "/config")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  username TEXT PRIMARY KEY COLLATE NOCASE, salt TEXT NOT NULL, hash TEXT NOT NULL, iterations INTEGER NOT NULL,
  role TEXT NOT NULL DEFAULT 'viewer', created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, username TEXT NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS login_fail(ip TEXT PRIMARY KEY, count INTEGER NOT NULL, until INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS titles(
  id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, kind TEXT NOT NULL, title TEXT NOT NULL, year INTEGER,
  overview TEXT NOT NULL DEFAULT '', genres TEXT NOT NULL DEFAULT '[]', rating REAL, cert TEXT NOT NULL DEFAULT '',
  runtime INTEGER, added INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS files(
  id INTEGER PRIMARY KEY, title_id INTEGER NOT NULL REFERENCES titles(id), root TEXT NOT NULL, path TEXT NOT NULL UNIQUE,
  size INTEGER NOT NULL, mtime INTEGER NOT NULL, season INTEGER, ep INTEGER, ep_end INTEGER, label TEXT NOT NULL DEFAULT '',
  uhd INTEGER NOT NULL DEFAULT 0, ep_title TEXT NOT NULL DEFAULT '', probe TEXT);
CREATE INDEX IF NOT EXISTS files_title ON files(title_id, season, ep);
CREATE TABLE IF NOT EXISTS episodes(
  key TEXT NOT NULL, season INTEGER NOT NULL, ep INTEGER NOT NULL, title TEXT NOT NULL DEFAULT '',
  overview TEXT NOT NULL DEFAULT '', PRIMARY KEY(key, season, ep));
CREATE TABLE IF NOT EXISTS people_in(
  key TEXT NOT NULL, ord INTEGER NOT NULL, name TEXT NOT NULL COLLATE NOCASE, role TEXT NOT NULL, photo TEXT NOT NULL, PRIMARY KEY(key, ord));
CREATE INDEX IF NOT EXISTS people_name ON people_in(name);
CREATE TABLE IF NOT EXISTS details(key TEXT PRIMARY KEY, directors TEXT NOT NULL, reviews TEXT NOT NULL, similar TEXT NOT NULL);
-- reviews people here write themselves: 1 to 5 stars and a few words
CREATE TABLE IF NOT EXISTS own_reviews(key TEXT NOT NULL, username TEXT NOT NULL COLLATE NOCASE, stars INTEGER NOT NULL, text TEXT NOT NULL DEFAULT '', at INTEGER NOT NULL, PRIMARY KEY(key, username));
-- each person's own side menu order
CREATE TABLE IF NOT EXISTS menus(username TEXT PRIMARY KEY COLLATE NOCASE, value TEXT NOT NULL);
-- Discover requests, queued for the job on the NAS that hands them to Seerr
CREATE TABLE IF NOT EXISTS requests(key TEXT PRIMARY KEY, kind TEXT NOT NULL, tmdb INTEGER NOT NULL, tvdb INTEGER, title TEXT NOT NULL,
  username TEXT NOT NULL COLLATE NOCASE, state TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', at INTEGER NOT NULL);
-- taken out of Continue watching by hand, until it's played again
CREATE TABLE IF NOT EXISTS cont_off(username TEXT NOT NULL COLLATE NOCASE, key TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(username, key));
CREATE TABLE IF NOT EXISTS progress(
  username TEXT NOT NULL COLLATE NOCASE, key TEXT NOT NULL, season INTEGER NOT NULL DEFAULT 0, ep INTEGER NOT NULL DEFAULT 0,
  pos REAL NOT NULL, dur REAL NOT NULL, done INTEGER NOT NULL DEFAULT 0, updated INTEGER NOT NULL,
  PRIMARY KEY(username, key, season, ep));
CREATE TABLE IF NOT EXISTS recordings(
  id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, channel INTEGER NOT NULL, chname TEXT NOT NULL, title TEXT NOT NULL,
  sub TEXT NOT NULL, descr TEXT NOT NULL, start INTEGER NOT NULL, stop INTEGER NOT NULL, status TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
  path TEXT NOT NULL DEFAULT '', size INTEGER NOT NULL DEFAULT 0, dur REAL NOT NULL DEFAULT 0, began INTEGER NOT NULL DEFAULT 0,
  UNIQUE(channel, start));
CREATE TABLE IF NOT EXISTS rec_rules(
  id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, channel INTEGER NOT NULL, chname TEXT NOT NULL, title TEXT NOT NULL,
  UNIQUE(channel, title));
CREATE TABLE IF NOT EXISTS invites(
  id INTEGER PRIMARY KEY, hash TEXT NOT NULL UNIQUE, note TEXT NOT NULL, libs TEXT NOT NULL, live INTEGER NOT NULL,
  streams INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS live_channels(
  id INTEGER PRIMARY KEY, ord INTEGER NOT NULL, num TEXT NOT NULL, name TEXT NOT NULL, grp TEXT NOT NULL, logo TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS live_prog(
  channel INTEGER NOT NULL, start INTEGER NOT NULL, stop INTEGER NOT NULL, title TEXT NOT NULL, sub TEXT NOT NULL, descr TEXT NOT NULL,
  PRIMARY KEY(channel, start));
CREATE TABLE IF NOT EXISTS live_sound(channel INTEGER PRIMARY KEY, tracks TEXT NOT NULL);
-- the picture a channel sent last time: pq or hlg when it's HDR
CREATE TABLE IF NOT EXISTS live_video(channel INTEGER PRIMARY KEY, range TEXT NOT NULL, w INTEGER NOT NULL, h INTEGER NOT NULL, fps REAL NOT NULL);
CREATE TABLE IF NOT EXISTS made(
  name TEXT PRIMARY KEY, sheets TEXT, print BLOB, intro TEXT, seen INTEGER NOT NULL DEFAULT 0, tries INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS live_fav(
  username TEXT NOT NULL COLLATE NOCASE, channel INTEGER NOT NULL, PRIMARY KEY(username, channel));
CREATE TABLE IF NOT EXISTS watchlist(
  username TEXT NOT NULL COLLATE NOCASE, key TEXT NOT NULL, added INTEGER NOT NULL, PRIMARY KEY(username, key));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

# added in 0.3: what each person may open
TITLE_COLUMNS = (("cinema", "TEXT"), ("home", "TEXT"),         # dates as YYYY-MM-DD, for "Coming soon"
                 ("collection", "TEXT"))                       # film series, or the channel a show comes from
USER_COLUMNS = (("libs", "TEXT NOT NULL DEFAULT 'movies,movie4k,tv,tv4k'"), ("live", "INTEGER NOT NULL DEFAULT 1"),
                ("streams", "INTEGER NOT NULL DEFAULT 2"), ("record", "INTEGER NOT NULL DEFAULT 0"))
PICTURE = (("picture", "TEXT NOT NULL DEFAULT ''"),)          # a small JPEG, as base64 so it fits in a backup
LANGUAGE_COLUMNS = (("audio", "TEXT NOT NULL DEFAULT 'eng'"), ("subs", "TEXT NOT NULL DEFAULT 'off'"), ("sublang", "TEXT NOT NULL DEFAULT 'eng'"))


@contextmanager
def conn():
    c = sqlite3.connect(os.path.join(DATA, "player.db"), timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        with c:
            yield c
    finally:
        c.close()


def init():
    with conn() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        for table, columns in (("users", USER_COLUMNS + LANGUAGE_COLUMNS + PICTURE), ("invites", USER_COLUMNS[-1:] + (("plex", "INTEGER"),)),       # whose Plex history comes with it
                               ("made", (("tail", "BLOB"), ("tail_at", "REAL NOT NULL DEFAULT 0"), ("credits", "TEXT"), ("tail_seen", "INTEGER NOT NULL DEFAULT 0"))), ("titles", TITLE_COLUMNS),
                               ("sessions", (("name", "TEXT NOT NULL DEFAULT ''"), ("created", "INTEGER NOT NULL DEFAULT 0"),     # a name = a TV
                                             ("device", "TEXT NOT NULL DEFAULT ''"), ("seen", "INTEGER NOT NULL DEFAULT 0"))),
                               ("details", (("latest", "TEXT NOT NULL DEFAULT '[]'"), ("scores", "TEXT NOT NULL DEFAULT '{}'")))):
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for name, kind in columns:
                if name not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
        # before 0.23 a browser's key was saved as it was
        c.executemany("UPDATE sessions SET token=? WHERE token=?", [("s:" + hashlib.sha256(r["token"].encode()).hexdigest(), r["token"])
                                                                    for r in c.execute("SELECT token FROM sessions WHERE token NOT LIKE '%:%'").fetchall()])
