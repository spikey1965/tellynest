"""0.76: two things Tellynest can do by itself for the teams someone picked on My Sports: book every match the TV guide has, and ring the bell
shortly before one starts. Only for picked teams, never a whole league. A match is booked once: whoever cancels it doesn't get it back."""
import json
import logging
import threading
import time

from . import db, fixtures, live, mysports, recorder

log = logging.getLogger("tellynest")
BEFORE = 15 * 60                    # the bell rings this long before the start
AGAIN = 1800                        # how long a list of coming games is used
_poke = threading.Event()
_coming = {}                        # {username: (made, guide, teams, games)}


def poke():
    """Someone changed what they follow"""
    _coming.clear()
    _poke.set()


def _people(what):
    """[(username, the follows with this switched on)], only for people who may watch live TV (and record, for "rec")"""
    from . import auth
    out = []
    with db.conn() as c:
        rows = c.execute("SELECT m.username, m.value FROM menus m JOIN users u ON u.username=m.username").fetchall()
    for r in rows:
        try:
            mine = mysports.clean(json.loads(r["value"]).get("sports"))
        except (ValueError, AttributeError):
            continue
        mine = [x for x in mine if x["teams"] and x[what]]
        acct = mine and auth.account(r["username"])
        if acct and acct["live"] and (what != "rec" or acct["record"]):
            out.append((r["username"], mine))
    return out


def _tell(user, key, text):
    """A bell notice, once"""
    with db.conn() as c:
        if c.execute("SELECT 1 FROM notices WHERE username=? AND key=?", (user, key)).fetchone():
            return False
        c.execute("INSERT INTO notices(username, key, title_id, text, at, seen, link) VALUES(?,?,NULL,?,?,0,'#/sports')", (user, key, text, int(time.time())))
    return True


def _key(name, start):
    return f"{fixtures._key(name)}:{time.strftime('%Y-%m-%d', time.localtime(start))}"


def _when(start):
    return time.strftime("%A %H:%M", time.localtime(start))


def book(now=None):
    """Every coming match of the picked teams that's in the guide. Returns how many were booked."""
    now, n = now or time.time(), 0
    if not recorder.enabled():
        return 0
    for user, mine in _people("rec"):
        for e in live.sport(user, False, follows=mine)["events"]:
            if not e["mine"] or not e["live"] or e["fight"] or e["start"] <= now or not e["channels"] or not mysports.sides(e["name"], False) and not mysports.sides(e["sub"], False):
                continue
            name = e["name"] if mysports.sides(e["name"], False) else e["sub"]
            k = _key(name, e["start"])
            with db.conn() as c:
                if c.execute("SELECT 1 FROM sport_booked WHERE username=? AND game=?", (user, k)).fetchone():
                    continue
            if not any(x["rec"] for x in e["channels"]):
                ch = e["channels"][0]
                try:
                    recorder.book(user, ch["id"], ch["start"], False)
                except ValueError as why:                   # no room or no free stream: tried again with the next guide, said once
                    _tell(user, "nomatch:" + k, f"{name} on {_when(e['start'])} isn't booked. {why}")
                    continue
                n += 1
                _tell(user, "match:" + k, f"{name} will be recorded: {_when(ch['start'])} on {ch['name']}.")
            with db.conn() as c:
                c.execute("INSERT OR IGNORE INTO sport_booked VALUES(?,?,?)", (user, k, int(e["start"])))
    with db.conn() as c:
        c.execute("DELETE FROM sport_booked WHERE start<?", (int(now) - 60 * 86400,))
    if n:
        log.info("sport: %d matches booked", n)
    return n


def remind(now=None):
    """The bell, shortly before a match of a picked team. Returns how many notices were made."""
    now, n = now or time.time(), 0
    guide = live.state["last"]
    for user, mine in _people("remind"):
        had, teams = _coming.get(user), json.dumps(mine, sort_keys=True)
        if not had or had[1] != guide or had[2] != teams or now - had[0] > AGAIN:
            got = fixtures.games(mine, live.sport(user, False, follows=mine)["events"], now)
            had = _coming[user] = (now, guide, teams, [(g["name"], g["start"], g["channels"][0]["name"] if g["channels"] else "") for g in got if g["timed"] and mysports.sides(g["name"], g["fight"])])
        for name, start, ch in had[3]:
            if now < start <= now + BEFORE:
                n += _tell(user, "soon:" + _key(name, start), f"{name} starts at {time.strftime('%H:%M', time.localtime(start))}" + (f" on {ch}." if ch else ". It isn't in your TV guide."))
    return n


def run_forever(stop):
    seen, first = None, True
    while not stop.wait(5 if first else 30):
        first = False
        try:
            if not live.playlist_url():
                continue
            if live.state["last"] and (live.state["last"] != seen or _poke.is_set()):
                _poke.clear()
                book()
                seen = live.state["last"]
            remind()
        except Exception:
            log.exception("sport reminders")
