#!/usr/bin/env python3
"""Discover: the latest films and series from TMDB, for the player's Discover page. Run on the server as root, after import_metadata.py.

The TMDB key stays on the server (tmdb.TOKEN) and never goes into the player. Posters are copied into the player's data
folder, so viewers' devices only ever talk to the player. Writes discover.json; a night without TMDB keeps the old lists.
  python3 discover.py [data folder]"""
import concurrent.futures
import datetime
import glob
import json
import os
import sys
import urllib.request

import tmdb

OUT = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("TELLYNEST_DATA", "/srv/tellynest/config")
ART = f"{OUT}/art/discover"
SKIP_TV = {10763, 10767, 10766}             # news, talk, soap: endless and never "new"
EACH = 20


def lists(key):
    today = datetime.date.today()
    ago = lambda d: (today - datetime.timedelta(days=d)).isoformat()
    ahead = lambda d: (today + datetime.timedelta(days=d)).isoformat()
    def g(path, _kind=None, pages=1, **q):
        return [x | {"_k": _kind or x.get("media_type")} for n in range(1, pages + 1) for x in (tmdb._get(key, path, language="en-GB", page=n, **q) or {}).get("results") or []]
    tv = lambda x: not SKIP_TV & set(x.get("genre_ids") or [])
    new_tv = [x for x in g("discover/tv", _kind="tv", sort_by="popularity.desc", with_original_language="en",
                           **{"first_air_date.gte": ago(60), "first_air_date.lte": today.isoformat(), "vote_count.gte": 3}) if tv(x)]
    seen = {x["id"] for x in new_tv}
    return [
        ("cinema", "New in cinemas", g("movie/now_playing", _kind="movie", region="GB")),
        ("home", "New to stream or buy", g("discover/movie", _kind="movie", region="GB", sort_by="popularity.desc", with_release_type="4|5",
                                           **{"release_date.gte": ago(45), "release_date.lte": today.isoformat(), "vote_count.gte": 5})),
        ("series", "New series", new_tv),
        ("seasons", "New seasons", [x for x in g("discover/tv", _kind="tv", sort_by="popularity.desc", with_original_language="en",
                                                 **{"air_date.gte": ago(14), "air_date.lte": today.isoformat(), "first_air_date.lte": ago(120), "vote_count.gte": 20})
                                    if x["id"] not in seen and tv(x)]),
        ("soon-films", "Coming to cinemas", sorted((x for x in g("discover/movie", _kind="movie", region="GB", sort_by="popularity.desc", with_release_type="2|3", with_original_language="en",
                                                       **{"release_date.gte": ahead(1), "release_date.lte": ahead(90)})), key=lambda x: -x.get("popularity", 0))),
        ("soon-series", "New series coming", [x for x in g("discover/tv", _kind="tv", sort_by="popularity.desc", with_original_language="en",
                                                          **{"first_air_date.gte": ahead(1), "first_air_date.lte": ahead(90)}) if tv(x)]),
        ("trending", "Trending this week", [x for x in g("trending/all/week") if x["_k"] in ("movie", "tv")]),
    ]


def month_lists(key):
    """For the calendar: what comes out from the 1st of this month to the end of the 4th month ahead (out already or still to come)."""
    today = datetime.date.today()
    start = today.replace(day=1)
    y, m = divmod(start.month - 1 + 5, 12)
    end = (datetime.date(start.year + y, m + 1, 1) - datetime.timedelta(days=1)).isoformat()
    g = lambda path, kind, pages, **q: [x | {"_k": kind} for n in range(1, pages + 1) for x in (tmdb._get(key, path, language="en-GB", page=n, **q) or {}).get("results") or []]
    span = {"release_date.gte": start.isoformat(), "release_date.lte": end}
    return [
        ("cinema", g("discover/movie", "movie", 4, region="GB", sort_by="popularity.desc", with_release_type="2|3", with_original_language="en", **span)),
        ("home", g("discover/movie", "movie", 2, region="GB", sort_by="popularity.desc", with_release_type="4|5", with_original_language="en", **span, **{"vote_count.gte": 3})),
        ("series", [x for x in g("discover/tv", "tv", 3, sort_by="popularity.desc", with_original_language="en",
                                 **{"first_air_date.gte": start.isoformat(), "first_air_date.lte": end}) if not SKIP_TV & set(x.get("genre_ids") or [])]),
    ], start.isoformat(), end


def details(key, kind, ident):
    if kind == "movie":
        d = tmdb._get(key, f"movie/{ident}", language="en-GB", append_to_response="videos,credits,release_dates")
        if not d:
            return None
        gb = [r for c in (d.get("release_dates") or {}).get("results", []) if c["iso_3166_1"] == "GB" for r in c["release_dates"]]
        cert = next((r["certification"] for r in gb if r.get("certification")), "")
        when = min((r["release_date"][:10] for r in gb if r.get("type") in (2, 3)), default=d.get("release_date") or "")
        home = min((r["release_date"][:10] for r in gb if r.get("type") in (4, 5)), default="")
        out = {"key": f"film:tmdb:{ident}", "kind": "film", "title": d.get("title") or "", "year": int((d.get("release_date") or "0")[:4] or 0) or None,
               "runtime": d.get("runtime") or None, "cinema": when, "home": home, "cert": cert}
    else:
        d = tmdb._get(key, f"tv/{ident}", language="en-GB", append_to_response="videos,aggregate_credits,external_ids,content_ratings")
        if not d:
            return None
        tvdb = (d.get("external_ids") or {}).get("tvdb_id")
        cert = next((c["rating"] for c in (d.get("content_ratings") or {}).get("results", []) if c["iso_3166_1"] == "GB"), "")
        last = d.get("last_episode_to_air") or {}
        out = {"key": f"show:tvdb:{tvdb}" if tvdb else f"show:tmdb:{ident}", "kind": "show", "title": d.get("name") or "",
               "year": int((d.get("first_air_date") or "0")[:4] or 0) or None, "seasons": d.get("number_of_seasons") or 0, "cert": cert,
               "started": d.get("first_air_date") or "", "latest": f"Season {last['season_number']}, {last['air_date']}" if last.get("air_date") else "",
               "network": ", ".join(n["name"] for n in (d.get("networks") or [])[:2]), "tvdb": tvdb}
        d["credits"] = {"cast": [c | {"character": (c.get("roles") or [{}])[0].get("character", "")} for c in (d.get("aggregate_credits") or {}).get("cast", [])]}
    vids = [v for v in (d.get("videos") or {}).get("results", []) if v.get("site") == "YouTube" and v.get("type") in ("Trailer", "Teaser")]
    vids.sort(key=lambda v: (v["type"] != "Trailer", not v.get("official"), v.get("published_at", "")[::-1]))
    return out | {"tmdb": ident, "overview": d.get("overview") or "", "genres": [x["name"] for x in d.get("genres") or []][:3],
                  "rating": round(d["vote_average"], 1) if d.get("vote_count", 0) >= 5 else None,
                  "trailer": vids[0]["key"] if vids else "", "poster_path": d.get("poster_path"), "backdrop_path": d.get("backdrop_path"),
                  "cast": [{"name": c["name"], "role": c.get("character") or ""} for c in (d.get("credits") or {}).get("cast", [])[:10]]}


def fetch(src, dest):
    if os.path.exists(dest):
        return True
    try:
        with urllib.request.urlopen(urllib.request.Request("https://image.tmdb.org/t/p/" + src, headers={"User-Agent": "media-player/1.0"}), timeout=20) as r:
            data = r.read(3_000_000)
        if data[:3] != b"\xff\xd8\xff":
            return False
        with open(dest + ".part", "wb") as f:
            f.write(data)
        os.replace(dest + ".part", dest)
        os.chown(dest, 568, 568)
        return True
    except OSError:
        return False


def main():
    with open(tmdb.TOKEN) as f:
        key = f.read().strip()
    found = lists(key)
    month, start, end = month_lists(key)
    want = {(x["_k"], x["id"]) for _, _, l in found for x in l[:EACH]} | {(x["_k"], x["id"]) for _, l in month for x in l}
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        got = dict(zip(want, pool.map(lambda w: details(key, *w), want)))
    os.makedirs(ART, exist_ok=True)
    os.chown(ART, 568, 568)
    keep, rows = set(), []
    for slug, name, l in found:
        items = []
        for x in l[:EACH]:
            d = got.get((x["_k"], x["id"]))
            if not d or not d["poster_path"]:
                continue
            base = ("m" if d["kind"] == "film" else "t") + str(d["tmdb"])
            if not fetch("w342" + d["poster_path"], f"{ART}/{base}-p.jpg"):
                continue
            d = {k: v for k, v in d.items() if not k.endswith("_path")} | {"poster": f"{base}-p.jpg"}
            if fetch("w780" + (got[(x["_k"], x["id"])]["backdrop_path"] or ""), f"{ART}/{base}-b.jpg"):
                d["backdrop"] = f"{base}-b.jpg"
            keep.update({f"{base}-p.jpg", f"{base}-b.jpg"})
            items.append(d)
        if items:
            rows.append({"slug": slug, "name": name, "items": items})
    calendar, had = [], set()
    for what, l in month:                   # each with the date it comes out, the kind of release, and a poster
        for x in l:
            d = got.get((x["_k"], x["id"]))
            if not d or not d["poster_path"]:
                continue
            when = (d.get("cinema") if what == "cinema" else d.get("home") if what == "home" else d.get("started")) or ""
            if not start <= when[:10] <= end or (d["key"], what) in had:
                continue
            base = ("m" if d["kind"] == "film" else "t") + str(d["tmdb"])
            if not fetch("w342" + d["poster_path"], f"{ART}/{base}-p.jpg"):
                continue
            keep.add(f"{base}-p.jpg")
            if os.path.exists(f"{ART}/{base}-b.jpg"):
                keep.add(f"{base}-b.jpg")
            had.add((d["key"], what))
            calendar.append({k: v for k, v in d.items() if not k.endswith("_path")} | {"poster": f"{base}-p.jpg", "when": when[:10], "what": what}
                            | ({"backdrop": f"{base}-b.jpg"} if f"{base}-b.jpg" in keep else {}))
    if sum(len(r["items"]) for r in rows) < 20:
        raise SystemExit("Discover: TMDB gave too little back; the old lists are kept")
    for p in glob.glob(f"{ART}/*.jpg"):
        if os.path.basename(p) not in keep:
            os.remove(p)
    with open(f"{OUT}/discover.json.part", "w") as f:
        json.dump({"made": int(datetime.datetime.now().timestamp()), "rows": rows, "calendar": calendar}, f)
    os.chown(f"{OUT}/discover.json.part", 568, 568)
    os.replace(f"{OUT}/discover.json.part", f"{OUT}/discover.json")
    print(f"Discover: {len(rows)} rows, {sum(len(r['items']) for r in rows)} cards, {len(keep) // 2} titles")


if __name__ == "__main__":
    try:
        main()
    except tmdb.Refused:
        raise SystemExit("Discover: TMDB refused the key; the old lists are kept")
