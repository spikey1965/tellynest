"""0.64: bring a Tunerkit set-up into Tellynest, from the backup file Tunerkit makes (Settings > Backups).

The file is somebody's upload, so it's only ever read: opened read-only, by column name, never attached to the tuner's own file. It holds
the provider logins, so it's kept private and thrown away when it has been used, replaced or an hour old.

What comes over: sources, channels with their numbers, names, groups and backup streams, the guides and their listings, the line-ups (0.65: all
of them, so other countries' lists come too; the one picked is the main one), and how streams are read. What doesn't: accounts, films and series, recordings, and Plex and notification keys.

It replaces the tuner's channels. The old ones are kept beside tuner.db first, so it can be undone once."""
import json
import os
import re
import secrets
import shutil
import sqlite3
import time

from . import addon, catalog, config, db
from .proxy import manager

MAX_FILE = 3 * 10**9
KEEP = 3600                         # an upload nobody used
TABLES = ("sources", "streams", "epg_sources", "epg_channels", "programmes", "channels", "channel_streams")          # parents first
LINEUP = ("profile_groups", "profile_hidden")
NEED = {"sources": {"id", "name", "kind", "url"}, "streams": {"id", "source_id", "ext_id", "name", "url"}, "channels": {"id", "name", "number", "enabled"},
        "channel_streams": {"channel_id", "stream_id", "priority"}, "epg_sources": {"id", "name", "url"}, "epg_channels": {"source_id", "xml_id"},
        "programmes": {"source_id", "xml_id", "start", "stop", "title"}, "profiles": {"id", "name"}, "settings": {"key", "value"}}
OURS = ("tellynest_profile", "lineups_off")
SETTINGS = ("auto_merge", "cfg.EPG_DAYS", "cfg.EPG_DEFAULT_TZ", "cfg.FIRST_BYTE_TIMEOUT", "cfg.LINGER", "cfg.USER_AGENT")
TOKEN = re.compile(r"[a-f0-9]{32}")
_busy = {"on": False}


def _dir():
    d = config.DATA / "tmp"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _undo_files():
    return config.DATA / "tuner.db.before-import", config.DATA / "tuner.db.before-import.json"


def tidy(every=False):
    for p in _dir().glob("import-*.db"):
        try:
            if every or time.time() - p.stat().st_mtime > KEEP:
                p.unlink()
        except OSError:
            pass


def new_file():
    """(token, path) for an upload. One at a time: an earlier one goes."""
    tidy(every=True)
    token = secrets.token_hex(16)
    return token, _dir() / f"import-{token}.db"


def room_for(size):
    if shutil.disk_usage(config.DATA).free < size * 3 + 500_000_000:              # the upload, the copy to go back to, and the new channels
        raise ValueError("There isn't enough free space on the server for that.")


def _open(path):
    c = sqlite3.connect(f"file:{path}?mode=ro&immutable=1", uri=True)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA trusted_schema=OFF")
    return c


def _cols(c, table):
    return [r["name"] for r in c.execute(f"PRAGMA table_info({table})")]


def _path(token):
    p = _dir() / f"import-{token}.db"
    if not TOKEN.fullmatch(token or "") or not p.is_file():
        raise ValueError("That file has gone. Choose it again.")
    return p


def _check(path):
    """An open, checked file, or ValueError"""
    try:
        with open(path, "rb") as f:
            if f.read(16) != b"SQLite format 3\0":
                raise ValueError("That isn't a Tunerkit backup. In Tunerkit, go to Settings, Backups, and download the .db file.")
        s = _open(path)
    except (OSError, sqlite3.Error):
        raise ValueError("That file couldn't be read.") from None
    try:
        real = {r["name"] for r in s.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t, cols in NEED.items():
            if t not in real or not cols <= set(_cols(s, t)):
                raise ValueError("That isn't a Tunerkit backup. In Tunerkit, go to Settings, Backups, and download the .db file.")
        if s.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
            raise ValueError("That backup is damaged. Make a new one in Tunerkit and try again.")
        return s
    except sqlite3.Error:
        s.close()
        raise ValueError("That backup is damaged. Make a new one in Tunerkit and try again.") from None
    except ValueError:
        s.close()
        raise


def _lineups(s):
    """The line-ups (Tunerkit's outputs) in the file, with how many channels each shows"""
    cols = _cols(s, "profiles")
    picks = "all_groups" in cols and "profile_groups" in {r["name"] for r in s.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    out = []
    for p in s.execute("SELECT * FROM profiles ORDER BY id"):
        q = "SELECT COUNT(*) FROM channels WHERE enabled=1"
        if picks:
            q += " AND id NOT IN (SELECT channel_id FROM profile_hidden WHERE profile_id=:p)"
            if not p["all_groups"]:
                q += " AND group_title IN (SELECT group_title FROM profile_groups WHERE profile_id=:p)"
        out.append({"id": p["id"], "name": str(p["name"])[:60], "channels": s.execute(q, {"p": p["id"]} if picks else {}).fetchone()[0]})
    return out


def look(token):
    """What's in the file, for the page. No logins or addresses."""
    s = _check(_path(token))
    try:
        n = lambda q: s.execute(q).fetchone()[0]
        src = [dict(r) for r in s.execute("SELECT name, kind, url FROM sources WHERE kind!='manual' ORDER BY id")]
        if not n("SELECT COUNT(*) FROM channels"):
            raise ValueError("That backup has no channels in it.")
        return {"token": token, "sources": [str(r["name"])[:60] for r in src], "files": [str(r["name"])[:60] for r in src if not str(r["url"]).lower().startswith(("http://", "https://"))],
                "guides": n("SELECT COUNT(*) FROM epg_sources"), "channels": n("SELECT COUNT(*) FROM channels"), "on": n("SELECT COUNT(*) FROM channels WHERE enabled=1"),
                "lineups": _lineups(s), "replaces": _count_now()}
    except sqlite3.Error:
        raise ValueError("That backup is damaged. Make a new one in Tunerkit and try again.") from None
    finally:
        s.close()


def _count_now():
    """Channels Tellynest shows"""
    from .admin import _shown
    with db.conn() as c:
        on, a = _shown(c)
        return c.execute(f"SELECT COUNT(*) FROM channels ch WHERE {on}", a).fetchone()[0]


def _copy(s, c, table, where="", args=()):
    have = set(_cols(s, table))
    cols = [x for x in _cols(c, table) if x in have]
    rows = s.execute(f"SELECT {','.join(cols)} FROM {table} {where}", args)
    q = f"INSERT INTO {table}({','.join(cols)}) VALUES({','.join('?' * len(cols))})"
    while part := rows.fetchmany(5000):
        c.executemany(q, [tuple(r) for r in part])


def _fill(s, c, lineup):
    """Replace the tuner's channels with the file's. lineup None: every line-up and setting too (going back to Tellynest's own copy)."""
    now = int(time.time())
    for t in ("channel_streams", "programmes_stage", "profile_groups", "profile_hidden", "favourites", "recordings", "record_rules", "channels", "programmes", "epg_channels", "streams", "vod_downloads", "vod_episodes",
              "vod_titles", "epg_sources", "sources", "profiles"):
        c.execute(f"DELETE FROM {t}")
    for t in TABLES:
        _copy(s, c, t, *(("WHERE stop>?", (now - 6 * 3600,)) if t == "programmes" else ()))
    c.execute("UPDATE sources SET last_error=NULL")
    c.execute("DELETE FROM settings WHERE key IN (%s)" % ",".join("?" * len(OURS + SETTINGS)), OURS + SETTINGS)
    if lineup is None:
        _copy(s, c, "profiles")
        for t in LINEUP:
            _copy(s, c, t)
        _copy(s, c, "settings", "WHERE key IN (%s)" % ",".join("?" * len(OURS + SETTINGS)), OURS + SETTINGS)
        return
    c.execute("UPDATE sources SET last_refresh=NULL")                   # read again soon, with Tellynest's own eyes
    c.execute("UPDATE epg_sources SET last_refresh=NULL")
    _copy(s, c, "settings", "WHERE key IN (%s)" % ",".join("?" * len(SETTINGS)), SETTINGS)
    tables = {r["name"] for r in s.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for p in s.execute("SELECT * FROM profiles ORDER BY id=? DESC, id", (lineup,)).fetchall():
        get = lambda k, usual: p[k] if k in p.keys() else usual
        pid = c.execute("""INSERT INTO profiles(name, kind, token, device_id, numbering, start_number, dummy_epg, audio_aac, all_groups, audio_lang) VALUES(?,'generic',?,?,?,?,1,1,?,?)""",
                        (str(p["name"]).strip()[:40] or "Channels", secrets.token_urlsafe(16), secrets.token_hex(4), get("numbering", "channel"), get("start_number", 1), get("all_groups", 1), get("audio_lang", ""))).lastrowid
        if p["id"] == lineup:
            c.execute("INSERT INTO settings(key, value) VALUES('tellynest_profile', ?)", (str(pid),))
        if "profile_groups" in tables:
            c.executemany("INSERT OR IGNORE INTO profile_groups(profile_id, group_title) VALUES(?,?)", [(pid, r["group_title"]) for r in s.execute("SELECT group_title FROM profile_groups WHERE profile_id=?", (p["id"],))])
        if "profile_hidden" in tables:
            c.executemany("INSERT OR IGNORE INTO profile_hidden(profile_id, channel_id) SELECT ?, id FROM channels WHERE id=?", [(pid, r["channel_id"]) for r in s.execute("SELECT channel_id FROM profile_hidden WHERE profile_id=?", (p["id"],))])


# ---------- Tellynest's own things that point at a channel: favourites, bookings, hidden channels ----------
USED = (("live_fav", ""), ("rec_rules", ""), ("recordings", " WHERE status='scheduled'"))


def _names(c, ids):
    return {i: r["name"].strip().lower() for i in ids if (r := c.execute("SELECT name FROM channels WHERE id=?", (i,)).fetchone())}


def _moves(p, old, new, hidden):
    """{old channel id: new id} by name, and the names of booked channels that aren't in the file"""
    ids = {r["channel"] for t, w in USED for r in p.execute(f"SELECT DISTINCT channel FROM {t}{w}")} | set(hidden)
    booked = {r["channel"]: r["chname"] for t, w in USED[1:] for r in p.execute(f"SELECT channel, chname FROM {t}{w}")}
    names = _names(old, ids)
    to = {}
    for i, n in names.items():
        r = new.execute("SELECT id FROM channels WHERE lower(trim(name))=? ORDER BY enabled DESC, id=? DESC, number IS NULL, number, id LIMIT 1", (n, i)).fetchone()
        if r:
            to[i] = r["id"]
    return to, sorted({booked[i] for i in booked if i not in to})


def _repoint(p, to):
    """Through negative numbers, so two channels that swap ids can't collide on the way"""
    for t, w in USED:
        more = w.replace("WHERE", "AND")
        ids = [r["channel"] for r in p.execute(f"SELECT DISTINCT channel FROM {t}{w}")]
        for i in ids:
            if i in to:
                p.execute(f"UPDATE OR IGNORE {t} SET channel=? WHERE channel=?{more}", (-to[i] - 1, i))
        if t == "live_fav":
            p.execute("DELETE FROM live_fav WHERE channel>=0")
        p.execute(f"UPDATE OR IGNORE {t} SET channel=-channel-1 WHERE channel<0{more}")
    p.execute("DELETE FROM live_sound")           # what each channel sent last time: learnt again
    p.execute("DELETE FROM live_video")


def _swap(s, lineup, favs=None, hidden_then=None):
    from tellynest import db as mdb, settings
    hidden = settings.get("hidden")
    if any(not x.done for x in manager.sessions.values()):
        raise ValueError("Someone is watching or recording live TV. Try again when they've finished.")
    if addon.state["job"]:
        raise ValueError("The channels are being updated. Try again in a minute or two.")
    with mdb.conn() as p:
        if p.execute("SELECT 1 FROM recordings WHERE status='recording'").fetchone():
            raise ValueError("A recording is running. Try again when it has finished.")
        with db.conn() as c:
            to, lost = _moves(p, c, s, hidden)
        if lost:
            raise ValueError(f"These channels have recordings booked and aren't in the file: {', '.join(lost[:5])}{' and more' if len(lost) > 5 else ''}. Cancel those recordings first, or leave things as they are.")
        keep = [[r["username"], r["channel"]] for r in p.execute("SELECT username, channel FROM live_fav")]
    if lineup is not None:                         # a copy to go back to, made before anything changes
        was, notes = _undo_files()
        tmp = was.with_suffix(".tmp")
        tmp.unlink(missing_ok=True)
        c = db._connect()
        try:
            c.execute("VACUUM INTO ?", (str(tmp),))
        finally:
            c.close()
        tmp.chmod(0o600)
        os.replace(tmp, was)
        from tellynest import live
        with open(os.open(notes, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"favs": keep, "hidden": hidden, "builtin": live.builtin(), "at": int(time.time())}, f)
    try:
        with db.conn() as c:                            # nothing is kept until both are done; Tellynest's own file is only held for a moment
            c.execute("BEGIN IMMEDIATE")
            _fill(s, c, lineup)
            with mdb.conn() as p:
                p.execute("BEGIN IMMEDIATE")
                _repoint(p, to)
                if favs:
                    p.executemany("INSERT OR IGNORE INTO live_fav(username, channel) SELECT username, ? FROM users WHERE username=?", [(ch, u) for u, ch in favs])
    except (sqlite3.Error, TypeError, ValueError) as e:
        addon.log.warning("Tunerkit import: %s", type(e).__name__)
        raise ValueError("That backup couldn't be brought over. Nothing was changed.") from None
    settings.save({"hidden": hidden_then if hidden_then is not None else sorted({to[i] for i in hidden if i in to})})
    db.load_config()


def _alone(fn, *a):
    if _busy["on"]:
        raise ValueError("An import is running already.")
    _busy["on"] = True
    try:
        return fn(*a)
    finally:
        _busy["on"] = False


def bring(token, lineup):
    return _alone(_bring, token, lineup)


def _bring(token, lineup):
    from tellynest import live
    path = _path(token)
    s = _check(path)
    try:
        ids = [x["id"] for x in _lineups(s)]
        if ids and lineup not in ids:
            raise ValueError("Pick one of the line-ups.")
        if not ids:
            raise ValueError("That backup has no line-up in it. In Tunerkit, add an output and make a new backup.")
        _swap(s, lineup)
    finally:
        s.close()
    path.unlink(missing_ok=True)
    live.use_builtin(True)
    if loop := addon.state.get("loop"):
        for job in catalog.due_jobs():
            loop.call_soon_threadsafe(addon.enqueue, *job)
    return {"on": _count_now()}


def undo_from():
    """When the import that can be undone was made, or None"""
    was, notes = _undo_files()
    try:
        return json.loads(notes.read_text())["at"] if was.is_file() else None
    except (OSError, ValueError, KeyError):
        return None


def undo():
    return _alone(_undo)


def _undo():
    from tellynest import live
    if not undo_from():
        raise ValueError("There's no import to undo.")
    was, notes = _undo_files()
    d = json.loads(notes.read_text())
    s = _check(was)
    try:
        _swap(s, None, d["favs"], d["hidden"])
    finally:
        s.close()
    live.use_builtin(d["builtin"])
    was.unlink(missing_ok=True)
    notes.unlink(missing_ok=True)
    return {"on": _count_now()}
