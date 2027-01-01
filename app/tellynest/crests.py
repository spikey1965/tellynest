"""0.76: league and team logos on My Sports, without Sportarr: from TheSportsDB, with the owner's own key.

Shown only when "photos and logos" is ticked in Settings: TheSportsDB gives no licence for them, and none come with Tellynest.
Every game TheSportsDB sends has both teams' logos in it, so most arrive with what sportart.py asks for anyway. The rest are asked for one at a
time, in between. A logo always goes by the team's number: the free service sometimes answers with another league's teams.
Which logo belongs to whom is in sport_logos.json, small copies are in art/logos, and a browser only ever gets those."""
import json
import logging
import os
import re
import subprocess
import threading
import time
import zlib

from . import db, livepics, mysports, sportart

log = logging.getLogger("tellynest")
FILE = re.compile(r"(?:t\d{1,9}|l[0-9a-z-]{1,80})\.png")
KEEP, AGAIN = 60 * 86400, 7 * 86400         # how long an answer lasts, and one without a logo
MOST = 110                                  # teams looked up one by one for a league someone opened (the cups go back to the 1890s)
GUIDE = ("English Premier League", "English League Championship", "English League 1", "English League 2", "Scottish Premier League", "English Prem Rugby", "United Rugby Championship", "NFL")
_lock, _wake = threading.Lock(), threading.Event()
_mem = {"at": None, "data": {}}
_open = {}                                  # {league id: when someone last looked at its teams}
_failed = {}                                # {file: when its picture couldn't be fetched}


def on():
    c = sportart.conf()
    return bool(c["key"] and c["photos"])


def folder():
    return os.path.join(db.DATA, "art", "logos")


def _path():
    return os.path.join(db.DATA, "sport_logos.json")


def _load():
    """{"urls": {file: address}, "got": {file: the address its copy came from}, "asked": {file: [when, whether it had one]}}"""
    try:
        at = (_path(), os.stat(_path()).st_mtime_ns)
        if at != _mem["at"]:
            with open(_path()) as f:
                _mem.update(at=at, data=json.load(f))
        return _mem["data"]
    except (OSError, ValueError):
        return {}


def _save(**parts):
    with _lock:
        d = {k: dict(v) for k, v in _load().items()}
        for k, v in parts.items():
            d[k] = d.get(k, {}) | v
        with open(_path() + ".part", "w") as f:
            json.dump(d, f)
        os.replace(_path() + ".part", _path())
        _mem["at"] = None


def _league(name):
    return "l" + re.sub(r"[^a-z0-9]+", "-", mysports.fold(name).lower()).strip("-")[:78] + ".png"


def _team(n):
    return f"t{n}.png" if str(n or "").isdigit() else ""


def _url(file):
    d = _load()
    return f"/api/sports/logo/{file}?v={zlib.crc32(d['got'][file].encode())}" if file and file in d.get("got", {}) else ""


def league(name):
    return _url(_league(name)) if name and on() else ""


def team(n):
    return _url(_team(n)) if on() else ""


# ---------- which teams a game is between ----------
_names = {"for": None, "by": {}}


def _numbers():
    """{sport: {team's name in small letters: number}} from the leagues' own lists"""
    known, every = mysports.known(), mysports.leagues()
    mark = (id(known), len(known), len(every), sum(len(v) for v in known.values()))
    if _names["for"] != mark:
        by = {}
        for lg in every:
            mine = by.setdefault(lg.get("sport") or "", {})
            for t in known.get(lg["id"], []):
                if str(t.get("tsdb") or "").isdigit():
                    for n in [t["name"], *mysports.CALLED.get(t["name"], "").split("|")]:
                        if n and "?" not in n:
                            mine.setdefault(mysports.fold(n).lower(), str(t["tsdb"]))
        _names.update({"for": mark, "by": by})
    return _names["by"]


def _tidy(name):
    """The guide's extras off: "[EPL]", "(Kick-off 3.05pm)", little pictures, a date at the end"""
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", name or "").replace("&", " and ")
    return " ".join(re.sub(r"\s\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?\s*$", "", mysports.fold(s)).split())


def _find(text, by, end):
    """(team's name, its number) for one side. The guide may put the competition before the first team or after the second"""
    t = text.lower()
    if t in by:
        return text, by[t]
    for n in sorted((n for n in by if len(n) > 3 and (t.endswith(" " + n) if end else t.startswith(n + " "))), key=len, reverse=True)[:1]:
        rest = text[:-len(n)] if end else text[len(n):]
        if not mysports.OTHER_TEAM.search(rest):                # "Arsenal Women" isn't Arsenal
            return (text[-len(n):] if end else text[:len(n)]), by[n]
    return text, ""


def sides(name, ids=None, kind="", sport=""):
    """[{name, badge}, {name, badge}] for a game between two teams, when at least one has a logo; otherwise nothing.
    ids: TheSportsDB's numbers, when it's one of its games. Else by name, within the same kind of sport."""
    if not on():
        return []
    p = re.split(r"(?i)\s+(?:vs?\.?|versus|@)\s+", _tidy(name))
    if len(p) != 2 or not all(p):
        return []
    ids, unsure = list(ids or ["", ""]), kind == "Sport" and not sport
    if not all(ids):
        by = {}
        for s, names in _numbers().items():
            if unsure or s == sport or kind and kind in mysports.KINDS.get(s, ()):
                by = names | by
        got = [_find(p[0], by, True), _find(p[1], by, False)]
        if unsure and not all(i for _, i in got):              # which sport it is isn't known, so both have to fit
            return []
        p, ids = [n for n, _ in got], [i or g for i, (_, g) in zip(ids, got)]
    out = [{"name": n, "badge": team(i)} for n, i in zip(p, ids)]
    return out if any(x["badge"] for x in out) else []


# ---------- filling it ----------
def learn(events):
    """Every game brings its teams' and its league's logos along"""
    new = {}
    for e in events or []:
        for file, u in ((_team(e.get("idHomeTeam")), e.get("strHomeTeamBadge")), (_team(e.get("idAwayTeam")), e.get("strAwayTeamBadge")),
                        (_league(e["strLeague"]) if isinstance(e.get("strLeague"), str) else "", e.get("strLeagueBadge"))):
            if FILE.fullmatch(file) and sportart._pic(u):
                new[file] = u
    if any(_load().get("urls", {}).get(k) != v for k, v in new.items()):
        _save(urls=new)
        _wake.set()


def opened(lid):
    """Someone is looking at this league's teams: those logos first"""
    if on():
        if len(_open) > 20:
            _open.clear()
        fresh = time.time() - _open.get(lid, 0) > 60
        _open[lid] = time.time()
        if fresh:
            sportart.poke()


def filling(lid):
    return on() and any(j for j in _jobs(time.time(), [lid]))


def _jobs(now, lids=None):
    """What to ask for, the most useful first: (file, request, what the answer must be). lids: only for these leagues' teams"""
    d = _load()
    urls, asked, known = d.get("urls", {}), d.get("asked", {}), mysports.known()
    names = {x["id"]: x["name"] for x in mysports.leagues()}

    def old(file):
        a = asked.get(file)
        return file and not (a and now - a[0] < (KEEP if a[1] else AGAIN)) and (file not in urls or bool(a))
    def teams(ids):
        for i in ids:
            if old(_team(i)):
                yield _team(i), f"lookupteam.php?id={i}", str(i)
    def round_of(lid):
        n, y = sportart.IDS.get(names.get(lid)), time.localtime(now)
        r = f"round-{lid}"
        if n and known.get(lid) and old(r):              # one round of games has every team in the league
            s = sportart._load().get(names[lid], {}).get("season") or (f"{y.tm_year}-{y.tm_year + 1}" if y.tm_mon > 6 else f"{y.tm_year - 1}-{y.tm_year}")
            yield r, f"eventsround.php?id={n}&r=1&s={s}", ""
    look = lids if lids is not None else [k for k, at in sorted(_open.items(), key=lambda x: -x[1]) if now - at < 3600]
    follows = _follows() if lids is None else []
    for f in follows:
        yield from teams([i for _, i in sportart._teams(f, 40)])
    for lid in look:
        yield from round_of(lid)
        yield from teams([t.get("tsdb") for t in known.get(lid, [])[:MOST]])
    if lids is not None:
        return
    for f in follows:                                   # the games they'll see
        have = sportart._load()
        for x in [have.get(f["name"], {})] + [have.get(f"team:{i}", {}) for _, i in sportart._teams(f, 10)]:
            yield from teams([i for g in x.get("next") or [] for i in g.get("ids") or []])
        for i in [i for _, i in sportart._teams(f, 10)]:              # and further ahead
            rounds = have.get(sportart.games_key(have.get(f"team:{i}", {}).get("lg")), {}).get("games") or {}
            yield from teams([x for part in rounds.values() for g in part.get("list", []) if i in (g.get("ids") or []) for x in g["ids"]])
    for lid in [k for k, n in names.items() if n in GUIDE]:           # one round of the big ones, for what's in the TV guide
        yield from round_of(lid)
    for n in [f["name"] for f in follows] + [x for x in mysports.POPULAR if x in names.values()]:
        if n in sportart.IDS and old(_league(n)):
            yield _league(n), f"lookupleague.php?id={sportart.IDS[n]}", n


def _follows():
    out = []
    with db.conn() as c:
        rows = [r["value"] for r in c.execute("SELECT value FROM menus")]
    for v in rows:
        try:
            out += mysports.clean(json.loads(v).get("sports") or [])
        except (ValueError, AttributeError):
            continue
    return out


def ask(now, urgent=False):
    """One request, if there's something to ask. urgent: only for a league someone has open. An answer about someone else is thrown away."""
    if not on():
        return False
    job = next(_jobs(now, [k for k, at in _open.items() if now - at < 120] if urgent else None), None)
    if not job:
        return False
    file, path, want = job
    got = sportart._get(path) or {}
    u = ""
    if file.startswith("round-"):
        learn(got.get("events"))
    elif file[0] == "t":
        x = (got.get("teams") or [{}])[0]
        u = sportart._pic(x.get("strBadge")) if str(x.get("idTeam")) == want else ""
    else:
        x = (got.get("leagues") or [{}])[0]
        u = sportart._pic(x.get("strBadge")) if sportart._plain(x.get("strLeague")) == sportart._plain(want) else ""
    _save(asked={file: [int(now), bool(u) or file in _load().get("urls", {})]}, **({"urls": {file: u}} if u else {}))
    _wake.set()
    return True


def copy(stop=None):
    """Small copies of the logos that are known, see-through parts kept"""
    d, n = _load(), 0
    os.makedirs(folder(), exist_ok=True)
    for file, u in d.get("urls", {}).items():
        if stop and stop.is_set() or not on():
            break
        dst = os.path.join(folder(), file)
        if not FILE.fullmatch(file) or not sportart._pic(u) or d.get("got", {}).get(file) == u and os.path.exists(dst) or time.time() - _failed.get(file, 0) < 86400:
            continue
        try:
            with open(dst + ".src", "wb") as f:
                f.write(livepics._get(u))
            subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-i", dst + ".src", "-vf", "scale=160:160:force_original_aspect_ratio=decrease", "-frames:v", "1", "-c:v", "png", "-f", "image2", dst + ".part"],
                           check=True, timeout=30, capture_output=True)
            os.replace(dst + ".part", dst)
            _save(got={file: u})
            n += 1
        except Exception as e:
            _failed[file] = time.time()
            log.debug("logo %s: %s", file, type(e).__name__)
        finally:
            for p in (dst + ".src", dst + ".part"):
                if os.path.exists(p):
                    os.remove(p)
    return n


def run_forever(stop):
    while not stop.is_set():
        _wake.clear()
        try:
            if on():
                copy(stop)
        except Exception:
            log.exception("sport logos")
        _wake.wait(600)
