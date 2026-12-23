"""0.56: search every IPTV channel from the Sports page: the guide for now to 7 days ahead, and channel names (event channels).

Results are grouped by event, each with its channels, UK first and the best picture first. An admin sees every channel the
Live TV add-on knows, switched off or not; everyone else only the channels in their own list. Stream addresses and logins
never leave the server: a channel is only ever an id and a name here."""
import re
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from tnlive import events as evnames

from . import db, live, settings

MOST = 200
EMPTY = re.compile(r"(?i)\bno (live )?events?( scheduled)?\b|\boff ?air\b|\bcoming soon\b")      # placeholder event channels
AHEAD = 7 * 86400
OLD = 6 * 3600                      # an event channel whose listed time is longer ago than this is an old listing
UK = ZoneInfo("Europe/London")
ET = ZoneInfo("America/New_York")
_last = {}
_lock = threading.Lock()
COUNTRY = re.compile(r"^\(?\s*([A-Z]{2,3})\s*\)?\s*(?:[|:\-]|\()|^\(([A-Z]{2,3})\)|\b(UK|GB)\b")
QUALITY = (("4K", re.compile(r"(?i)\b(4k|uhd|2160p?)\b")), ("FHD", re.compile(r"(?i)\b(fhd|1080p?)\b")), ("HD", re.compile(r"(?i)\bhd\b|\b720p?\b")),
           ("SD", re.compile(r"(?i)\bsd\b")))
RANK = {"4K": 0, "FHD": 1, "HD": 2, "": 3, "SD": 4}
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def too_soon(user):
    """One search a second per person"""
    now = time.monotonic()
    with _lock:
        if now - _last.get(user.lower(), 0) < 1:
            return True
        _last[user.lower()] = now
        if len(_last) > 500:
            _last.clear()
    return False


def country(name, group=""):
    for text in (name, group):
        m = COUNTRY.search(text or "")
        if m:
            c = next(x for x in m.groups() if x)
            return {"GB": "UK", "USA": "US", "CAN": "CA"}.get(c, c)
    return ""


def quality(name):
    return next((q for q, rx in QUALITY if rx.search(name or "")), "")


def _norm(s):
    s = re.sub(r"(?i)^\s*(live|replay|re-?run)\b\s*:?", "", s or "")
    s = re.sub(r"(?i)\b(vs?\.?|versus|@|at|x)\b|@", " v ", s)
    s = re.sub(r"(?i)\b(fc|afc|cf)\b", " ", s)
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


STOP = {"v", "live", "nba", "nfl", "nhl", "mlb", "epl", "basketball", "football", "hockey", "baseball", "soccer", "the", "and", "new", "york", "los", "angeles", "san", "city", "united"}


def _same(a, b):
    """The same match, named two ways: every word that matters in the shorter name is in the longer one, and two or more of them
    ('knicks v cavaliers' and 'new york knicks v cleveland cavaliers nba basketball')"""
    if a == b:
        return bool(a)
    wa, wb = set(a.split()) - STOP, set(b.split()) - STOP
    small, big = (wa, wb) if len(wa) <= len(wb) else (wb, wa)
    return len(small) >= 2 and small <= big


def _close(x, at, secs):
    return x is None or at is None or abs(x - at) <= secs


MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
SIDES = re.compile(r"(?i)\S\s+(?:vs?\.?|versus|x|at)\s+\S|\S\s*@\s+(?!\d|" + MON + r"\s+\d)\S")


def _holds(name, now):
    """Does this name hold an event: a time, or one side against another?"""
    return bool(_when(name, now) or SIDES.search(name or ""))


def _now(r, now):
    """0.68: what's on an event channel now. The provider puts each game in the stream's name, while the channel keeps the name it had when it
    was first seen. Returns the row with `text` (what to search and read) and a `cname` fit to show, or None when only an old event is left."""
    old, name = r["cname"], (r.get("sname") or "").strip() or r["cname"]
    if EMPTY.search(name):
        return None
    was = _holds(old, now)
    if not _holds(name, now):
        if was and _when(old, now):
            return None
        name = old
    return r | {"text": name, "cname": name if was else old}


def _when(name, now, where=""):
    """The time an event channel's name gives, in seconds, or None. US-style times without a zone are taken as Eastern."""
    if g := evnames.game(name, now):
        return g[2]
    m = re.search(r"\bstart:\s*(20\d\d) (\d\d) (\d\d) (\d\d):(\d\d)", name)       # UFC event 01 : ... start:2026 12 20 02:55:00
    if m:
        try:
            return int(datetime(*map(int, m.groups()), tzinfo=UK).timestamp())
        except ValueError:
            return None
    m = re.search(r"(?i)\b(20\d\d) (\d\d) (\d\d) (\d\d):(\d\d) ([ap]m) e[sd]?t\b", name)       # | 2026 12 23 01:00 PM EST
    if m:
        try:
            return int(datetime(int(m[1]), int(m[2]), int(m[3]), int(m[4]) % 12 + (12 if m[6].lower() == "pm" else 0), int(m[5]), tzinfo=ET).timestamp())
        except ValueError:
            return None
    m = re.search(r"\((20\d\d) (\d\d) (\d\d) (\d\d):(\d\d)(?::\d\d)?\)?", name)              # (2026 12 20 00:00:15): Eastern on US/CA channels, else UK
    if m:
        return int(datetime(*map(int, m.groups()), tzinfo=ET if where in ("US", "CA") else UK).timestamp())
    m = re.search(r"(?i)\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? (\d{1,2}),? (\d{1,2}):(\d\d) ?([ap]m)", name)   # Dec 20 5:00 PM (Eastern)
    if m:
        mo, d, hh, mm, ap = MONTHS[m[1].lower()], int(m[2]), int(m[3]) % 12, int(m[4]), m[5].lower()
        return evnames.near(now, ET, mo, d, hh + (12 if ap == "pm" else 0), mm)
    m = re.search(r"(?i)@ " + MON + r" (\d{1,2}),? (\d{1,2}):(\d\d)\b(?! ?[ap]m)", name)           # @ Dec 22 10:30 :TSN+  24 (Eastern)
    if m:
        return evnames.near(now, ET, MONTHS[m[1].lower()], int(m[2]), int(m[3]), int(m[4]))
    m = re.search(r"(?i)\b(\d{1,2}) (jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* (20\d\d),? (\d{1,2}):(\d\d)\b(?! ?[ap]m)", name)     # Saturday, 12 December 2026 15:00
    if m and 1 <= int(m[1]) <= 31 and int(m[4]) < 24:
        try:
            return int(datetime(int(m[3]), MONTHS[m[2].lower()], int(m[1]), int(m[4]), int(m[5]), tzinfo=UK).timestamp())
        except ValueError:
            return None
    m = re.search(r"\((\d{1,2})\.(\d{1,2}) (\d{1,2}):(\d\d) ?([AP]M) ?(ET|EST|EDT)?\)", name, re.I)    # (12.21 3:00PM ET)
    if m:
        mo, d, hh, mm, ap = int(m[1]), int(m[2]), int(m[3]) % 12, int(m[4]), m[5].lower()
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return evnames.near(now, ET, mo, d, hh + (12 if ap == "pm" else 0), mm)
    return None


def event_name(name):
    """The event in an event channel's name: '(UK) (Dazn 004) | NHL.TV | Blues @ Capitals (2026 12 20 00:00:15)' -> 'Blues @ Capitals'"""
    if g := evnames.game(name, time.time()):
        return g[0]
    name = re.sub(r"(?i)\s*\|?\s*\b20\d\d \d\d \d\d \d\d:\d\d [ap]m e[sd]?t\s*$|\s*\bstart:\s*20\d\d .*$", "", name)
    parts = [p.strip() for p in re.split(r"\s\|\s|\s:(?=\S)", name) if p.strip()]
    best = next((p for p in parts if re.search(r"(?i)\bvs?\.?\b|@|\bat\b|\bx\b", p)), None) or max(parts, key=len, default=name)
    best = re.sub(r"\s*\((?:20\d\d \d\d \d\d|\d{1,2}\.\d{1,2} )[^)]*\)?.*$", "", best)              # the time on the end
    best = re.sub(r"(?i)\s*@\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d.*$", "", best)
    best = re.sub(r"(?i)\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.? \d{1,2},? \d{1,2}:\d\d ?[ap]m.*$", "", best)
    best = re.sub(r"^\(?[A-Z]{2,3}\)?\s*[|:\-]\s*", "", best)
    best = re.sub(r"^[A-Za-z+ ]{2,25} \d{1,3}[ⓧ]?:\s*", lambda m: m[0] if re.search(r"(?i)\bufc|\bpfl|\bone ", m[0]) else "", best)   # 'EPL 01: ', 'DAZN CA 17: ' (not 'UFC 335:')
    best = re.sub(r"\s*\((?:[^()]*)\)\s*$", "", best).strip(" -|:")
    return best or name


def _allowed(c, user, admin):
    """The channel ids this person may see: None = every channel (admin)"""
    if admin:
        return None
    off = set(settings.get("hidden", c))
    return {r["id"] for r in c.execute("SELECT id FROM live_channels")} - off


def _chan(r, guide, mine):
    return {"id": r["cid"], "name": r["cname"], "country": country(r["cname"], r["grp"]), "quality": quality(r["cname"]), "mine": r["cid"] in mine,
            "on": bool(r["enabled"]), "guide": guide, "logo": r["logo"] if str(r["logo"]).startswith(("http://", "https://")) else ""}


def _best(x):
    return not x["mine"], x["country"] != "UK", RANK.get(x["quality"], 3), not x["guide"], x["name"].lower()


def search(q, user, admin, now=None):
    now = int(now or time.time())
    q = " ".join((q or "").split())[:60]
    if len(q) < 3:
        raise ValueError("Type 3 letters or more.")
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    with db.conn() as c:
        allowed = _allowed(c, user, admin)
        mine = {r["id"] for r in c.execute(f"SELECT id FROM live_channels WHERE id {live.MAIN}")} - set(settings.get("hidden", c))
        booked = live.booked(c, user)
    progs, chans = _from_addon(like, now) if live.builtin() else _from_list(like, now)
    low = q.lower()
    chans = [r for r in (_now(r, now) for r in chans) if r and (low in r["text"].lower() or low in r["cname"].lower())][:MOST]
    events = []

    # the guide: the same title starting within 15 minutes is one event
    for r in progs:
        if allowed is not None and r["cid"] not in allowed or EMPTY.search(r["cname"]):
            continue
        key = _norm(r["title"])
        e = next((x for x in events if _same(x["key"], key) and _close(x["start"], r["start"], 1800)), None)
        if not e:
            e = {"key": key, "name": r["title"], "sub": r["sub"] or "", "start": r["start"], "stop": r["stop"], "from": "guide", "channels": []}
            events.append(e)
        if not any(x["id"] == r["cid"] for x in e["channels"]):
            e["channels"].append(_chan(r, True, mine) | {"start": r["start"], "stop": r["stop"], "rec": (r["cid"], r["start"]) in booked})
    # event channels: the event in the name, joined to a guide event with the same teams when there is one
    for r in chans:
        if allowed is not None and r["cid"] not in allowed or EMPTY.search(r["cname"]):
            continue
        name, at = event_name(r["text"]), _when(r["text"], now, country(r["text"], r["grp"]))
        if at and at < now - OLD:
            continue                                    # an old listing
        key = _norm(name)
        e = next((x for x in events if _same(x["key"], key) and _close(x["start"], at, 4 * 3600)), None)
        if not e:
            e = {"key": key, "name": name, "sub": (evnames.game(r["text"], now) or ("", "", 0))[1], "start": at, "stop": at + 3 * 3600 if at else None, "from": "channel", "channels": []}
            events.append(e)
        if not any(x["id"] == r["cid"] for x in e["channels"]):
            e["channels"].append(_chan(r, False, mine))
    for e in events:
        e["channels"].sort(key=_best)      # your own list first: those are known to work
        e.pop("key")
    events.sort(key=lambda e: (e["start"] is None, e["start"] or 0))
    return {"events": events[:100], "time": now, "all": allowed is None, "more": len(events) > 100}


def where(name, at, timed, league, fight, user, admin, now=None):
    """0.61: every channel showing one game: the guides at that time, and event channels named after it. Both sides have to be named.
    Something that isn't one side against another (a race, a darts night) goes by its league's name in the guide."""
    from . import mysports
    now = int(now or time.time())
    lo, hi = (at + 900, at + 1800) if timed else (at, at + 86399)          # on from about the start to half an hour in; or any time that day
    both = mysports.sides(name, fight)
    lg = None if both else mysports._league_pattern(league) if league else None
    with db.conn() as c:
        allowed = _allowed(c, user, admin)
        mine = {r["id"] for r in c.execute(f"SELECT id FROM live_channels WHERE id {live.MAIN}")} - set(settings.get("hidden", c))
        booked = live.booked(c, user)
    if not both and not lg:
        return {"channels": [], "time": now}
    progs, chans = (_window_addon if live.builtin() else _window_list)(max(lo, now), max(hi, now) if timed else hi, bool(both))
    out = {}
    for r in progs:
        if allowed is not None and r["cid"] not in allowed or EMPTY.search(r["cname"]):
            continue
        title = f"{r['title']} {r['sub'] or ''}"
        if not (mysports.same_game(name, both, title, r["descr"] or "") if both else lg.search(title)) or live.NOT_EVENT.search(r["title"]):
            continue
        out.setdefault(r["cid"], _chan(r, True, mine) | {"start": r["start"], "stop": r["stop"], "rec": (r["cid"], r["start"]) in booked})
    for r in chans:
        if r["cid"] in out or allowed is not None and r["cid"] not in allowed or not (r := _now(r, now)) or not mysports.same_game(name, both, r["text"]):
            continue
        t = _when(r["text"], now, country(r["text"], r["grp"]))
        if t is None and at > now + 36 * 3600 or t is not None and abs(t - at) > (4 * 3600 if timed else 86400):
            continue                                    # another day's meeting of the same two
        out[r["cid"]] = _chan(r, False, mine)
    return {"channels": sorted(out.values(), key=_best)[:60], "time": now}


# what a channel's first stream is called now
SNAME = "(SELECT s.name FROM channel_streams x JOIN streams s ON s.id=x.stream_id WHERE x.channel_id=ch.id ORDER BY x.priority, x.stream_id LIMIT 1)"
PAIR = "(ch.name LIKE '% v%' OR ch.name LIKE '%@%' OR ch.name LIKE '% x %' OR ch.name LIKE '% at %')"


def _window_addon(lo, hi, names):
    """Guide entries on at any time from lo to hi, and channels whose name has two sides in it"""
    from tnlive import db as tdb
    with tdb.conn() as c:
        progs = [dict(r) for r in c.execute(
            """SELECT p.title, p.sub_title sub, p.descr, p.start, p.stop, ch.id cid, ch.name cname, ch.group_title grp, ch.logo, ch.enabled
               FROM programmes p JOIN channels ch ON ch.epg_source_id=p.source_id AND ch.epg_xml_id=p.xml_id
               WHERE p.start<=? AND p.stop>=? AND EXISTS(SELECT 1 FROM channel_streams cs WHERE cs.channel_id=ch.id)""", (lo, hi) if hi - lo < 7200 else (hi, lo))]
        chans = [dict(r) for r in c.execute(
            f"""SELECT * FROM (SELECT ch.id cid, ch.name cname, ch.group_title grp, ch.logo, ch.enabled, {SNAME} sname FROM channels ch)
                WHERE {PAIR.replace("ch.name", "sname")} OR sname GLOB '* [0-9]*:[0-9][0-9] *[0-9]/[0-9]*'""")] if names else []
    return progs, chans


def _window_list(lo, hi, names):
    with db.conn() as c:
        progs = [dict(r) for r in c.execute("""SELECT p.title, p.sub, p.descr, p.start, p.stop, ch.id cid, ch.name cname, ch.grp, ch.logo, 1 enabled
                                               FROM live_prog p JOIN live_channels ch ON ch.id=p.channel WHERE p.start<=? AND p.stop>=?""", (lo, hi) if hi - lo < 7200 else (hi, lo))]
        chans = [dict(r) for r in c.execute(f"SELECT ch.id cid, ch.name cname, ch.grp, ch.logo, 1 enabled FROM live_channels ch WHERE {PAIR}")] if names else []
    return progs, chans


def _from_addon(like, now):
    from tnlive import db as tdb
    with tdb.conn() as c:
        progs = [dict(r) for r in c.execute(
            """SELECT p.title, p.sub_title sub, p.start, p.stop, ch.id cid, ch.name cname, ch.group_title grp, ch.logo, ch.enabled
               FROM programmes p JOIN channels ch ON ch.epg_source_id=p.source_id AND ch.epg_xml_id=p.xml_id
               WHERE p.stop>? AND p.start<? AND p.title LIKE ? ESCAPE '\\' AND EXISTS(SELECT 1 FROM channel_streams cs WHERE cs.channel_id=ch.id)
               ORDER BY p.start LIMIT ?""", (now, now + AHEAD, like, MOST))]
        chans = [dict(r) for r in c.execute(
            f"""SELECT ch.id cid, ch.name cname, ch.group_title grp, ch.logo, ch.enabled, {SNAME} sname FROM channels ch
                WHERE ch.id IN (SELECT x.channel_id FROM streams s JOIN channel_streams x ON x.stream_id=s.id WHERE s.name LIKE ? ESCAPE '\\')
                   OR ch.name LIKE ? ESCAPE '\\' AND EXISTS(SELECT 1 FROM channel_streams cs WHERE cs.channel_id=ch.id) LIMIT 3000""", (like, like))]
    return progs, chans


def _from_list(like, now):
    """Without the add-on (a Tunerkit address): only the player's own channel list and guide"""
    with db.conn() as c:
        progs = [dict(r) for r in c.execute(
            """SELECT p.title, p.sub, p.start, p.stop, ch.id cid, ch.name cname, ch.grp grp, ch.logo, 1 enabled FROM live_prog p JOIN live_channels ch ON ch.id=p.channel
               WHERE p.stop>? AND p.start<? AND p.title LIKE ? ESCAPE '\\' ORDER BY p.start LIMIT ?""", (now, now + AHEAD, like, MOST))]
        chans = [dict(r) for r in c.execute("SELECT id cid, name cname, grp, logo, 1 enabled FROM live_channels WHERE name LIKE ? ESCAPE '\\' LIMIT ?", (like, MOST))]
    return progs, chans


# ---------- switched-off channels, for an admin: watched or recorded without switching them on ----------
GRANT = 6 * 3600
_grants = {}


def grant(cid):
    with _lock:
        now = time.time()
        for k in [k for k, t in _grants.items() if t < now]:
            _grants.pop(k, None)
        _grants[int(cid)] = now + GRANT


def extra_ok(cid):
    """For the add-on: may Tellynest stream this channel although it isn't in the list? Only one an admin just opened, or one with a booked recording."""
    with _lock:
        if _grants.get(int(cid), 0) > time.time():
            return True
    with db.conn() as c:
        return c.execute("SELECT 1 FROM recordings WHERE channel=? AND status IN ('scheduled','recording')", (int(cid),)).fetchone() is not None


def addon_channel(cid):
    """A channel from the add-on (switched on or not), as the player's live_channels row looks: id, ord, num, name, grp, logo"""
    if not live.builtin():
        return None
    from tnlive import db as tdb
    with tdb.conn() as c:
        r = c.execute(f"SELECT ch.id, ch.name, ch.name cname, ch.group_title, ch.logo, {SNAME} sname FROM channels ch WHERE ch.id=? AND EXISTS(SELECT 1 FROM channel_streams cs WHERE cs.channel_id=ch.id)", (int(cid),)).fetchone()
    return {"id": r["id"], "ord": 0, "num": "", "name": (_now(dict(r), time.time()) or {"cname": r["name"]})["cname"], "grp": r["group_title"], "logo": r["logo"] if str(r["logo"]).startswith(("http://", "https://")) else ""} if r else None


def addon_programme(cid, start):
    """The guide entry on an add-on channel at this start time, for booking a recording on a switched-off channel"""
    if not live.builtin():
        return None
    from tnlive import db as tdb
    with tdb.conn() as c:
        r = c.execute("""SELECT p.title, p.sub_title sub, p.descr, p.start, p.stop, p.category cat, ch.id channel, ch.name FROM programmes p
                         JOIN channels ch ON ch.epg_source_id=p.source_id AND ch.epg_xml_id=p.xml_id WHERE ch.id=? AND p.start=?""", (int(cid), int(start))).fetchone()
    return dict(r) if r else None
