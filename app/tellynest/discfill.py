"""0.76: Discover without a server job: the lists, the search and the pictures, asked from TMDB by Tellynest itself.

Only with the free key from Settings > Connections, and never where the server's own job (tools/discover.py) does it (/config/host-jobs).
The lists are made once a day. A day without TMDB keeps the old ones. A title opened from the search is kept in the opened table,
so what's requested or saved comes from here and not from what a browser says about it."""
import concurrent.futures
import datetime
import glob
import json
import logging
import os
import re
import threading
import time
import urllib.request

from . import arrs, db, discover, filmography, people

log = logging.getLogger("tellynest")
SKIP_TV = {10763, 10767, 10766}             # news, talk, soap: endless and never "new"
EACH, FEWEST = 20, 20
DAY, AGAIN = 86400, 3600
REF = re.compile(r"([mt])(\d{1,9})")
_soon, _busy, state = threading.Event(), threading.Lock(), {"note": "", "running": False}
_said = {}                                  # the latest searches: {words: (when, results)}


def on():
    return not arrs.host_jobs() and bool(people.key())


def poke():
    _soon.set()


def _made():
    return discover.data().get("made") or 0


def _today():
    return datetime.date.today()


def lists(get):
    today = _today()
    ago = lambda d: (today - datetime.timedelta(days=d)).isoformat()
    ahead = lambda d: (today + datetime.timedelta(days=d)).isoformat()

    def g(path, _kind=None, **q):
        return [x | {"_k": _kind or x.get("media_type")} for x in (get(path, page=1, **q) or {}).get("results") or []]
    tv = lambda x: not SKIP_TV & set(x.get("genre_ids") or [])
    new_tv = [x for x in g("discover/tv", "tv", sort_by="popularity.desc", with_original_language="en",
                           **{"first_air_date.gte": ago(60), "first_air_date.lte": today.isoformat(), "vote_count.gte": 3}) if tv(x)]
    seen = {x["id"] for x in new_tv}
    return [
        ("trending", "Trending this week", [x for x in g("trending/all/week") if x["_k"] in ("movie", "tv")]),
        ("cinema", "New in cinemas", g("movie/now_playing", "movie", region="GB")),
        ("home", "New to stream or buy", g("discover/movie", "movie", region="GB", sort_by="popularity.desc", with_release_type="4|5",
                                           **{"release_date.gte": ago(45), "release_date.lte": today.isoformat(), "vote_count.gte": 5})),
        ("series", "New series", new_tv),
        ("seasons", "New seasons", [x for x in g("discover/tv", "tv", sort_by="popularity.desc", with_original_language="en",
                                                 **{"air_date.gte": ago(14), "air_date.lte": today.isoformat(), "first_air_date.lte": ago(120), "vote_count.gte": 20})
                                    if x["id"] not in seen and tv(x)]),
        ("soon-films", "Coming to cinemas", sorted(g("discover/movie", "movie", region="GB", sort_by="popularity.desc", with_release_type="2|3", with_original_language="en",
                                                     **{"release_date.gte": ahead(1), "release_date.lte": ahead(90)}), key=lambda x: -(x.get("popularity") or 0))),
        ("soon-series", "New series coming", [x for x in g("discover/tv", "tv", sort_by="popularity.desc", with_original_language="en",
                                                          **{"first_air_date.gte": ahead(1), "first_air_date.lte": ahead(90)}) if tv(x)]),
    ]


def month_lists(get):
    """For the Calendar: what comes out from the 1st of this month to the end of the 4th month ahead"""
    start = _today().replace(day=1)
    y, m = divmod(start.month - 1 + 5, 12)
    end = (datetime.date(start.year + y, m + 1, 1) - datetime.timedelta(days=1)).isoformat()
    g = lambda path, kind, pages, **q: [x | {"_k": kind} for n in range(1, pages + 1) for x in (get(path, page=n, **q) or {}).get("results") or []]
    span = {"release_date.gte": start.isoformat(), "release_date.lte": end}
    return [
        ("cinema", g("discover/movie", "movie", 4, region="GB", sort_by="popularity.desc", with_release_type="2|3", with_original_language="en", **span)),
        ("home", g("discover/movie", "movie", 2, region="GB", sort_by="popularity.desc", with_release_type="4|5", with_original_language="en", **span, **{"vote_count.gte": 3})),
        ("series", [x for x in g("discover/tv", "tv", 3, sort_by="popularity.desc", with_original_language="en",
                                 **{"first_air_date.gte": start.isoformat(), "first_air_date.lte": end}) if not SKIP_TV & set(x.get("genre_ids") or [])]),
    ], start.isoformat(), end


def details(get, kind, ident):
    """Everything a card and its page need, or None when TMDB doesn't have it"""
    if kind == "movie":
        d = get(f"movie/{int(ident)}", append_to_response="videos,credits,release_dates")
        if not d or d.get("adult"):
            return None
        gb = [r for c in (d.get("release_dates") or {}).get("results", []) if c["iso_3166_1"] == "GB" for r in c["release_dates"]]
        out = {"key": f"film:tmdb:{ident}", "kind": "film", "title": d.get("title") or "", "year": int((d.get("release_date") or "0")[:4] or 0) or None, "runtime": d.get("runtime") or None,
               "cinema": min((r["release_date"][:10] for r in gb if r.get("type") in (2, 3)), default=d.get("release_date") or ""),
               "home": min((r["release_date"][:10] for r in gb if r.get("type") in (4, 5)), default=""),
               "cert": next((r["certification"] for r in gb if r.get("certification")), "")}
    else:
        d = get(f"tv/{int(ident)}", append_to_response="videos,aggregate_credits,external_ids,content_ratings")
        if not d or d.get("adult"):
            return None
        tvdb = (d.get("external_ids") or {}).get("tvdb_id")
        last = d.get("last_episode_to_air") or {}
        out = {"key": f"show:tvdb:{tvdb}" if tvdb else f"show:tmdb:{ident}", "kind": "show", "title": d.get("name") or "",
               "year": int((d.get("first_air_date") or "0")[:4] or 0) or None, "seasons": d.get("number_of_seasons") or 0,
               "cert": next((c["rating"] for c in (d.get("content_ratings") or {}).get("results", []) if c["iso_3166_1"] == "GB"), ""),
               "started": d.get("first_air_date") or "", "latest": f"Season {last['season_number']}, {last['air_date']}" if last.get("air_date") else "",
               "network": ", ".join(n["name"] for n in (d.get("networks") or [])[:2]), "tvdb": tvdb}
        d["credits"] = {"cast": [c | {"character": (c.get("roles") or [{}])[0].get("character", "")} for c in (d.get("aggregate_credits") or {}).get("cast", [])]}
    vids = [v for v in (d.get("videos") or {}).get("results", []) if v.get("site") == "YouTube" and v.get("type") in ("Trailer", "Teaser")]
    vids.sort(key=lambda v: (v["type"] != "Trailer", not v.get("official")))
    return out | {"tmdb": int(ident), "overview": d.get("overview") or "", "genres": [x["name"] for x in d.get("genres") or []][:3],
                  "rating": round(d["vote_average"], 1) if d.get("vote_count", 0) >= 5 else None, "trailer": vids[0]["key"] if vids else "",
                  "poster_path": d.get("poster_path"), "backdrop_path": d.get("backdrop_path"),
                  "cast": [{"name": c["name"], "role": c.get("character") or ""} for c in (d.get("credits") or {}).get("cast", [])[:10]]}


def _art():
    p = os.path.join(db.DATA, "art", "discover")
    os.makedirs(p, exist_ok=True)
    return p


def fetch(src, dest):
    if os.path.exists(dest):
        return True
    try:
        with urllib.request.urlopen(urllib.request.Request("https://image.tmdb.org/t/p/" + src, headers={"User-Agent": "media-player/1.0"}), timeout=20) as r:
            data = r.read(3_000_000)
        if data[:3] != b"\xff\xd8\xff":
            return False
        part = f"{dest}.{threading.get_ident()}.part"
        with open(part, "wb") as f:
            f.write(data)
        os.replace(part, dest)
        return True
    except OSError:
        return False


def _with_pictures(d):
    """The item as it's kept: the pictures by the name they're saved under"""
    base = ("m" if d["kind"] == "film" else "t") + str(d["tmdb"])
    out = {k: v for k, v in d.items() if not k.endswith("_path")} | {"poster": f"{base}-p.jpg"}
    ok = bool(d["poster_path"]) and fetch("w342" + d["poster_path"], os.path.join(_art(), f"{base}-p.jpg"))
    if d["backdrop_path"] and fetch("w780" + d["backdrop_path"], os.path.join(_art(), f"{base}-b.jpg")):
        out["backdrop"] = f"{base}-b.jpg"
    return out, ok


def make():
    """Once a day: discover.json, the way tools/discover.py makes it"""
    get = filmography.client(people.key())
    found = lists(get)
    month, start, end = month_lists(get)
    want = {(x["_k"], x["id"]) for _, _, l in found for x in l[:EACH]} | {(x["_k"], x["id"]) for _, l in month for x in l}

    def one(w):
        d = details(get, *w)
        if not d:
            return None
        item, ok = _with_pictures(d)
        return item if ok else None                  # a row of empty frames helps nobody
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        got = dict(zip(want, pool.map(one, want)))
    rows = [{"slug": s, "name": n, "items": [got[k] for x in l[:EACH] if got.get(k := (x["_k"], x["id"]))]} for s, n, l in found]
    rows = [r for r in rows if r["items"]]
    if sum(len(r["items"]) for r in rows) < FEWEST:
        raise filmography.Fail("TMDB gave too little back, so the old lists are kept.")
    calendar, had = [], set()
    for what, l in month:
        for x in l:
            d = got.get((x["_k"], x["id"]))
            when = ((d.get("cinema") if what == "cinema" else d.get("home") if what == "home" else d.get("started")) or "")[:10] if d else ""
            if d and start <= when <= end and (d["key"], what) not in had:
                had.add((d["key"], what))
                calendar.append(d | {"when": when, "what": what})
    p = os.path.join(db.DATA, "discover.json")
    with open(p + ".part", "w") as f:
        json.dump({"made": int(time.time()), "rows": rows, "calendar": calendar}, f)
    os.replace(p + ".part", p)
    _tidy({i["poster"] for i in got.values() if i} | {i.get("backdrop") for i in got.values() if i})
    log.info("Discover: %d rows, %d titles", len(rows), sum(1 for i in got.values() if i))


def _tidy(keep):
    """Pictures nothing uses any more. What someone opened is kept 60 days, and for good while it's requested or on a watchlist."""
    with db.conn() as c:
        c.execute("DELETE FROM opened WHERE at<? AND key NOT IN (SELECT key FROM requests) AND key NOT IN (SELECT key FROM watchlist)", (int(time.time()) - 60 * DAY,))
        for r in c.execute("SELECT data FROM opened"):
            d = json.loads(r["data"])
            keep |= {d["poster"], d.get("backdrop")}
    for p in glob.glob(os.path.join(_art(), "*.jpg")):
        if os.path.basename(p) not in keep and time.time() - os.stat(p).st_mtime > 600:       # someone may be opening one right now
            os.unlink(p)


def search(words):
    """Films and series by name: [{ref, kind, title, year, overview, rating, poster}], the best match first"""
    words = " ".join(words.split())[:100]
    if len(words) < 2:
        return []
    had = _said.get(words.lower())
    if had and time.time() - had[0] < 600:
        return had[1]
    d = filmography.client(people.key())("search/multi", query=words, include_adult="false", page=1) or {}
    out = []
    for x in d.get("results") or []:
        kind = {"movie": "m", "tv": "t"}.get(x.get("media_type"))
        if not kind or x.get("adult") or not (x.get("title") or x.get("name")):
            continue
        out.append({"ref": f"{kind}{x['id']}", "kind": "film" if kind == "m" else "show", "tmdb": x["id"], "title": (x.get("title") or x.get("name"))[:200],
                    "year": int((x.get("release_date") or x.get("first_air_date") or "0")[:4] or 0) or None, "poster": x.get("poster_path") or ""})
    if len(_said) > 100:
        _said.clear()
    _said[words.lower()] = (time.time(), out)
    return out


def open_title(ref):
    """One title from the search, with everything its page needs, kept for a request or the watchlist. None when TMDB doesn't have it."""
    m = REF.fullmatch(ref)
    if not m:
        return None
    with db.conn() as c:
        r = c.execute("SELECT data, at FROM opened WHERE ref=?", (ref,)).fetchone()
    if r and time.time() - r["at"] < DAY:
        return json.loads(r["data"])
    kind = "film" if m[1] == "m" else "show"
    item = next((i for i in discover.listed().values() if i["kind"] == kind and i.get("tmdb") == int(m[2])), None)
    if not item:
        try:
            d = details(filmography.client(people.key()), "movie" if m[1] == "m" else "tv", int(m[2]))
        except filmography.Fail:
            if r:                                      # TMDB is away: what it said last time will do
                return json.loads(r["data"])
            raise
        if not d:
            return None
        item, _ = _with_pictures(d)
    with db.conn() as c:
        c.execute("INSERT OR REPLACE INTO opened VALUES(?,?,?,?)", (ref, item["key"], json.dumps(item), int(time.time())))
        if item["kind"] == "show":
            c.execute("INSERT OR REPLACE INTO tvids VALUES(?,?)", (item["tmdb"], item.get("tvdb") or 0))
    return item


def run_forever(stop):
    tried = 0
    while not stop.is_set():
        if on() and time.time() - _made() > DAY and (_soon.is_set() or time.time() - tried > AGAIN):
            tried = time.time()
            state.update(running=True, note="")
            try:
                make()
            except filmography.Fail as e:
                state["note"] = str(e)
                log.warning("Discover: %s", e)
            except Exception:
                state["note"] = "Discover couldn't be filled. Tellynest tries again in an hour."
                log.exception("Discover")
            state["running"] = False
        _soon.clear()
        _soon.wait(60)
