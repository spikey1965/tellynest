"""0.61: Connect Sportarr. Its address and API key, typed once, bring over the leagues, teams and badges, the games it knows are coming up,
and the IPTV provider set up in it.

The address and key are kept in /config/sportarr.json (only readable by Tellynest, never in a backup, never sent back to the browser).
Only looks things up in Sportarr: nothing is added, monitored or searched there. A server whose own jobs already copy Sportarr's lists
(tools/sport_leagues.py) has a file called host-jobs in /config: then none of this runs, so the two never write the same files."""
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import arrs, db, mysports

log = logging.getLogger("tellynest")
ID = mysports.ID
DAY = 86400
FEW = 50                    # fewer leagues than this isn't a real answer: keep yesterday's
state = {"at": 0, "error": None}
_wake, _save_lock, _work = threading.Event(), threading.Lock(), threading.Lock()


def _file():
    return os.path.join(db.DATA, "sportarr.json")


def load():
    try:
        with open(_file()) as f:
            d = json.load(f)
        return d if isinstance(d, dict) and arrs.URL.fullmatch(d.get("url", "")) and arrs.KEY.fullmatch(d.get("key", "")) else {}
    except (OSError, ValueError, TypeError):
        return {}


def status():
    have = load()
    n = len(mysports._read("leagues.json", {}).get("leagues", []))
    return {"host": arrs.host_jobs(), "url": have.get("url", ""), "key": bool(have), "leagues": n if have else 0, "at": state["at"], "error": state["error"]}


def _get(have, path, most=20_000_000, timeout=30):
    r = urllib.request.Request(have["url"].rstrip("/") + path, headers={"X-Api-Key": have["key"], "Accept": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=timeout) as f:
            raw = f.read(most + 1)
        if len(raw) > most:
            raise arrs.Fail("Sportarr's list is too big to read.")
        return json.loads(raw)
    except urllib.error.HTTPError as e:
        raise arrs.Fail(f"Sportarr said {e.code}" + (" (is the API key right?)" if e.code == 401 else "") + ".") from None
    except (OSError, ValueError) as e:
        raise arrs.Fail(f"Sportarr didn't answer ({type(e).__name__}).") from None


def _asked(url, key):
    """The address and key to use: an empty key means the one kept for that address."""
    if arrs.host_jobs():
        raise PermissionError("This server's own jobs look after Sportarr here.")
    url, key, kept = arrs._clean_url(url), (key or "").strip(), load()
    if not url:
        raise ValueError("Type its address first.")
    if not key and kept.get("url") == url:
        key = kept["key"]
    if not arrs.KEY.fullmatch(key):
        raise ValueError("Paste its API key (Settings > General in Sportarr).")
    return {"url": url, "key": key}


def test(url, key):
    try:
        have = _asked(url, key)
        s = _get(have, "/api/system/status", timeout=15)
    except (ValueError, arrs.Fail) as e:
        return {"ok": False, "said": str(e)}
    if not isinstance(s, dict) or str(s.get("appName")).lower() != "sportarr":
        return {"ok": False, "said": f"That's {(s.get('appName') if isinstance(s, dict) else '') or 'something else'}, not Sportarr."}
    return {"ok": True, "said": f"Connected to Sportarr {s.get('version', '')}".strip() + "."}


def _write(name, data, mode=0o600):
    p = os.path.join(db.DATA, name)
    fd = os.open(p + ".part", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(p + ".part", p)


def save(url, key):
    """Keep the connection and fetch its lists. An empty address forgets it (the lists already fetched stay)."""
    if arrs.host_jobs():
        raise PermissionError("This server's own jobs look after Sportarr here.")
    with _save_lock:
        if not (url or "").strip():
            if os.path.exists(_file()):
                os.unlink(_file())
            state.update(at=0, error=None)
            return status()
        have = _asked(url, key)
        if not (t := test(have["url"], have["key"]))["ok"]:
            raise ValueError(t["said"])
        _write("sportarr.json", have)
    try:
        refresh()                       # now, so the leagues are there when the page is next opened
    except arrs.Fail as e:
        state["error"] = str(e)
    _wake.set()
    return status()


# ---------- leagues, teams and coming games ----------
def _https(u):
    return u if isinstance(u, str) and u.startswith("https://") and len(u) < 600 else ""


def _teams(have, ids):
    """Fetch these leagues' teams. One that doesn't answer keeps what it had."""
    known, n = dict(mysports._read("league_teams.json", {})), 0
    for i in ids:
        try:
            got = _get(have, f"/api/leagues/external/{i}/teams")
        except arrs.Fail:
            continue
        rows = {}
        for t in got if isinstance(got, list) else []:
            if isinstance(t, dict) and (name := str(t.get("strTeam") or "").strip()):
                rows[name] = {"name": name[:120], "badge": _https(t.get("strTeamBadge")), "tsdb": str(t["tsdbId"]) if str(t.get("tsdbId") or "").isdigit() else ""}
        known[i] = {"at": int(time.time()), "teams": sorted(rows.values(), key=lambda t: t["name"].lower())[:400]}
        n += 1
    if n:
        _write("league_teams.json", known)
    return n


def _events(have, now):
    """Coming games in the leagues that are in Sportarr itself (other leagues' come from TheSportsDB, sportart.py)"""
    out = []
    for e in _get(have, "/api/events", 60_000_000, 60):
        try:
            at = int(__import__("calendar").timegm(time.strptime(str(e["eventDate"])[:19], "%Y-%m-%dT%H:%M:%S")))
        except (KeyError, TypeError, ValueError):
            continue
        if now - DAY < at < now + 90 * DAY and e.get("title") and e.get("leagueName"):
            out.append({"league": str(e["leagueName"])[:120], "name": str(e["title"])[:120], "start": at, "timed": at % DAY != 0,
                        "home": str(e.get("homeTeamName") or "")[:80], "away": str(e.get("awayTeamName") or "")[:80]})
    _write("sportarr_events.json", {"at": now, "events": out[:3000]})


def refresh():
    """The league list, the teams people follow, and the coming games"""
    have, now = load(), int(time.time())
    if not have or arrs.host_jobs():
        return
    with _work:
        got = _get(have, "/api/leagues/all")
        rows = [{"id": x["idLeague"], "name": x["strLeague"].strip()[:120], "sport": str(x.get("strSport") or "")[:40], "badge": _https(x.get("strBadge")), "teams": x.get("strSportFormat") == "TeamvsTeam"}
                for x in (got if isinstance(got, list) else []) if isinstance(x, dict) and ID.fullmatch(str(x.get("idLeague"))) and str(x.get("strLeague") or "").strip() and not x["strLeague"].startswith("_")]
        if len(rows) < FEW:
            raise arrs.Fail(f"Sportarr only listed {len(rows)} leagues, so the old list was kept.")
        _write("leagues.json", {"at": now, "leagues": sorted(rows, key=lambda x: x["name"].lower())})
        old, known = now - 7 * DAY, mysports._read("league_teams.json", {})
        _teams(have, [i for i in dict.fromkeys([*mysports.followed_ids(), *known]) if ID.fullmatch(i) and known.get(i, {}).get("at", 0) < old][:60])
        try:
            _events(have, now)
        except (arrs.Fail, TypeError, AttributeError):
            log.info("Sportarr: its coming games couldn't be read")
        state.update(at=now, error=None)


def wanted_once():
    """The teams someone opened a league for (mysports.teams writes teams-wanted.json)"""
    have, p = load(), os.path.join(db.DATA, "teams-wanted.json")
    if not have or not os.path.exists(p):
        return 0
    with _work:
        want = [i for i in mysports._read("teams-wanted.json", []) if isinstance(i, str) and ID.fullmatch(i)][:20]
        n = _teams(have, want)
        os.unlink(p)
        return n


def poke():
    _wake.set()


def run_forever(stop):
    if arrs.host_jobs():
        return
    tried = 0
    while not stop.is_set():
        try:
            if load():
                wanted_once()
                now = time.time()
                if now - max(state["at"], mysports._read("leagues.json", {}).get("at", 0) if not state["error"] else 0) > DAY and now - tried > 600:
                    tried = now
                    refresh()
        except arrs.Fail as e:
            state["error"] = str(e)
        except Exception:
            log.exception("Sportarr")
        _wake.wait(60)
        _wake.clear()


# ---------- the IPTV provider ----------
def _host(u):
    try:
        return urllib.parse.urlsplit(u).netloc.rpartition("@")[2].lower()
    except ValueError:
        return ""


def _sources(have):
    got = _get(have, "/api/iptv/sources")
    return [s for s in got if isinstance(s, dict) and s.get("url")] if isinstance(got, list) else []


def _same_source(s):
    """Is this provider login already in Tellynest? Adding it twice would list every channel twice and count its connections twice."""
    from tnlive import db as tdb
    with tdb.conn() as c:
        for r in c.execute("SELECT * FROM sources WHERE kind!='manual'"):
            if _host(r["url"]) == _host(s["url"]) and (r["username"] == (s.get("username") or "") if r["kind"] == "xtream" else r["url"] == s["url"]):
                return r["name"]
    return None


def iptv():
    """The providers in Sportarr, without their logins"""
    have = load()
    if not have:
        raise ValueError("Connect Sportarr first.")
    return [{"id": s["id"], "name": str(s.get("name") or "IPTV")[:60], "kind": "xtream" if str(s.get("type")).lower() == "xtream" else "m3u", "server": _host(s["url"]),
             "max": s.get("maxStreams") or 0, "have": _same_source(s)} for s in _sources(have)]


def _password(have, s):
    """Sportarr doesn't give the password itself, but its channel addresses hold it: /live/<user>/<password>/<number>.ts"""
    user = s.get("username") or ""
    ways = {user, urllib.parse.quote(user, safe="")} - {""}
    if not ways:
        return None
    rx = re.compile("/(?:" + "|".join(map(re.escape, ways)) + r")/([^/?#]+)/[^/]+$")
    for ch in _get(have, "/api/iptv/channels", 200_000_000, 90):
        if isinstance(ch, dict) and ch.get("sourceId") == s["id"] and _host(ch.get("streamUrl") or "") == _host(s["url"]):
            if m := rx.search(urllib.parse.urlsplit(ch["streamUrl"]).path):
                return urllib.parse.unquote(m[1])
    return None


def _ask_provider(url, user, password):
    """The provider's own word on the login: how many connections it allows. Raises ValueError when it says no."""
    q = urllib.parse.urlencode({"username": user, "password": password})
    r = urllib.request.Request(url.rstrip("/") + "/player_api.php?" + q, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(r, timeout=20) as f:
            u = json.loads(f.read(2_000_000)).get("user_info") or {}
    except (OSError, ValueError, AttributeError):
        raise ValueError("The IPTV provider didn't answer, so nothing was added. Try again in a minute.") from None       # never the address: it has the login in it
    if str(u.get("auth", 1)) == "0" or str(u.get("status") or "Active").lower() != "active":
        raise ValueError("The IPTV provider says that login isn't active, so nothing was added.")
    return int(u["max_connections"]) if str(u.get("max_connections") or "").isdigit() else 0


def add_iptv(sid):
    """Copy one provider from Sportarr into the Live TV add-on. Its channels arrive switched off, to choose from."""
    have = load()
    if not have:
        raise ValueError("Connect Sportarr first.")
    s = next((x for x in _sources(have) if x["id"] == sid), None)
    if not s:
        raise ValueError("That provider isn't in Sportarr any more.")
    if name := _same_source(s):
        raise ValueError(f"You already have that one, as {name}.")
    url, name, most = str(s["url"]).strip(), str(s.get("name") or "IPTV").strip()[:60] or "IPTV", int(s.get("maxStreams") or 0)
    if not url.startswith(("http://", "https://")):
        raise ValueError("Its address in Sportarr isn't a web address.")
    kind, user, password = ("xtream" if str(s.get("type")).lower() == "xtream" else "m3u"), str(s.get("username") or ""), ""
    if kind == "xtream":
        password = _password(have, s)
        if not password:
            raise ValueError("Sportarr didn't have the login for that one. Add it by hand under Sources.")
        most = _ask_provider(url, user, password) or most
    guides = _guides(have, s, kind, url, user, password)          # asked for first: nothing is half done if Sportarr stops answering
    from tnlive import addon
    addon.add_source(name, kind, url, user, password, min(most, 50))
    n = sum(1 for i, g in enumerate(guides) if addon.add_guide(f"{name} guide" + (f" {i + 1}" if i else ""), g))
    from . import live
    if on := not live.playlist_url():                             # no live TV yet: it comes from here now
        live.use_builtin(True)
    return {"name": name, "max": most, "guides": n, "on": on}


def _guides(have, s, kind, url, user, password):
    """The TV guide that goes with a provider: the one set for it in Sportarr, else an Xtream provider's own"""
    try:
        got = [str(e["url"]).strip() for e in _get(have, "/api/epg/sources") if isinstance(e, dict) and e.get("iptvSourceId") == s["id"] and str(e.get("url")).strip().startswith(("http://", "https://"))]
    except (arrs.Fail, TypeError):
        got = []
    if kind == "xtream":            # built here from the login just checked: Sportarr's copy may have the password blanked
        got = [url.rstrip("/") + "/xmltv.php?" + urllib.parse.urlencode({"username": user, "password": password})]
    return list(dict.fromkeys(got))[:3]
