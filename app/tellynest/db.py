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
CREATE TABLE IF NOT EXISTS resets(hash TEXT PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, expires INTEGER NOT NULL);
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
-- an admin's own choice: this title is (pick 1) or isn't (pick 0) in a seasonal row, whatever the rules say
CREATE TABLE IF NOT EXISTS season_picks(key TEXT NOT NULL, season TEXT NOT NULL, pick INTEGER NOT NULL, PRIMARY KEY(key, season));
-- reviews people here write themselves: 1 to 5 stars and a few words
CREATE TABLE IF NOT EXISTS own_reviews(key TEXT NOT NULL, username TEXT NOT NULL COLLATE NOCASE, stars INTEGER NOT NULL, text TEXT NOT NULL DEFAULT '', at INTEGER NOT NULL, PRIMARY KEY(key, username));
-- each person's own side menu order
CREATE TABLE IF NOT EXISTS menus(username TEXT PRIMARY KEY COLLATE NOCASE, value TEXT NOT NULL);
-- Discover requests, queued for the job on the NAS that hands them to Seerr
CREATE TABLE IF NOT EXISTS requests(key TEXT PRIMARY KEY, kind TEXT NOT NULL, tmdb INTEGER NOT NULL, tvdb INTEGER, title TEXT NOT NULL,
  username TEXT NOT NULL COLLATE NOCASE, state TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', at INTEGER NOT NULL);
-- taken out of Continue watching by hand, until it's played again
CREATE TABLE IF NOT EXISTS cont_off(username TEXT NOT NULL COLLATE NOCASE, key TEXT NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(username, key));
-- 0.66: subtitles moved earlier or later by hand (seconds; more is later), for one file. stamp: which copy of the subtitles it was for
CREATE TABLE IF NOT EXISTS sub_shift(path TEXT NOT NULL, sub TEXT NOT NULL, stamp INTEGER NOT NULL, shift REAL NOT NULL, PRIMARY KEY(path, sub));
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
  UNIQUE(username, channel, title));
-- 0.59: other people on the same recording: one file, on everyone's list. gone = took it off their own list, so a series doesn't put it back
CREATE TABLE IF NOT EXISTS rec_shares(
  rid INTEGER NOT NULL REFERENCES recordings(id) ON DELETE CASCADE, username TEXT NOT NULL COLLATE NOCASE, gone INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(rid, username));
CREATE TABLE IF NOT EXISTS invites(
  id INTEGER PRIMARY KEY, hash TEXT NOT NULL UNIQUE, note TEXT NOT NULL, libs TEXT NOT NULL, live INTEGER NOT NULL,
  streams INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS live_channels(
  id INTEGER PRIMARY KEY, ord INTEGER NOT NULL, num TEXT NOT NULL, name TEXT NOT NULL, grp TEXT NOT NULL, logo TEXT NOT NULL);
-- 0.65: a list per country. live_channels holds every list's channels; live_extra names the ones that aren't in the main list
CREATE TABLE IF NOT EXISTS live_lists(id INTEGER PRIMARY KEY, ord INTEGER NOT NULL, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS live_list_channels(list INTEGER NOT NULL, channel INTEGER NOT NULL, ord INTEGER NOT NULL, num TEXT NOT NULL, PRIMARY KEY(list, channel));
CREATE TABLE IF NOT EXISTS live_extra(channel INTEGER PRIMARY KEY);
CREATE TABLE IF NOT EXISTS live_prog(
  channel INTEGER NOT NULL, start INTEGER NOT NULL, stop INTEGER NOT NULL, title TEXT NOT NULL, sub TEXT NOT NULL, descr TEXT NOT NULL,
  PRIMARY KEY(channel, start));
CREATE TABLE IF NOT EXISTS live_sound(channel INTEGER PRIMARY KEY, tracks TEXT NOT NULL);
-- the picture a channel sent last time: pq or hlg when it's HDR
CREATE TABLE IF NOT EXISTS live_video(channel INTEGER PRIMARY KEY, range TEXT NOT NULL, w INTEGER NOT NULL, h INTEGER NOT NULL, fps REAL NOT NULL);
-- 0.55: sport recordings deleted by the daily job, for Settings > Activity (kept 90 days)
CREATE TABLE IF NOT EXISTS rec_deleted(id INTEGER PRIMARY KEY, rid INTEGER NOT NULL, username TEXT NOT NULL, title TEXT NOT NULL, chname TEXT NOT NULL,
  size INTEGER NOT NULL, recorded INTEGER NOT NULL, at INTEGER NOT NULL, why TEXT NOT NULL);
-- 0.54: small copies of live sport pictures (livepics.py)
CREATE TABLE IF NOT EXISTS live_pics(id TEXT PRIMARY KEY, url TEXT NOT NULL, made INTEGER NOT NULL DEFAULT 0, tries INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS made(
  name TEXT PRIMARY KEY, sheets TEXT, print BLOB, intro TEXT, seen INTEGER NOT NULL DEFAULT 0, tries INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS live_fav(
  username TEXT NOT NULL COLLATE NOCASE, channel INTEGER NOT NULL, PRIMARY KEY(username, channel));
CREATE TABLE IF NOT EXISTS watchlist(
  username TEXT NOT NULL COLLATE NOCASE, key TEXT NOT NULL, added INTEGER NOT NULL, PRIMARY KEY(username, key));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
-- 0.49: what someone asked for (request or watchlist) and is waiting for; done once it's in their library
CREATE TABLE IF NOT EXISTS wants(username TEXT NOT NULL COLLATE NOCASE, key TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', since INTEGER NOT NULL,
  done INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(username, key));
-- 0.49: the bell, top right: "Ready to watch", kept 30 days
CREATE TABLE IF NOT EXISTS notices(id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, key TEXT NOT NULL, title_id INTEGER,
  text TEXT NOT NULL, at INTEGER NOT NULL, seen INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS notices_user ON notices(username, at);
-- 0.76: matches booked by themselves ("Record every match"): each one once, so a cancelled one stays cancelled
CREATE TABLE IF NOT EXISTS live_seen(username TEXT NOT NULL COLLATE NOCASE, channel INTEGER NOT NULL, at INTEGER NOT NULL, PRIMARY KEY(username, channel));
CREATE TABLE IF NOT EXISTS sport_booked(username TEXT NOT NULL COLLATE NOCASE, game TEXT NOT NULL, start INTEGER NOT NULL, PRIMARY KEY(username, game));
-- 0.50: "Something's wrong" reports, and the fixes handed to Radarr/Sonarr on the NAS
CREATE TABLE IF NOT EXISTS reports(id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, who TEXT NOT NULL DEFAULT '', key TEXT NOT NULL, title TEXT NOT NULL,
  root TEXT NOT NULL, path TEXT NOT NULL, size INTEGER NOT NULL, season INTEGER, ep INTEGER, reason TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  state TEXT NOT NULL, reply TEXT NOT NULL DEFAULT '', checked TEXT NOT NULL DEFAULT '', job TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL, updated INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS reports_path ON reports(path, state);
-- 0.52: screen time used per profile per day (seconds), and a parent's extra minutes (until = when the extra half hour ends)
CREATE TABLE IF NOT EXISTS screen_time(username TEXT NOT NULL COLLATE NOCASE, day TEXT NOT NULL, secs REAL NOT NULL DEFAULT 0, extra INTEGER NOT NULL DEFAULT 0,
  until INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(username, day));
-- 0.52: Movie night. The pool is fixed when it's made; a night lasts 24 hours
CREATE TABLE IF NOT EXISTS nights(id TEXT PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, people TEXT NOT NULL, pool TEXT NOT NULL, made INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS night_votes(night TEXT NOT NULL, username TEXT NOT NULL COLLATE NOCASE, title_id INTEGER NOT NULL, yes INTEGER NOT NULL,
  PRIMARY KEY(night, username, title_id));
CREATE TABLE IF NOT EXISTS fixjobs(id INTEGER PRIMARY KEY, path TEXT NOT NULL, root TEXT NOT NULL, key TEXT NOT NULL, season INTEGER, ep INTEGER,
  what TEXT NOT NULL, state TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', at INTEGER NOT NULL);
-- 0.69: subtitles people asked for (before: what was there, while it's being done), what a file had first, and the ones turned down for it
CREATE TABLE IF NOT EXISTS subjobs(id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, who TEXT NOT NULL, title TEXT NOT NULL, path TEXT NOT NULL, root TEXT NOT NULL,
  season INTEGER, what TEXT NOT NULL, sub TEXT NOT NULL, lang TEXT NOT NULL, state TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', name TEXT NOT NULL DEFAULT '',
  changed INTEGER NOT NULL DEFAULT 0, before TEXT NOT NULL DEFAULT '', created INTEGER NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS subold(path TEXT PRIMARY KEY, files TEXT NOT NULL, shift TEXT NOT NULL, now TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS subtried(path TEXT NOT NULL, mark TEXT NOT NULL, PRIMARY KEY(path, mark));
-- 0.70: people pages: who made each title here (by TMDB's number for the person), a person's whole list, TheTVDB's numbers for series, and what's waiting to be asked
CREATE TABLE IF NOT EXISTS credits(key TEXT NOT NULL, pid INTEGER NOT NULL, ord INTEGER NOT NULL, name TEXT NOT NULL COLLATE NOCASE, job TEXT NOT NULL, role TEXT NOT NULL, photo TEXT NOT NULL,
  PRIMARY KEY(key, pid, job));
CREATE INDEX IF NOT EXISTS credits_pid ON credits(pid);
CREATE INDEX IF NOT EXISTS credits_name ON credits(name);
CREATE TABLE IF NOT EXISTS film_credits(name TEXT PRIMARY KEY, parts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS credited(key TEXT PRIMARY KEY, tmdb INTEGER NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS people(pid INTEGER PRIMARY KEY, data TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS tvids(tmdb INTEGER PRIMARY KEY, tvdb INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pjobs(job TEXT PRIMARY KEY, at INTEGER NOT NULL, tries INTEGER NOT NULL);
-- 0.76: titles opened from Discover's search (ref: TMDB's number, m123 or t123), and what was picked with a request
CREATE TABLE IF NOT EXISTS opened(ref TEXT PRIMARY KEY, key TEXT NOT NULL, data TEXT NOT NULL, at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS asks(key TEXT PRIMARY KEY, lib TEXT NOT NULL, profile INTEGER NOT NULL, seasons TEXT NOT NULL, more INTEGER NOT NULL, at INTEGER NOT NULL);
-- 0.76: what people who aren't an admin asked for (petitions.py). here: it was in their library already, told: when they heard how it ended
CREATE TABLE IF NOT EXISTS petitions(id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, home TEXT NOT NULL COLLATE NOCASE, key TEXT NOT NULL, kind TEXT NOT NULL, tmdb INTEGER NOT NULL, tvdb INTEGER,
  title TEXT NOT NULL, lib TEXT NOT NULL, seasons TEXT NOT NULL DEFAULT '[]', more INTEGER NOT NULL DEFAULT 0, here INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
  at INTEGER NOT NULL, decided INTEGER NOT NULL DEFAULT 0, told INTEGER NOT NULL DEFAULT 0);
CREATE UNIQUE INDEX IF NOT EXISTS petitions_once ON petitions(username, key) WHERE state='waiting';
-- 0.70: Pack for a trip: files made to take along (est: bytes it should take, until: when it's deleted)
CREATE TABLE IF NOT EXISTS packed(id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL COLLATE NOCASE, key TEXT NOT NULL, title TEXT NOT NULL, season INTEGER, ep INTEGER, ep_end INTEGER,
  path TEXT NOT NULL, quality TEXT NOT NULL, langs TEXT NOT NULL, state TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', est INTEGER NOT NULL, size INTEGER NOT NULL DEFAULT 0,
  dur REAL NOT NULL DEFAULT 0, at INTEGER NOT NULL, until INTEGER NOT NULL DEFAULT 0);
-- a person's own lists of titles, by key so they last through a rescan
CREATE TABLE IF NOT EXISTS lists(id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, name TEXT NOT NULL, keys TEXT NOT NULL DEFAULT '[]', created INTEGER NOT NULL);
-- what was played, by whom, on what: for Settings > Activity. One row per sitting, kept 90 days
CREATE TABLE IF NOT EXISTS plays(at INTEGER NOT NULL, last INTEGER NOT NULL, username TEXT NOT NULL, what TEXT NOT NULL, title_id INTEGER, season INTEGER, ep INTEGER,
  live INTEGER NOT NULL DEFAULT 0, device TEXT NOT NULL DEFAULT '', mode TEXT NOT NULL DEFAULT '', height INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS plays_at ON plays(at);
"""

# added in 0.3: what each person may open
TITLE_COLUMNS = (("cinema", "TEXT"), ("home", "TEXT"),         # dates as YYYY-MM-DD, for "Coming soon"
                 ("collection", "TEXT"))                       # film series, or the channel a show comes from
USER_COLUMNS = (("libs", "TEXT NOT NULL DEFAULT 'movies,movie4k,tv,tv4k'"), ("live", "INTEGER NOT NULL DEFAULT 1"),
                ("streams", "INTEGER NOT NULL DEFAULT 2"), ("record", "INTEGER NOT NULL DEFAULT 0"))
TWOSTEP = (("totp", "TEXT NOT NULL DEFAULT ''"), ("totp_codes", "TEXT NOT NULL DEFAULT '[]'"), ("totp_step", "INTEGER NOT NULL DEFAULT 0"))   # two-step sign-in from away
PICTURE = (("picture", "TEXT NOT NULL DEFAULT ''"),)
AWAY = (("away", "INTEGER NOT NULL DEFAULT 1"),)              # 0.63: may this account be used away from home
ASKING = (("asking", "TEXT NOT NULL DEFAULT 'ask'"), ("ask_most", "INTEGER NOT NULL DEFAULT 5"))         # 0.76: may this account ask for films and series: no, ask, yes; how many a week, 0 = no limit
EMAIL = (("email", "TEXT NOT NULL DEFAULT ''"),)                 # 0.76: where a forgotten password goes
SPORT = (("sport_gb", "INTEGER NOT NULL DEFAULT 100"),)         # 0.58: the size of each account's sports folder in GB, 0 = no limit
SCREEN = (("st_weekday", "INTEGER"), ("st_weekend", "INTEGER"), ("bed_from", "TEXT NOT NULL DEFAULT ''"), ("bed_to", "TEXT NOT NULL DEFAULT ''"))   # 0.52: minutes a day, bedtime HH:MM          # a small JPEG, as base64 so it fits in a backup
LANGUAGE_COLUMNS = (("audio", "TEXT NOT NULL DEFAULT 'eng'"), ("subs", "TEXT NOT NULL DEFAULT 'off'"), ("sublang", "TEXT NOT NULL DEFAULT 'eng'"))
# profiles inside an account: parent is the account it belongs to (none for a real account), maxage the age limit (none = no limit),
# unrated = also shows titles with no age rating, pin = a salted hash of the 4-digit PIN (on any profile, the account's own too)
PROFILE_COLUMNS = (("plex", "INTEGER"), ("plex_at", "INTEGER NOT NULL DEFAULT 0"), ("plex_off", "INTEGER NOT NULL DEFAULT 0"), ("plex_ask", "INTEGER NOT NULL DEFAULT 0"),      # 0.70.2: they don't want the nightly one; when they asked to be linked
                  # the Plex user whose history it follows, and when it last did
                   ("parent", "TEXT"), ("display", "TEXT NOT NULL DEFAULT ''"), ("maxage", "INTEGER"), ("unrated", "INTEGER NOT NULL DEFAULT 0"), ("pin", "TEXT NOT NULL DEFAULT ''"))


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
        fresh = not c.execute("SELECT 1 FROM sqlite_master WHERE name='live_seen'").fetchone()
        c.executescript(SCHEMA)
        if fresh:                # 0.76: "Recently watched channels" starts with what Activity knows, without the ones only flicked past
            c.execute("INSERT OR IGNORE INTO live_seen SELECT username, ep, MAX(last) FROM plays WHERE live=1 AND ep IS NOT NULL AND last-at>=120 GROUP BY username, ep")
        if "UNIQUE(channel, title)" in c.execute("SELECT sql FROM sqlite_master WHERE name='rec_rules'").fetchone()[0]:       # before 0.59 only one person could follow a series
            c.execute("BEGIN IMMEDIATE")
            c.execute("""CREATE TABLE rec_rules_new(id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, channel INTEGER NOT NULL, chname TEXT NOT NULL, title TEXT NOT NULL,
                         UNIQUE(username, channel, title))""")
            c.execute("INSERT INTO rec_rules_new SELECT id, username, channel, chname, title FROM rec_rules")
            c.execute("DROP TABLE rec_rules")
            c.execute("ALTER TABLE rec_rules_new RENAME TO rec_rules")
            c.commit()
        for table, columns in (("users", USER_COLUMNS + LANGUAGE_COLUMNS + PICTURE + PROFILE_COLUMNS + TWOSTEP + SCREEN + SPORT + AWAY + ASKING + EMAIL), ("invites", USER_COLUMNS[-1:] + (("plex", "INTEGER"),)),       # whose Plex history comes with it
                               ("made", (("tail", "BLOB"), ("tail_at", "REAL NOT NULL DEFAULT 0"), ("credits", "TEXT"), ("tail_seen", "INTEGER NOT NULL DEFAULT 0"))), ("titles", TITLE_COLUMNS),
                               ("notices", (("link", "TEXT NOT NULL DEFAULT ''"),)),            # 0.76: where a notice leads, when that isn't a title
                               ("sessions", (("name", "TEXT NOT NULL DEFAULT ''"), ("created", "INTEGER NOT NULL DEFAULT 0"),     # a name = a TV
                                             ("device", "TEXT NOT NULL DEFAULT ''"), ("seen", "INTEGER NOT NULL DEFAULT 0"),
                                             ("home", "TEXT NOT NULL DEFAULT ''"),             # the account signed in; username is the profile in use
                                             ("label", "TEXT NOT NULL DEFAULT ''"), ("outside", "INTEGER NOT NULL DEFAULT 0"),       # 0.70.1, Connected Devices: the owner's own name for it, last used away from home
                                             ("watched", "TEXT NOT NULL DEFAULT ''"), ("watched_at", "INTEGER NOT NULL DEFAULT 0"))),
                               ("recordings", (("sport", "INTEGER NOT NULL DEFAULT 0"), ("kept", "INTEGER NOT NULL DEFAULT 0"), ("warned", "INTEGER NOT NULL DEFAULT 0"),
                                               ("kept_by", "TEXT NOT NULL DEFAULT '[]'"), ("pic", "INTEGER NOT NULL DEFAULT 0"))),   # 0.55, 0.59: who pressed Keep
                               ("live_pics", (("wide", "INTEGER NOT NULL DEFAULT 0"),)),            # 0.60: a big copy, for the top of the Sports page
                               ("live_prog", (("icon", "TEXT NOT NULL DEFAULT ''"), ("cat", "TEXT NOT NULL DEFAULT ''"))),        # 0.54: the guide's picture and categories
                               ("details", (("latest", "TEXT NOT NULL DEFAULT '[]'"), ("scores", "TEXT NOT NULL DEFAULT '{}'"), ("words", "TEXT NOT NULL DEFAULT '[]'")))):
            have = {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}
            for name, kind in columns:
                if name not in have:
                    c.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
        # before 0.23 a browser's key was saved as it was
        c.executemany("UPDATE sessions SET token=? WHERE token=?", [("s:" + hashlib.sha256(r["token"].encode()).hexdigest(), r["token"])
                                                                    for r in c.execute("SELECT token FROM sessions WHERE token NOT LIKE '%:%'").fetchall()])
