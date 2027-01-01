"""0.72: descriptions, posters, casts and episode names without Radarr or Sonarr.

Two ways, and both only fill in what nothing else has given:
- a picture already in the film's or show's own folder (poster.jpg, folder.jpg, cover.jpg, fanart.jpg, backdrop.jpg), which needs nothing;
- TMDB, with the free key from Settings > Connections. A folder's name says what it is ("Sintel (2010)"); "{tmdb-45745}" at the end settles it.
What TMDB said is kept in /config/tmdb-info.json. Radarr's and Sonarr's own details (metadata.json) always win.

On a server with its own jobs (/config/host-jobs) nothing here runs."""
import json
import logging
import os
import re
import shutil
import threading
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor

from . import arrs, db, filmography, library, people

log = logging.getLogger("tellynest")
DAY = 86400
AGAIN, MISSING, NEW_EP = 30 * DAY, 7 * DAY, DAY           # look again: a title, one TMDB didn't know, a show with an episode it didn't have yet
APPLY = 15                                                 # seconds between putting what's found on the pages
IMG = "https://image.tmdb.org/t/p/"
LOCAL = {"poster": ("poster", "folder", "cover", "movie", "show"), "fanart": ("fanart", "backdrop", "background")}
OWNED = "EXISTS(SELECT 1 FROM files WHERE title_id=t.id AND root NOT LIKE '%:%' AND root<>'sports')"
_soon = threading.Event()
_state = {"note": ""}


def _path():
    return os.path.join(db.DATA, library.INFO)


def load():
    try:
        with open(_path()) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d):
    with open(_path() + ".part", "w") as f:
        json.dump(d, f)
    os.replace(_path() + ".part", _path())


_ask = set()                 # looked up again however recently it was, because Library Doctor asked


def again(key):
    _ask.add(key)
    _soon.set()


def poke():
    _soon.set()


def _art(key, what):
    return os.path.join(db.DATA, "art", library.art_name(key, what))


# ---------- pictures that are already in the folder ----------
def _folder(path, root):
    """The title's own folder: the first one under the library's folder."""
    base = os.path.join(library.MEDIA, library.folder(root))
    rel = os.path.relpath(path, base).split(os.sep)
    return os.path.join(base, rel[0]) if len(rel) > 1 and rel[0] != ".." else None


def local_pictures():
    """Copies poster.jpg and fanart.jpg from the media folders for titles without a picture. JPEG and PNG only."""
    n = 0
    os.makedirs(os.path.join(db.DATA, "art"), exist_ok=True)
    with db.conn() as c:
        rows = c.execute(f"SELECT t.key, f.path, f.root FROM titles t JOIN files f ON f.title_id=t.id WHERE {OWNED} AND f.root NOT LIKE '%:%' GROUP BY t.key").fetchall()
    for r in rows:
        want = [w for w in LOCAL if not os.path.exists(_art(r["key"], w))]
        d = want and _folder(r["path"], r["root"])
        if not d:
            continue
        try:
            names = {x.lower(): x for x in os.listdir(d)}
        except OSError:
            continue
        for w in want:
            for stem in LOCAL[w]:
                got = next((names[stem + e] for e in (".jpg", ".jpeg", ".png") if stem + e in names), None)
                src = got and os.path.join(d, got)
                try:
                    if not src or os.path.islink(src) or not os.path.isfile(src) or os.path.getsize(src) > 8 * 1024 * 1024:
                        continue
                    with open(src, "rb") as f:
                        if not f.read(4).startswith((b"\xff\xd8", b"\x89PNG")):
                            continue
                    shutil.copyfile(src, _art(r["key"], w) + ".part")
                    os.replace(_art(r["key"], w) + ".part", _art(r["key"], w))
                    n += 1
                    break
                except OSError:
                    continue
    return n


# ---------- which film or show is it ----------
def _plain(s):
    s = unicodedata.normalize("NFKD", (s or "").lower().replace("&", " and ")).encode("ascii", "ignore").decode()
    return re.sub(r"^(the|a|an) ", "", re.sub(r"[^a-z0-9]+", " ", s.replace("'", "")).strip())


def _pick(rows, title, year, film):
    """The one that's surely it: the same name, and the year when the folder gives one (a year either way, they differ by country)."""
    names = ("title", "original_title") if film else ("name", "original_name")
    when = "release_date" if film else "first_air_date"
    same = [r for r in rows if _plain(title) in {_plain(r.get(n)) for n in names} - {""}]
    if year:
        near = sorted((r for r in same if filmography._year(r.get(when)) and abs(filmography._year(r[when]) - year) <= 1), key=lambda r: abs(filmography._year(r[when]) - year))
        if near:
            return near[0]
        only = [r for r in rows if filmography._year(r.get(when)) == year]          # another spelling, but the only one of that year
        return only[0] if len(only) == 1 else None
    return max(same, key=lambda r: r.get("popularity") or 0) if same else None


def find(get, key, title, year):
    """TMDB's number for a title in the library, or 0"""
    kind, by, ident = key.split(":", 2)
    film = kind == "film"
    if by == "tmdb" and ident.isdigit():
        return int(ident)
    if by in ("imdb", "tvdb"):
        d = get(f"find/{ident}", external_source=by + "_id") or {}
        hit = (d.get("movie_results" if film else "tv_results") or [{}])[0].get("id")
        if hit:
            return hit
    what = "search/movie" if film else "search/tv"
    land = None if film else re.fullmatch(r"(.+?)\s*\((US|UK|GB|AU|CA|NZ|IE)\)", title)          # "The Office (US)"
    if land:
        title, land = land[1], {"UK": "GB"}.get(land[2], land[2])
        rows = (get(what, query=title, include_adult="false") or {}).get("results") or []
        r = _pick([x for x in rows if land in (x.get("origin_country") or [])], title, year, film)
        return r["id"] if r else 0
    q = {"query": title, "include_adult": "false"}
    r = None
    if year:
        r = _pick((get(what, **q, **{"year" if film else "first_air_date_year": year}) or {}).get("results") or [], title, year, film)
    if not r:
        r = _pick((get(what, **q) or {}).get("results") or [], title, year, film)
    return r["id"] if r else 0


# ---------- what TMDB says about it ----------
def _cert(d, film):
    """The British rating, else the American one"""
    rows = (d.get("release_dates" if film else "content_ratings") or {}).get("results") or []
    for land in ("GB", "US"):
        for r in rows:
            if r.get("iso_3166_1") == land:
                got = next((x["certification"] for x in r.get("release_dates") or [] if x.get("certification")), "") if film else r.get("rating") or ""
                if got:
                    return got[:12]
    return ""


def _dates(d):
    """(in cinemas, to watch at home): the first British or American day of each"""
    cinema, home = [], []
    for r in (d.get("release_dates") or {}).get("results") or []:
        if r.get("iso_3166_1") in ("GB", "US"):
            for x in r.get("release_dates") or []:
                (cinema if x.get("type") in (2, 3) else home if x.get("type") in (4, 5) else []).append(x.get("release_date"))
    return arrs._day(*cinema) or arrs._day(d.get("release_date")), arrs._day(*home)


def ask(get, key, title, year, have):
    """Everything about one title: {at, tmdb, title: {...}, episodes, cast, directors, scores, crew, art}. have: {season: {episodes}} in the library."""
    film, now = key.startswith("film:"), int(time.time())
    ident = find(get, key, title, year)
    more = "credits,release_dates" if film else "aggregate_credits,content_ratings"
    d = ident and get(f"{'movie' if film else 'tv'}/{ident}", append_to_response=more)
    if not d:
        return {"at": now, "tmdb": 0, "name": title}
    crew = filmography.credits(lambda *a, **k: d, f"{'film' if film else 'show'}:tmdb:{ident}")["people"]
    vote = d.get("vote_average") if (d.get("vote_count") or 0) >= 10 else None
    cinema, home = _dates(d) if film else (None, arrs._day(d.get("first_air_date")))
    run = d.get("runtime") if film else next(iter(d.get("episode_run_time") or []), None)
    out = {"at": now, "tmdb": ident, "name": title, "episodes": [], "crew": crew, "art": {},
           "title": {"title": (d.get("title") if film else d.get("name")) or title, "year": filmography._year(d.get("release_date") if film else d.get("first_air_date")) or year,
                     "overview": d.get("overview") or "", "genres": [g["name"] for g in d.get("genres") or [] if g.get("name")], "rating": round(vote, 1) if vote else None,
                     "cert": _cert(d, film), "runtime": run or None, "cinema": cinema, "home": home,
                     "collection": library.set_name((d.get("belongs_to_collection") or {}).get("name")) or None if film else next((n.get("name") for n in d.get("networks") or []), None)},
           "cast": [[p[2], p[4], p[5]] for p in crew if p[3] == "Cast"], "directors": [p[2] for p in crew if p[3] in ("Director", "Creator")][:3],
           "scores": {"tmdb": round(vote * 10)} if vote else {}}
    pic = lambda size, p: IMG + size + p if re.fullmatch(r"/[A-Za-z0-9_-]+\.(jpg|jpeg|png)", p or "") else ""
    out["art"] = {"poster": pic("w780", d.get("poster_path")), "fanart": pic("w1280", d.get("backdrop_path"))}
    if film and out["title"]["collection"]:
        out["art"]["set"] = pic("w780", d["belongs_to_collection"].get("poster_path"))
    for s, eps in ({} if film else have).items():
        n = get(f"tv/{ident}/season/{s}") or {}
        out["art"][f"s{s}"] = pic("w342", n.get("poster_path"))
        for e in n.get("episodes") or []:
            out["episodes"].append([s, e.get("episode_number"), e.get("name") or "", e.get("overview") or ""])
            if e.get("episode_number") in eps:
                out["art"][f"e{s}x{e['episode_number']}"] = pic("w300", e.get("still_path"))
    out["art"] = {k: v for k, v in out["art"].items() if v}
    return out


def todo(info):
    """[(key, title, year, {season: {episodes}})] to look up, the newest first"""
    try:
        with open(os.path.join(db.DATA, "metadata.json")) as f:
            theirs = set(json.load(f)["titles"])
    except (OSError, ValueError, KeyError, TypeError):
        theirs = set()
    now, out = time.time(), []
    with db.conn() as c:
        eps = {}
        for r in c.execute("SELECT title_id, season, ep, ep_end FROM files WHERE season IS NOT NULL AND root NOT LIKE '%:%'"):
            eps.setdefault(r["title_id"], {}).setdefault(r["season"], set()).update(range(r["ep"], (r["ep_end"] or r["ep"]) + 1))
        for t in c.execute(f"SELECT t.id, t.key, t.title, t.year FROM titles t WHERE {OWNED} ORDER BY t.added DESC").fetchall():
            if t["key"] in theirs:
                continue
            i, have = info.get(t["key"]), eps.get(t["id"], {})
            if i:
                age = now - i["at"]
                named = {(e[0], e[1]) for e in i.get("episodes") or []}
                new = i["tmdb"] and any((s, n) not in named for s, ns in have.items() for n in ns)
                if age < (NEW_EP if new else AGAIN if i["tmdb"] else MISSING) and t["key"] not in _ask:
                    continue
            out.append((t["key"], (i or {}).get("name") or t["title"], t["year"], have))
    return out


def _keep(key, got):
    """The people of a title, for the people pages"""
    with db.conn() as c:
        c.execute("DELETE FROM credits WHERE key=?", (key,))
        c.executemany("INSERT OR IGNORE INTO credits(key, pid, ord, name, job, role, photo) VALUES(?,?,?,?,?,?,?)", [(key, *p) for p in got["crew"]])
        c.execute("INSERT OR REPLACE INTO credited VALUES(?,?,?)", (key, got["tmdb"], got["at"]))


def _show(info):
    _save(info)
    library.load_metadata()
    library.load_details()


def once(k, stop=None):
    """One round through what's missing. Returns how many were looked up."""
    info, n = load(), 0
    jobs = todo(info)
    if not jobs:
        return 0
    get, last = filmography.client(k), time.monotonic()
    os.makedirs(os.path.join(db.DATA, "art"), exist_ok=True)
    try:
        with ThreadPoolExecutor(4) as pool:
            for key, title, year, have in jobs:
                if stop and stop.is_set():
                    break
                _ask.discard(key)
                got = ask(get, key, title, year, have)
                old = info.get(key) or {}
                if not got["tmdb"] and old.get("tmdb"):          # it was known before: keep that
                    info[key] = old | {"at": got["at"]}
                    continue
                if got["tmdb"]:
                    pics, box = got.pop("art"), got["title"]["collection"]
                    list(pool.map(lambda x: arrs._fetch(x[1], os.path.join(db.DATA, "art", library.set_art(box)) if x[0] == "set" else _art(key, x[0])), pics.items()))
                    _keep(key, got)
                    got.pop("crew")
                info[key] = got
                n += 1
                if time.monotonic() - last > APPLY:
                    _show(info)
                    last = time.monotonic()
    finally:
        _show(info)                                               # what was found so far counts, whatever stopped it
    return n


def status():
    info = load()
    with db.conn() as c:
        mine = {r["key"] for r in c.execute(f"SELECT t.key FROM titles t WHERE {OWNED}")}
    lost = sorted(i.get("name") or k for k, i in info.items() if not i["tmdb"] and k in mine)
    return {"lost": lost[:100], "note": _state["note"]}


def run_forever(stop):
    if arrs.host_jobs():
        return
    library.AFTER.append(poke)
    while not stop.is_set():
        _soon.clear()
        wait = 1800
        try:
            local_pictures()
            k = people.key()
            _state["note"] = _state["note"] if k else ""
            if k:
                n = once(k, stop)
                _state["note"] = ""
                if n:
                    log.info("descriptions and posters: %d titles looked up", n)
        except filmography.Fail as e:                             # TMDB is away, or doesn't take the key any more
            _state["note"], wait = str(e), 300
            log.warning("descriptions and posters: %s", e)
        except Exception:
            log.exception("descriptions and posters")
        _soon.wait(wait)
