"""0.76: requests straight to Radarr and Sonarr, for installs without a server job that hands them to Seerr.

A request is written down first and sent by one thread, so pressing twice, or Radarr being away, never adds anything twice: each time it
looks what's there already and only adds what's missing. Something that's there keeps its quality. For a series only the seasons picked
are watched and searched for.

Radarr's and Sonarr's own numbers (TMDB, TheTVDB) say what a title is. The library goes by folder names, which often don't have a number
in them, so INDEX remembers which folder belongs to which number."""
import json
import logging
import re
import threading
import time

from . import arrs, db, discover, library

log = logging.getLogger("tellynest")
EVERY, LOOK = 60, 600
WAIT_EPISODES = 90                      # a new series: how long Sonarr may take to fetch its episodes before the next try
INDEX = {}                              # {key: {lib, libkey, id, file, watched, out, tmdb, seasons: {n: [files, episodes out, watched]}, ended}}
_look, _soon, _busy = {"at": 0}, threading.Event(), threading.Lock()
SAID = {"queued": "Requested", "requested": "Requested", "downloading": "Requested, looking for a download", "partly": "Partly downloaded",
        "available": "Downloaded, it'll be in the library shortly", "failed": "The request didn't go through"}
OPEN = ("queued", "requested", "downloading", "partly")


def conns(kind=None):
    """The connected ones for films or series, the ordinary one before the 4K one. Nothing where the server's own jobs do this."""
    if arrs.host_jobs():
        return {}
    app = {"film": "radarr", "show": "sonarr"}.get(kind)
    have = arrs._arrs()
    return {k: have[k] for k, (a, _) in arrs.KINDS.items() if k in have and (not app or a == app)}


def app_name(kind):
    return "Radarr" if kind == "film" else "Sonarr"


# ---------- what they have ----------
def _canon(x, kind):
    n = x.get("tmdbId" if kind == "film" else "tvdbId")
    return f"film:tmdb:{n}" if n and kind == "film" else f"show:tvdb:{n}" if n else None


def _entry(lib, x, kind):
    e = {"lib": lib, "id": x["id"], "libkey": arrs._key_of(x, kind), "watched": bool(x.get("monitored")), "tmdb": x.get("tmdbId") or 0, "profile": x.get("qualityProfileId")}
    if kind == "film":
        return e | {"file": bool(x.get("hasFile")), "out": bool(x.get("isAvailable"))}
    st = {s["seasonNumber"]: s for s in x.get("seasons") or []}
    e["seasons"] = {n: [(s.get("statistics") or {}).get("episodeFileCount", 0), (s.get("statistics") or {}).get("episodeCount", 0), bool(s.get("monitored")),
                        (s.get("statistics") or {}).get("totalEpisodeCount", 0)] for n, s in st.items()}
    return e | {"file": any(v[0] for v in e["seasons"].values()), "out": True, "ended": bool(x.get("ended"))}


def look(have=None):
    """Everything Radarr and Sonarr know about, every ten minutes"""
    new, whole = {}, True
    for lib, arr in (have or conns()).items():
        kind = "film" if arrs.KINDS[lib][0] == "radarr" else "show"
        try:
            for x in arr.call("movie" if kind == "film" else "series", timeout=120) or []:
                if k := _canon(x, kind):
                    new.setdefault(k, []).append(_entry(lib, x, kind))
        except arrs.Fail as e:
            whole = False
            log.info("requests: %s", e)
    if whole:
        INDEX.clear()
    INDEX.update(new)
    _look["at"] = time.time()


def _one(arr, lib, key):
    """This title as that Radarr or Sonarr has it now, or None"""
    kind, _, n = key.split(":")
    got = arr.call("movie" if kind == "film" else "series", params={"tmdbId" if kind == "film" else "tvdbId": n}) or []
    x = next((x for x in got if _canon(x, kind) == key), None)
    was = [e for e in INDEX.get(key, []) if e["lib"] != lib]
    if x:
        was.append(_entry(lib, x, kind))
    if was:
        INDEX[key] = was
    else:
        INDEX.pop(key, None)
    return x


def same(c, key):
    """Every name the library could have this title under"""
    out = {key} | {e["libkey"] for e in INDEX.get(key, [])}
    kind, by, n = (key.split(":", 2) + ["", ""])[:3]
    tmdb = {int(n)} if by == "tmdb" and n.isdigit() else set()
    if by == "tvdb" and n.isdigit():
        tmdb |= {r["tmdb"] for r in c.execute("SELECT tmdb FROM tvids WHERE tvdb=?", (int(n),))} | {e["tmdb"] for e in INDEX.get(key, [])}
    for t in tmdb - {0}:
        out |= {r["key"] for r in c.execute("SELECT key FROM credited WHERE tmdb=? AND key LIKE ?", (t, kind + ":%"))}
    return out


def here(c, libs):
    """A function that says which title in these libraries an item is: {id, key} or None"""
    rows = c.execute("""SELECT t.id, t.key, t.kind, x.tmdb FROM titles t LEFT JOIN credited x ON x.key=t.key
                        WHERE EXISTS(SELECT 1 FROM files WHERE title_id=t.id AND root IN (SELECT value FROM json_each(?)))""", (json.dumps(libs),)).fetchall()
    by = {r["key"]: r for r in rows}
    num = {(r["kind"], r["tmdb"]): r for r in rows if r["tmdb"]}

    def find(key, kind, tmdb):
        return by.get(key) or (num.get((kind, tmdb)) if tmdb else None) or next((by[e["libkey"]] for e in INDEX.get(key, []) if e["libkey"] in by), None)
    return find


# ---------- what the page shows ----------
def can(kind):
    return arrs.host_jobs() or bool(conns(kind))


def ask_state(key, kind, r, tid):
    """What can be asked for: "new", "more" (other seasons) or "". r: the request, tid: in this person's library"""
    if arrs.host_jobs():
        return "" if tid or r and r["state"] != "failed" else "new"
    if not conns(kind):
        return ""
    have = INDEX.get(key, [])
    if kind == "show":
        return "more" if tid or have or r and r["state"] != "failed" else "new"
    if tid or any(e["file"] or e["watched"] for e in have):
        return ""
    return "" if r and r["state"] in OPEN else "new"


def shown(key, kind, r):
    """How it's getting on: {state, said, note} from the request, or from Radarr when it was added there"""
    if r:
        said = (discover.STATES if arrs.host_jobs() else SAID).get(r["state"], "")
        return {"state": r["state"], "said": f"Requested, sending to {app_name(kind)}" if r["state"] == "queued" and not arrs.host_jobs() else said, "note": r["note"]}
    e = next((e for e in INDEX.get(key, []) if e["watched"] or e["file"]), None) if not arrs.host_jobs() else None
    if not e:
        return None
    if kind == "film":
        return {"state": "available" if e["file"] else "requested", "said": SAID["available"] if e["file"] else "Already in Radarr",
                "note": "" if e["file"] else "not found yet, still looking" if e["out"] else "it isn't out yet, and downloads when it is"}
    return {"state": "requested", "said": "Already in Sonarr", "note": ""} if not e["file"] else None


# ---------- the choices ----------
def choices(item, only=None):
    """For the box that opens on Request: the qualities, and for a series its seasons"""
    kind, key, have = item["kind"], item["key"], {k: v for k, v in conns(item["kind"]).items() if only is None or k in only}
    app = app_name(kind)
    if not have:
        raise ValueError(f"Connect {app} first, in Settings > Connections.")
    if kind == "show" and ":tvdb:" not in key:
        raise ValueError("TheTVDB doesn't have this series yet, so Sonarr can't get it.")
    opts, seasons, ended = [], {}, False
    for lib, arr in have.items():
        profiles = {p["id"]: p["name"] for p in arr.call("qualityprofile") or []}
        x = _one(arr, lib, key)
        tail = f" ({arrs.KINDS[lib][1]})" if len(have) > 1 else ""
        if x:
            opts.append({"v": f"{lib}:0", "name": f"{profiles.get(x.get('qualityProfileId'), 'As it is')}, as set in {arrs.KINDS[lib][1]}", "set": True})
        else:
            opts += [{"v": f"{lib}:{i}", "name": n + tail, "set": False} for i, n in profiles.items()]
        if kind == "show":
            src = x or next(iter(arr.call("series/lookup", params={"term": "tvdb:" + key.split(":")[2]}, timeout=60) or []), None)
            if not src:
                raise ValueError("Sonarr can't find this series.")
            ended = ended or bool(src.get("ended"))
            for n, (files, out, watched, whole) in (_entry(lib, src | {"id": 0}, "show")["seasons"]).items():
                seasons.setdefault(lib, []).append({"n": n, "have": files, "of": whole, "asked": bool(x and watched and x.get("monitored"))})
    if not opts:
        raise ValueError(f"{app} has no quality profiles.")
    pick = next((o for o in opts if o["set"]), None) or next((o for o in opts if "1080" in o["name"]), opts[0])
    for l in seasons.values():
        l.sort(key=lambda s: s["n"] or 10 ** 6)
    return {"options": opts, "pick": pick["v"], "seasons": seasons, "ended": ended}


PICK = re.compile(r"(movies|movie4k|tv|tv4k):(\d{1,6})")


def ask(c, username, item, pick, seasons, more):
    """Write it down. What it is comes from the server's own list, only the choices from the browser."""
    kind, m = item["kind"], PICK.fullmatch(pick or "")
    if not m or m[1] not in conns(kind):
        raise ValueError("Pick a quality.")
    if kind == "show":
        if ":tvdb:" not in item["key"]:
            raise ValueError("TheTVDB doesn't have this series yet, so Sonarr can't get it.")
        seasons = sorted({n for n in seasons or [] if isinstance(n, int) and not isinstance(n, bool) and 0 <= n < 10000})
        if not seasons and not more:
            raise ValueError("Pick at least one season.")
        old = c.execute("SELECT a.seasons, a.lib FROM asks a JOIN requests r ON r.key=a.key WHERE a.key=? AND r.state='queued'", (item["key"],)).fetchone()
        if old and old["lib"] == m[1]:                 # asked twice before the first one was sent: both count
            seasons = sorted(set(seasons) | set(json.loads(old["seasons"])))
    now = int(time.time())
    c.execute("INSERT INTO requests VALUES(?,?,?,?,?,?,'queued','',?) ON CONFLICT(key) DO UPDATE SET state='queued', note='', username=excluded.username, at=excluded.at",
              (item["key"], kind, item["tmdb"], item.get("tvdb"), item["title"], username, now))
    c.execute("INSERT OR REPLACE INTO asks VALUES(?,?,?,?,?,?)", (item["key"], m[1], int(m[2]), json.dumps(seasons or []), int(bool(more)), now))


def send_now(key, wait=6):
    """Wake the thread, and give it a moment so the page can say what happened"""
    _soon.set()
    end = time.time() + wait
    while True:
        with db.conn() as c:
            r = c.execute("SELECT state, note FROM requests WHERE key=?", (key,)).fetchone()
        if not r or r["state"] != "queued" or r["note"] or time.time() > end:
            return r
        time.sleep(0.3)


# ---------- sending ----------
class No(Exception):
    """It can't be done, and asking again won't help"""


def _root(arr, lib):
    roots = arr.call("rootfolder") or []
    ok = [r for r in roots if r.get("accessible", True)]
    if not ok:
        raise No(f"{arr.name} has no folder to put it in. Add one in {arr.name} under Settings > Media Management.")
    return next((r["path"] for r in ok if r["path"].rstrip("/").rsplit("/", 1)[-1] == lib), ok[0]["path"])


def _profile(arr, n):
    if n not in [p["id"] for p in arr.call("qualityprofile") or []]:
        raise No("That quality isn't there any more. Ask again and pick another.")
    return n


def _film(arr, lib, key, a):
    x = _one(arr, lib, key)
    if not x:
        n = key.split(":")[2]
        d = arr.call("movie/lookup/tmdb", params={"tmdbId": n}, timeout=60)
        if not d or not d.get("title"):
            raise No("Radarr can't find this film.")
        d.pop("id", None)
        arr.call("movie", d | {"qualityProfileId": _profile(arr, a["profile"]), "rootFolderPath": _root(arr, lib), "monitored": True, "minimumAvailability": "released",
                               "addOptions": {"searchForMovie": True, "monitor": "movieOnly"}}, timeout=60)
    elif not x.get("hasFile"):
        if not x.get("monitored"):
            arr.call(f"movie/{x['id']}", x | {"monitored": True}, "PUT")
        arr.call("command", {"name": "MoviesSearch", "movieIds": [x["id"]]})


def _show(arr, lib, key, a):
    want, x = set(json.loads(a["seasons"])), _one(arr, lib, key)
    if not x:
        d = next(iter(arr.call("series/lookup", params={"term": "tvdb:" + key.split(":")[2]}, timeout=60) or []), None)
        if not d or _canon(d, "show") != key:
            raise No("Sonarr can't find this series.")
        d.pop("id", None)
        for s in d.get("seasons") or []:
            s["monitored"] = s["seasonNumber"] in want
        # nothing is searched for yet: first the seasons are checked, below
        arr.call("series", d | {"qualityProfileId": _profile(arr, a["profile"]), "rootFolderPath": _root(arr, lib), "monitored": True, "seasonFolder": True, "monitorNewItems": "all" if a["more"] else "none",
                                "addOptions": {"monitor": "skip", "searchForMissingEpisodes": False, "searchForCutoffUnmetEpisodes": False}}, timeout=60)
        x = _one(arr, lib, key)
        if not x:
            raise arrs.Fail("Sonarr hasn't added it yet.")
    eps, end = [], time.time() + WAIT_EPISODES
    while not (eps := arr.call("episode", params={"seriesId": x["id"]}, timeout=60) or []) and time.time() < end:
        time.sleep(2)
    x = arr.call(f"series/{x['id']}")
    gone = want - {s["seasonNumber"] for s in x.get("seasons") or []}
    if gone and gone == want and not a["more"]:
        raise No("Sonarr doesn't have that season.")
    if want and not eps:
        raise arrs.Fail("Sonarr is still fetching the episodes.")
    was_on = bool(x.get("monitored"))
    for s in x.get("seasons") or []:                   # a series that was switched off had none of these on the go: only what's picked now
        s["monitored"] = s["seasonNumber"] in want or was_on and bool(s.get("monitored"))
    x["monitored"] = True
    if a["more"]:
        x["monitorNewItems"] = "all"
    arr.call(f"series/{x['id']}", x, "PUT", timeout=60)
    ids = [e["id"] for e in eps if e.get("seasonNumber") in want and not e.get("monitored")]
    if ids:
        arr.call("episode/monitor", {"episodeIds": ids, "monitored": True}, "PUT")
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    for n in sorted(want):
        if any(e["seasonNumber"] == n and not e.get("hasFile") and (e.get("airDateUtc") or "9") <= now for e in eps):
            arr.call("command", {"name": "SeasonSearch", "seriesId": x["id"], "seasonNumber": n})
    _one(arr, lib, key)


def _set(key, state, note=""):
    with db.conn() as c:
        was = c.execute("SELECT state, title FROM requests WHERE key=?", (key,)).fetchone()
        c.execute("UPDATE requests SET state=?, note=? WHERE key=?", (state, str(note)[:200], key))
        if was and was["state"] != state and state in ("available", "failed"):
            from . import petitions
            petitions.moved(c, key, was["title"], state, str(note)[:200])


def _queue():
    with db.conn() as c:
        return [dict(r) for r in c.execute("""SELECT r.key, r.kind, r.state, r.note, r.at, a.lib, a.profile, a.seasons, a.more FROM requests r JOIN asks a ON a.key=r.key
                                              WHERE r.state NOT IN ('available', 'failed') ORDER BY r.at""")]


def process():
    """Send what's waiting, and see how the rest is getting on. True when something new was downloaded."""
    arrived = False
    with _busy:
        have = conns()
        for a in _queue():
            arr = have.get(a["lib"])
            if not arr:
                _set(a["key"], a["state"], f"{arrs.KINDS[a['lib']][1]} isn't connected any more")
                continue
            try:
                if a["state"] == "queued":
                    (_film if a["kind"] == "film" else _show)(arr, a["lib"], a["key"], a)
                    with db.conn() as c:               # not if it was asked again in the meantime: then it's sent again
                        c.execute("UPDATE requests SET state='requested', note='' WHERE key=? AND EXISTS(SELECT 1 FROM asks WHERE key=? AND seasons=? AND lib=?)", (a["key"], a["key"], a["seasons"], a["lib"]))
                    log.info("requests: %s was sent to %s", a["key"], arr.name)
                    if a["kind"] == "film":
                        _one(arr, a["lib"], a["key"])
                else:
                    arrived |= _follow(arr, a)
            except No as e:
                _set(a["key"], "failed", e)
            except arrs.Fail as e:
                if getattr(e, "code", 0) in (400, 401, 403, 404, 405, 409):
                    _set(a["key"], "failed", e)
                else:
                    _set(a["key"], a["state"], f"{e} Tellynest keeps trying." if a["state"] == "queued" else "")
            except Exception:
                log.exception("request %s", a["key"])
                _set(a["key"], "failed", "something went wrong, see the log")
    return arrived


def _follow(arr, a):
    x = _one(arr, a["lib"], a["key"])
    if not x:
        _set(a["key"], "failed", f"it was taken out of {arr.name}")
        return False
    e = _entry(a["lib"], x, a["kind"])
    if a["kind"] == "film":
        _set(a["key"], "available" if e["file"] else "downloading" if e["out"] else "requested", "" if e["file"] or e["out"] else "it isn't out yet, and downloads when it is")
        return e["file"]
    files = sum(v[0] for v in e["seasons"].values())
    mine = [e["seasons"][n] for n in json.loads(a["seasons"]) if n in e["seasons"]]
    got, out, whole = (sum(v[i] for v in mine) for i in (0, 1, 3))
    if not mine:
        state, note = "available" if files else "requested", ""
    elif got and got >= whole:
        state, note = "available", ""
    elif got:
        state, note = "partly", f"{got} of {whole} episodes"
    else:
        state, note = ("downloading", "") if out else ("requested", "it hasn't started yet, and downloads as it airs")
    _set(a["key"], state, note)
    return bool(files) and (state, note) != (a["state"], a["note"])


def run_forever(stop):
    if arrs.host_jobs():
        return
    while not stop.is_set():
        _soon.clear()
        try:
            if conns():
                if time.time() - _look["at"] > LOOK:
                    look()
                if process():
                    library.scan()                     # so it shows up, and whoever asked is told
        except Exception:
            log.exception("requests")
        _soon.wait(EVERY)
