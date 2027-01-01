"""0.60: the big rotating pictures at the top of the Sports page, for the leagues someone follows.

Coming games, wide photos of a league, and its next event's poster come from TheSportsDB. 0.61.3: only with the owner's own key
(Settings > Sports data, kept in sportsdb.json: never in a backup, never sent back to the browser). Photos are a separate choice, off at
first: TheSportsDB gives no licence for league, team and event pictures. Only a league's or team's number is ever sent, one request every few seconds, and the answers are kept in sport_art.json: photos for 30 days, the next event for 12 hours.
The pictures themselves are copied by livepics, so a browser never goes there."""
import calendar
import json
import logging
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib

from . import db, live, livepics, mysports

log = logging.getLogger("tellynest")
API = "https://www.thesportsdb.com/api/v1/json/"
KEY = re.compile(r"[A-Za-z0-9_-]{1,64}")
PICS = re.compile(r"https://(?:r2|www)\.thesportsdb\.com/images/[\w./-]{5,200}$")
# Sportarr's league name -> TheSportsDB's number. A league that isn't here gets its badge instead of a photo.
IDS = {"English Premier League": 4328, "English League Championship": 4329, "Scottish Premier League": 4330, "German Bundesliga": 4331, "Italian Serie A": 4332, "French Ligue 1": 4334,
       "Spanish La Liga": 4335, "FA Cup": 4482, "EFL Cup": 4570, "UEFA Champions League": 4480, "UEFA Europa League": 4481, "English Womens Super League": 4849, "English League 1": 4396,
       "English League 2": 4397, "UFC": 4443, "Boxing": 4445, "Formula 1": 4370, "MotoGP": 4407, "PDC Darts": 4554, "World Snooker": 4555, "English Rugby League Super League": 4415,
       "English Prem Rugby": 4414, "United Rugby Championship": 4446, "Six Nations Championship": 4714, "NFL": 4391, "NBA": 4387, "NHL": 4380, "MLB": 4424, "PGA Tour": 4425,
       "Australian Big Bash League": 4461, "Indian Premier League": 4460, "ATP World Tour": 4464, "WTA Tour": 4517}
PHOTOS, NEXT, GAMES = 30 * 86400, 12 * 3600, 86400
ROUNDS = 6                      # how many rounds ahead the calendar looks (about six weeks of league football)
GAP, REST = 6, 120              # seconds between requests, and after "too many requests"
MOST = 8
STOCK = ("UFC", "Boxing")
VERSUS = re.compile(r"(?i)\s+(?:v|vs|vs\.|versus)\s+")
_wake, _lock = threading.Event(), threading.Lock()


def conf():
    """{"key", "photos"}: empty until someone types a key"""
    try:
        with open(os.path.join(db.DATA, "sportsdb.json")) as f:
            d = json.load(f)
        return {"key": d["key"], "photos": bool(d.get("photos"))} if KEY.fullmatch(d["key"]) else {"key": "", "photos": False}
    except (OSError, ValueError, KeyError, TypeError):
        return {"key": "", "photos": False}


def status():
    c = conf()
    return {"key": bool(c["key"]), "photos": c["photos"]}


def test(key):
    """Does TheSportsDB answer to this key? The key is part of the address, so no error text is passed on."""
    try:
        ok = ((_get("lookupleague.php?id=4328", key) or {}).get("leagues") or [{}])[0].get("idLeague") == "4328"
        return {"ok": ok, "said": "It works." if ok else "TheSportsDB didn't accept that key."}
    except urllib.error.HTTPError as e:
        return {"ok": False, "said": "TheSportsDB is busy. Try again in a few minutes." if e.code == 429 else "TheSportsDB didn't accept that key."}
    except (OSError, ValueError, AttributeError, IndexError, TypeError):
        return {"ok": False, "said": "TheSportsDB didn't answer. Try again in a few minutes."}


def save(key, photos, forget=False):
    """An empty key keeps the one there is; forget removes it. What was already fetched stays until its games are over."""
    path, kept, key = os.path.join(db.DATA, "sportsdb.json"), conf()["key"], (key or "").strip()
    if forget:
        if os.path.exists(path):
            os.unlink(path)
        return status()
    if key and not KEY.fullmatch(key) or not key and not kept:
        raise ValueError("Paste your TheSportsDB key.")
    if key and key != kept and not (t := test(key))["ok"]:
        raise ValueError(t["said"])
    with open(os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump({"key": key or kept, "photos": bool(photos)}, f)
    os.replace(path + ".tmp", path)
    poke()
    return status()


def _file():
    return os.path.join(db.DATA, "sport_art.json")


def _load():
    try:
        with open(_file()) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(name, new):
    with _lock:
        d = _load()
        d[name] = d.get(name, {}) | new
        with open(_file() + ".part", "w") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(_file() + ".part", _file())


def _get(path, key=None):
    with urllib.request.urlopen(urllib.request.Request(API + urllib.parse.quote(key or conf()["key"], safe="") + "/" + path, headers={"User-Agent": "Tellynest"}), timeout=15) as r:
        return json.loads(r.read(3_000_000))


def _pic(u):
    return u if isinstance(u, str) and PICS.fullmatch(u) else ""


def _when(e):
    """(start, whether the time of day is known)"""
    try:
        at = calendar.timegm(time.strptime(f"{e['dateEvent']} {(e.get('strTime') or '00:00:00')[:8]}", "%Y-%m-%d %H:%M:%S"))
        return at, not (e.get("strTime") or "00:00:00").startswith("00:00:00")
    except (KeyError, TypeError, ValueError):
        return 0, False


def _teams(f, most=3):
    """The followed teams of a league, as [(name, TheSportsDB's number)]"""
    try:
        ids = {t["name"]: t.get("tsdb") for t in mysports.known()[f["id"]]}
    except (KeyError, TypeError, AttributeError):
        return []
    return [(t, ids[t]) for t in f["teams"][:most] if str(ids.get(t) or "").isdigit()]


def due(now):
    """The next thing to ask for: (key, "photos" or "next"), or None. A key is a league's name, or team:<number>."""
    if not conf()["key"]:
        return None
    with db.conn() as c:
        rows = [r["value"] for r in c.execute("SELECT value FROM menus")]
    names, more, stock = {}, {}, {}
    for v in rows:
        try:
            for f in mysports.clean(json.loads(v).get("sports") or []):
                more |= {f"team:{i}": 1 for _, i in _teams(f, 10)}
                names |= {f"team:{i}": 1 for _, i in _teams(f)} | ({f["name"]: 1} if f["name"] in IDS else {})
        except (ValueError, AttributeError):
            continue
    have = _load()
    if live.playlist_url():
        stock = {n: 1 for n in STOCK}                # fights are on everyone's Sports page
    for what, age in (("photos", PHOTOS), ("next", NEXT)):
        for n in names | stock if what == "photos" else names | more:
            x = have.get(n, {})
            if (x.get(what + "_at", 0) < now - age or what == "next" and x.get("next") and "season" not in x) and not (what == "next" and x.get("wrong")):
                return n, what
    for key, w in wanted(names | more, have).items():       # 0.61: the games for the Sports calendar
        for part in w["parts"]:
            if (have.get(key, {}).get("games") or {}).get(part, {}).get("at", 0) < now - GAMES:
                return key, f"games:{w['id']}:{w['season']}:{part}"
    return None


def games_key(lid):
    """Where a league's games are kept: under its name when it's one of ours, else its number (a followed team can play in any league)"""
    return next((n for n, i in IDS.items() if i == lid), f"lg:{lid}")


def wanted(names, have):
    """Which leagues' games to fetch: those followed, and the ones followed teams are playing in. {key: {id, season, parts}}"""
    out = {}
    for n in names:
        x = have.get(n, {})
        lid = x.get("lg") if n.startswith("team:") else IDS.get(n)
        if x.get("wrong") or not lid or not x.get("season"):
            continue
        w = out.setdefault(games_key(lid), {"id": lid, "season": x["season"], "parts": []})
        if w["season"] == x["season"]:
            w["parts"] += [p for p in _parts(x) if p not in w["parts"]]
    return out


def _parts(x):
    """Which lists of games to ask for. The free service gives a whole round of a league at once, and the first 15 events of a season for the rest."""
    r, sides = x.get("round") or 0, x.get("sides")
    if not x.get("season"):
        return []
    if not sides:
        return ["season"]
    return [str(k) for k in range(r, r + ROUNDS)] if 1 <= r <= 60 else [str(r)]            # a cup's games come under 0, or a number for its last rounds


def _event(e):
    at, timed = _when(e)
    if not at or not isinstance(e.get("strEvent"), str):
        return None
    return {"name": e["strEvent"].strip()[:120], "start": at, "timed": timed, "pic": _pic(e.get("strThumb")), "home": str(e.get("strHomeTeam") or "")[:80], "away": str(e.get("strAwayTeam") or "")[:80],
            "ids": [str(e.get(k) or "") for k in ("idHomeTeam", "idAwayTeam")], "league": str(e.get("strLeague") or "")[:120], "off": bool(re.search(r"(?i)postponed|cancel|abandon", str(e.get("strStatus") or "") + str(e.get("strPostponed") == "yes" and "postponed" or "")))}


def fetch(name, what, now):
    team = name[5:] if name.startswith("team:") else None
    if what == "photos":
        x = ((_get(f"lookupteam.php?id={team}") or {}).get("teams") if team else (_get(f"lookupleague.php?id={IDS[name]}") or {}).get("leagues")) or [{}]
        x = x[0]
        crests.learn([{"idHomeTeam": x.get("idTeam"), "strHomeTeamBadge": x.get("strBadge")} if team else {"strLeague": x.get("strLeague"), "strLeagueBadge": x.get("strBadge")}])
        if not team and _plain(x.get("strLeague")) != _plain(name):         # a wrong number: never another sport's pictures
            log.info("sport pictures: %s isn't number %s", name, IDS[name])
            return _save(name, {"photos": [], "photos_at": now, "wrong": True})
        _save(name, {"photos": [p for p in (_pic(x.get(f"strFanart{i}")) for i in (1, 2, 3, 4)) if p], "photos_at": now})
    elif what.startswith("games:"):
        _, lid, season, part = what.split(":")
        q = f"id={int(lid)}&s={urllib.parse.quote(season)}"
        got = (_get(f"eventsseason.php?{q}" if part == "season" else f"eventsround.php?{q}&r={int(part)}") or {}).get("events") or []
        crests.learn(got)
        games = {k: v for k, v in (_load().get(name, {}).get("games") or {}).items() if v.get("at", 0) > now - 3 * GAMES}         # rounds that have been played go
        _save(name, {"games": games | {part: {"at": now, "list": [g for g in map(_event, got[:40]) if g and g["start"] > now - 86400]}}})
    else:
        got = ((_get(f"eventsnext.php?id={team}" if team else f"eventsnextleague.php?id={IDS[name]}") or {}).get("events") or [])[:10]
        crests.learn(got)
        first = got[0] if got else {}
        _save(name, {"next": [g for g in map(_event, got) if g], "next_at": now, "season": str(first.get("strSeason") or "")[:12], "lg": int(first["idLeague"]) if str(first.get("idLeague") or "").isdigit() else 0, "round": int(first["intRound"]) if str(first.get("intRound") or "").isdigit() else 0,
                     "sides": bool(first.get("idHomeTeam") and first.get("idAwayTeam"))})


def run_forever(stop):
    while not stop.is_set():
        wait = 600
        try:
            now = int(time.time())
            if crests.ask(now, True):                    # 0.76: someone has a league's teams open
                wait = GAP
            elif job := due(now):
                fetch(*job, now)
                wait = GAP
            elif crests.ask(now):
                wait = GAP
        except (OSError, ValueError, AttributeError) as e:          # no internet, or asked too often
            log.info("sport pictures: %s, trying again later", type(e).__name__)
            wait = REST
        except Exception:
            log.exception("sport pictures")
            wait = REST
        if wait == 600:
            _wake.wait(wait)
            _wake.clear()
        elif stop.wait(wait):
            return


def poke():
    """Someone follows something new: look soon"""
    _wake.set()


def _plain(s):
    return re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()).strip()


def _sides(name):
    """The last word of each side: 'Jake Paul vs Cédric Doumbé' -> ['paul', 'doumbe']"""
    p = VERSUS.split(name)
    return [w[-1] for w in (_plain(x).split() for x in p) if w] if len(p) == 2 else []


def _same(name, e):
    s, text = _sides(name), f" {_plain(e['name'] + ' ' + (e.get('sub') or ''))} "
    return len(s) == 2 and all(f" {x} " in text for x in s) or bool(_plain(name)) and f" {_plain(name)} " in text


def stock(events, now=None):
    """A photo of the sport for events that have no picture of their own yet. The same event always gets the same one."""
    if not conf()["photos"]:
        return
    now, have = int(now or time.time()), _load()
    with db.conn() as c:
        for e in events:
            if e["pic"]:
                continue
            fight = ("UFC" if re.search(r"(?i)\bufc\b|\bmma\b|cage|bellator|\bpfl\b", f"{e['name']} {e.get('sub') or ''} {e['channels'][0]['name']}") else "Boxing") if e["fight"] else None
            photos = next((p for n in [*e["mine"], fight] if n and (p := have.get(n, {}).get("photos"))), [])
            if photos and (pid := livepics.want(c, photos[zlib.crc32(_plain(e["name"] + (e.get("sub") or "")).encode()) % len(photos)], now)):
                e["pic"] = f"/api/live/pic/{pid}"


def slides(follows, events, now=None):
    """What rotates for one person: for each league they follow, its best showings in the TV guide, its next event, or just the league."""
    now, have, sets, show = int(now or time.time()), _load(), [], conf()["photos"]
    with db.conn() as c:
        for f in follows:
            arts = [have.get(f"team:{i}", {}) for _, i in _teams(f)] if f["teams"] else [have.get(f["name"], {})]
            urls = [u for a in arts for u in a.get("photos", [])] or have.get(f["name"], {}).get("photos", [])
            photos = [p for p in (livepics.want(c, u, now, True) for u in urls if show) if p]
            mine, seen, got = [e for e in events if f["name"] in e["mine"] and e["stop"] > now], set(), []
            coming = [x for a in arts for x in a.get("next", []) if x["start"] > now - 3 * 3600 or not x["timed"] and x["start"] > now - 86400]
            coming.sort(key=lambda x: x["start"])
            for x in coming[:3 if f["teams"] else 2]:
                if _plain(x["name"]) in seen:
                    continue
                e = next((e for e in mine if _same(x["name"], e)), None)
                pic = livepics.want(c, x["pic"], now, True) if x["pic"] and show else None
                got.append({"title": x["name"], "sub": "", "start": e["start"] if e else x["start"], "stop": e["stop"] if e else 0, "sides": crests.sides(x["name"], x.get("ids")), "timed": bool(e) or x["timed"], "live": bool(e and e["live"]),
                            "channels": e["channels"] if e else [], "pic": pic, "poster": bool(pic)})
                seen.add(_plain(x["name"]))
            for e in sorted(mine, key=lambda e: (not e["live"], e["start"] > now, not VERSUS.search(f"{e['name']} {e['sub']}"), e["start"])):
                bare = _plain(e["name"]) == _plain(f["name"]) and e["sub"]          # "UFC", "Max Holloway v Charles Oliveira"
                title = e["sub"] if bare else re.sub(r"(?i)^(?:ufc )?event \d+\s*:\s*|\s*\(english dubbing\)$", "", e["name"]) or e["name"]
                if len(got) >= 3 or _plain(title) in seen or any(_same(x["name"], e) for x in coming):
                    continue
                seen.add(_plain(title))
                got.append({"title": title, "sides": crests.sides(title, kind=e["kind"]), "sub": "" if bare else e["sub"], "start": e["start"], "stop": e["stop"], "timed": True, "live": e["live"], "channels": e["channels"], "pic": None, "poster": False})
            got = got or [{"title": f["name"], "sub": "", "start": 0, "stop": 0, "timed": False, "live": False, "channels": [], "pic": None, "poster": False}]
            for i, g in enumerate(got):
                g["pic"] = f"/api/live/pic/{p}" if (p := g["pic"] or (photos[i % len(photos)] if photos else None)) else None
            sets.append([g | {"league": ", ".join(f["teams"][:2]) if f["teams"] else f["name"], "badge": f["badge"]} for g in got])
    out = [s[i] for i in range(3) for s in sets if i < len(s)]           # every league once, before any comes round again
    return out[:MOST]


from . import crests          # noqa: E402  (it needs this file first)
