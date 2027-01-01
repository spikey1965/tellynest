"""0.53 (Stage E): Radarr and Sonarr from inside the container, for installs that don't have a server job doing it.

The address and API key of each one are kept in /config/arrs.json (only readable by Tellynest, never in a backup, never sent
back to the browser). With that file, every minute: what's downloading (queue.json, for the badges) and "Find a new copy" jobs
from Settings > Reports; every 6 hours: descriptions, posters and episode names (metadata.json).

An install whose server already runs tools/arr_queue.py, fixes.py and import_metadata.py has a file called host-jobs in /config:
then nothing here runs and the settings can't be saved, so the two never do the same job twice."""
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import db, library, reports

log = logging.getLogger("tellynest")
KINDS = {"movies": ("radarr", "Radarr"), "movie4k": ("radarr", "Radarr 4K"), "tv": ("sonarr", "Sonarr"), "tv4k": ("sonarr", "Sonarr 4K")}
URL = re.compile(r"https?://[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?(:\d{1,5})?(/[A-Za-z0-9._~/-]*)?")
KEY = re.compile(r"[A-Za-z0-9]{20,64}")
EVERY, DETAILS = 60, 6 * 3600
_save = threading.Lock()
_soon = threading.Event()               # saved new settings: look again now


def _file():
    return os.path.join(db.DATA, "arrs.json")


def host_jobs():
    return os.path.exists(os.path.join(db.DATA, "host-jobs"))


def load():
    try:
        with open(_file()) as f:
            d = json.load(f)
        return {k: v for k, v in d.items() if k in KINDS and isinstance(v, dict) and URL.fullmatch(v.get("url", "")) and KEY.fullmatch(v.get("key", ""))}
    except (OSError, ValueError, AttributeError):
        return {}


def status():
    """For the settings page: the addresses, and only whether a key is kept, never the key."""
    have = load()
    return {"host": host_jobs(), "arrs": {k: {"name": n, "app": a, "url": have.get(k, {}).get("url", ""), "key": k in have} for k, (a, n) in KINDS.items()}}


def _clean_url(u):
    u = (u or "").strip().rstrip("/")
    if u and not URL.fullmatch(u):
        raise ValueError("Type the address like http://192.168.1.20:7878, with nothing after it.")
    return u


def save(new):
    """{kind: {url, key}}. An empty key keeps the one already kept for that address; an empty address forgets that one."""
    if host_jobs():
        raise PermissionError("This server's own jobs look after Radarr and Sonarr here.")
    if not isinstance(new, dict) or not set(new) <= set(KINDS):
        raise ValueError("That isn't one of the connections.")
    with _save:
        have = load()
        for k, v in new.items():
            if not isinstance(v, dict):
                raise ValueError("That connection isn't right.")
            url, key = _clean_url(v.get("url")), str(v.get("key") or "").strip()
            if not url:
                have.pop(k, None)
                continue
            if not key:
                key = have.get(k, {}).get("key", "")
            if not KEY.fullmatch(key):
                raise ValueError(f"{KINDS[k][1]}: paste its API key (Settings > General in {KINDS[k][0].capitalize()}).")
            have[k] = {"url": url, "key": key}
        tmp = _file() + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(have, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, _file())
    _soon.set()
    return status()


def test(kind, url, key):
    """Ask it who it is. Returns {"ok", "said"}; never raises for a connection that doesn't work."""
    if host_jobs():
        raise PermissionError("This server's own jobs look after Radarr and Sonarr here.")
    if kind not in KINDS:
        raise ValueError("That isn't one of the connections.")
    url, key = _clean_url(url), (key or "").strip()
    if not url:
        raise ValueError("Type its address first.")
    if not key:
        kept = load().get(kind, {})
        key = kept.get("key", "") if kept.get("url") == url else ""
    if not KEY.fullmatch(key):
        return {"ok": False, "said": "Paste its API key first."}
    try:
        s = Arr(url, key, KINDS[kind][1]).call("system/status")
    except Fail as e:
        return {"ok": False, "said": str(e)}
    app = str((s or {}).get("appName") or "").lower()
    if app != KINDS[kind][0]:
        return {"ok": False, "said": f"That's {s.get('appName') or 'something else'}, not {KINDS[kind][0].capitalize()}."}
    return {"ok": True, "said": f"Connected to {s.get('appName')} {s.get('version', '')}".strip() + "."}


class Fail(Exception):
    pass


class Arr:
    def __init__(self, url, key, name):
        self.base, self.key, self.name = url.rstrip("/") + "/api/v3/", key, name

    def call(self, path, body=None, method=None, params=None, timeout=30):
        url = self.base + path + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method or ("POST" if body is not None else "GET"),
                                     headers={"X-Api-Key": self.key, "Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw.strip() else None
        except urllib.error.HTTPError as e:
            if method == "DELETE" and e.code == 404:
                return None
            why = ""
            if e.code == 400:                          # 0.76: its own words for what's wrong with a request
                try:
                    said = json.loads(e.read(20000))
                    why = ", ".join(str(x.get("errorMessage") or "") for x in said if isinstance(x, dict)) if isinstance(said, list) else str(said.get("message") or "")
                except (OSError, ValueError, AttributeError):
                    pass
            f = Fail(f"{self.name} said {e.code}" + (" (is the API key right?)" if e.code == 401 else f": {why[:150]}" if why else ""))
            f.code = e.code
            raise f from None
        except (OSError, ValueError) as e:
            raise Fail(f"{self.name} didn't answer ({e.__class__.__name__}).") from None


def _arrs():
    return {k: Arr(v["url"], v["key"], KINDS[k][1]) for k, v in load().items()}


def _key_of(item, kind):
    """The library's own key for a film or show, from its folder name, so it matches whatever the scan made."""
    p = str(item.get("path") or "").rstrip("/")
    if p:
        return library.parse_folder(os.path.basename(p), kind)[0]
    return f"film:tmdb:{item['tmdbId']}" if kind == "film" else f"show:tvdb:{item['tvdbId']}"


# ---------- every minute: the download queue ----------
def _seconds(s):
    m = re.fullmatch(r"(?:(\d+)\.)?(\d+):(\d+):(\d+)(?:\.\d+)?", s or "")
    return int(m.group(1) or 0) * 86400 + int(m.group(2)) * 3600 + int(m.group(3)) * 60 + int(m.group(4)) if m else None


def _state(r):
    status, tracked = (r.get("status") or "").lower(), (r.get("trackedDownloadState") or "").lower()
    if tracked in ("importblocked", "importfailed") or (r.get("trackedDownloadStatus") or "").lower() == "error" and tracked != "downloading":
        return "stuck"
    if tracked in ("failed", "failedpending") or status == "failed":
        return "failed"
    if tracked in ("importpending", "importing", "imported") or status == "completed":
        return "importing"
    if status == "downloading":
        return "downloading"
    return "waiting"


def queue_once(arrs):
    items, wanted, names = [], [], {}          # names: the library's key and the one with the number in it (0.76)
    def key_of(x, kind):
        k, n = _key_of(x, kind), x.get("tmdbId" if kind == "film" else "tvdbId")
        if n:
            names[k] = f"film:tmdb:{n}" if kind == "film" else f"show:tvdb:{n}"
        return k
    for lib, arr in arrs.items():
        film = KINDS[lib][0] == "radarr"
        d = arr.call("queue", params={"pageSize": 1000, **({"includeMovie": "true"} if film else {"includeSeries": "true", "includeEpisode": "true"})})
        for r in (d or {}).get("records", []):
            what = r.get("movie") if film else r.get("series")
            if not what:
                continue
            ep = r.get("episode") or {}
            items.append({"key": key_of(what, "film" if film else "show"), "lib": lib, "s": None if film else ep.get("seasonNumber", r.get("seasonNumber")),
                          "e": None if film else ep.get("episodeNumber"), "state": _state(r), "id": str(r.get("downloadId") or r.get("id")),
                          "size": int(r.get("size") or 0), "left": int(r.get("sizeleft") or 0), "secs": _seconds(r.get("timeleft"))})
        d = arr.call("wanted/missing", params={"pageSize": 5000, "monitored": "true", **({} if film else {"includeSeries": "true"})})
        found = {}
        for r in (d or {}).get("records", []):
            if film and not r.get("isAvailable"):
                continue
            what = r if film else r.get("series")
            if not what:
                continue
            k = key_of(what, "film" if film else "show")
            found[k] = found.get(k, 0) + 1
        wanted += [{"key": k, "lib": lib, "n": n} for k, n in found.items()]
    p = os.path.join(db.DATA, "queue.json")
    with open(p + ".tmp", "w") as f:
        json.dump({"made": int(time.time()), "items": items, "missing": wanted, "names": names}, f, separators=(",", ":"))
    os.replace(p + ".tmp", p)


# ---------- every minute: "Find a new copy" and "Search again" ----------
def _same(arr_path, job):
    """The arr sees the files under its own folders, so compare what's under the library folder."""
    if not arr_path:
        return False
    rel = os.path.relpath(job["path"], os.path.join(library.MEDIA, library.folder(job["root"])))
    return arr_path.replace("\\", "/").rstrip("/").endswith("/" + rel)


def fix_one(arr, job):
    kind, _, num = job["key"].split(":", 2)
    p = {"file_id": None, "grab": None}
    if kind == "film":
        ms = arr.call("movie", params={"tmdbId": num}) if num.isdigit() and job["key"].startswith("film:tmdb:") else arr.call("movie")
        ms = [m for m in ms or [] if _key_of(m, "film") == job["key"] or str(m.get("tmdbId")) == num]
        if not ms:
            raise Fail(f"{arr.name} doesn't have this film.")
        m = ms[0]
        mf = m.get("movieFile") or {}
        if _same(mf.get("path"), job):
            p["file_id"], p["file_kind"] = mf["id"], "moviefile"
        hist = arr.call("history/movie", params={"movieId": m["id"]}) or []
        search = {"name": "MoviesSearch", "movieIds": [m["id"]]}
    else:
        ss = arr.call("series", params={"tvdbId": num}) if num.isdigit() and job["key"].startswith("show:tvdb:") else arr.call("series")
        ss = [s for s in ss or [] if _key_of(s, "show") == job["key"] or str(s.get("tvdbId")) == num]
        if not ss:
            raise Fail(f"{arr.name} doesn't have this show.")
        s = ss[0]
        files = arr.call("episodefile", params={"seriesId": s["id"]}) or []
        ef = next((f for f in files if _same(f.get("path"), job)), None)
        eps = arr.call("episode", params={"seriesId": s["id"]}) or []
        if ef:
            p["file_id"], p["file_kind"] = ef["id"], "episodefile"
            mine = [e for e in eps if e.get("episodeFileId") == ef["id"]]
        else:
            mine = [e for e in eps if e.get("seasonNumber") == job["season"] and e.get("episodeNumber") == job["ep"]]
        if not mine:
            raise Fail(f"{arr.name} doesn't know that episode.")
        hist = arr.call("history/series", params={"seriesId": s["id"], "episodeId": mine[0]["id"]}) or []
        search = {"name": "EpisodeSearch", "episodeIds": [e["id"] for e in mine]}
    if p["file_id"]:
        imports = sorted((h for h in hist if h.get("eventType") == "downloadFolderImported"), key=lambda h: h.get("date", ""), reverse=True)
        dl = imports[0].get("downloadId") if imports else None
        grabs = sorted((h for h in hist if dl and h.get("eventType") == "grabbed" and h.get("downloadId") == dl), key=lambda h: h.get("date", ""), reverse=True)
        p["grab"] = grabs[0] if grabs else None
    said = []
    if job["what"] == "replace":
        if p["file_id"]:
            arr.call(f"{p['file_kind']}/{p['file_id']}", method="DELETE")
            said.append("removed the old file")
        else:
            said.append(f"{arr.name} already had a different file, so nothing was removed")
        if p["grab"]:
            arr.call(f"history/failed/{p['grab']['id']}", body={})
            said.append(f"blocked {p['grab'].get('sourceTitle') or 'that release'}")
    arr.call("command", body=search)
    said.append(f"{arr.name} is searching")
    s = ", ".join(said)
    return s[:1].upper() + s[1:] + "."


def fixes_once(arrs):
    jobs = reports.pending()
    out = []
    for j in jobs:
        arr = arrs.get(j["root"])
        try:
            if not arr:
                raise Fail("Radarr or Sonarr for this library isn't connected (Settings > Connections).")
            note, ok = fix_one(arr, j), True
        except Fail as e:
            note, ok = str(e), False
        except Exception as e:                       # anything else still gets an answer, so the job doesn't hang
            note, ok = f"Something went wrong ({e.__class__.__name__}).", False
        out.append({"id": j["id"], "ok": ok, "note": note})
    if out:
        reports.done(out)


# ---------- every 6 hours: descriptions, posters and episode names ----------
def _rating(r):
    for k in ("imdb", "tmdb"):
        v = (r or {}).get(k)
        if isinstance(v, dict) and v.get("value"):
            return round(v["value"], 1)
    return round(r["value"], 1) if isinstance((r or {}).get("value"), (int, float)) and r["value"] else None


def _day(*when):
    return min((str(w)[:10] for w in when if w and str(w)[:4] > "1900"), default=None)


def _picture(images, kinds):
    for kind in kinds:
        for i in images or []:
            u = i.get("remoteUrl") or ""
            if i.get("coverType") == kind and u.startswith("https://"):
                return re.sub(r"(image\.tmdb\.org/t/p)/original/", r"\1/w780/", u)
    return ""


def _fetch(url, dst):
    if not url or os.path.exists(dst):
        return 0
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Tellynest"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = r.read(8 * 1024 * 1024)
        if not data.startswith((b"\xff\xd8", b"\x89PNG")):
            return 0
        with open(dst + ".part", "wb") as f:
            f.write(data)
        os.replace(dst + ".part", dst)
        return 1
    except (OSError, ValueError):
        return 0


def _next(eps):
    """The day the next episode airs, or None"""
    today = time.strftime("%Y-%m-%d", time.gmtime())
    return min((d for e in eps if e.get("seasonNumber") and (d := str(e.get("airDateUtc") or "")[:10]) >= today), default=None)


def _uk(titles):
    """The UK age rating, dates and description where a server job has them from TMDB (tmdb.json), the same way tools/import_metadata.py does it.
    Radarr and Sonarr have no age rating for some titles and an American one for others, and a child's profile goes by it."""
    try:
        uk = library._json("tmdb.json")
    except (OSError, ValueError):
        uk = None
    for key, d in (uk.items() if isinstance(uk, dict) else ()):
        t = titles.get(key)
        if t and isinstance(d, dict):
            for k in ("overview", "cert", "runtime", "cinema", "home"):
                t[k] = d.get(k) or t[k]
            t["rating"] = t["rating"] or d.get("rating")


def details_once(arrs):
    titles, episodes, jobs, sets = {}, [], [], []
    art = os.path.join(db.DATA, "art")
    os.makedirs(art, exist_ok=True)
    for lib, arr in arrs.items():
        if KINDS[lib][0] == "radarr":
            for m in arr.call("movie", timeout=120) or []:
                if not m.get("hasFile"):
                    continue
                key = _key_of(m, "film")
                titles.setdefault(key, {"title": m.get("title") or "", "year": m.get("year") or None, "overview": m.get("overview") or "", "genres": m.get("genres") or [],
                                        "rating": _rating(m.get("ratings")), "cert": m.get("certification") or "", "runtime": m.get("runtime") or None,
                                        "cinema": _day(m.get("inCinemas")), "home": _day(m.get("digitalRelease"), m.get("physicalRelease")),
                                        "collection": library.set_name((m.get("collection") or {}).get("title")) or None})
                jobs += [(_picture(m.get("images"), ("poster",)), key, "poster"), (_picture(m.get("images"), ("fanart",)), key, "fanart")]
            try:                                       # box sets have a picture of their own
                sets += [(_picture(x.get("images"), ("poster",)), library.set_name(x.get("title"))) for x in arr.call("collection", timeout=120) or []]
            except Fail as e:
                log.warning("box set pictures: %s", e)
        else:
            for s in arr.call("series", timeout=120) or []:
                if not (s.get("statistics") or {}).get("episodeFileCount"):
                    continue
                key = _key_of(s, "show")
                titles.setdefault(key, {"title": s.get("title") or "", "year": s.get("year") or None, "overview": s.get("overview") or "", "genres": s.get("genres") or [],
                                        "rating": _rating(s.get("ratings")), "cert": s.get("certification") or "", "runtime": s.get("runtime") or None,
                                        "cinema": None, "home": _day(s.get("firstAired")), "collection": s.get("network") or None})
                jobs += [(_picture(s.get("images"), ("poster",)), key, "poster"), (_picture(s.get("images"), ("fanart",)), key, "fanart")]
                eps = arr.call("episode", params={"seriesId": s["id"]}) or []
                titles[key]["home"] = _next(eps) or titles[key]["home"]          # the next episode's day, else when it first aired
                for e in eps:
                    episodes.append([key, e.get("seasonNumber"), e.get("episodeNumber"), e.get("title") or "", e.get("overview") or ""])
    for url, key, what in jobs:
        _fetch(url, os.path.join(art, library.art_name(key, what)))
    for url, name in sets:
        if name in {t["collection"] for t in titles.values()}:
            _fetch(url, os.path.join(art, library.set_art(name)))
    _uk(titles)
    p = os.path.join(db.DATA, "metadata.json")
    with open(p + ".part", "w") as f:
        json.dump({"titles": titles, "episodes": episodes}, f)
    os.replace(p + ".part", p)
    library.load_metadata()
    return len(titles)


def run_forever(stop):
    if host_jobs():
        return                                         # the server's own jobs do all of this
    last = 0
    while not stop.is_set():
        arrs = _arrs()
        if not arrs:
            _soon.clear()
        else:
            for what, job in (("queue", queue_once), ("fixes", fixes_once)):
                try:
                    job(arrs)
                except Fail as e:
                    log.info("arrs %s: %s", what, e)
                except Exception:
                    log.exception("arrs %s", what)
            if time.time() - last > DETAILS or _soon.is_set():
                _soon.clear()
                last = time.time()
                try:
                    log.info("arrs: details for %d titles", details_once(arrs))
                except Fail as e:
                    log.info("arrs details: %s", e)
                except Exception:
                    log.exception("arrs details")
        _soon.wait(EVERY)
        if stop.is_set():
            break
