"""0.76: the rest of a Discover page: the whole cast with photos, the scores and some reviews. Asked from TMDB (and Radarr, for the IMDb
and Rotten Tomatoes scores it knows) when someone opens the page, and remembered for half a day. Nothing is kept on disk."""
import logging
import re
import threading
import time

from . import arrs, asks, filmography, people

log = logging.getLogger("tellynest")
KEEP, MOST = 43200, 200
CAST, REVIEWS, LONG = 30, 8, 900
_had, _lock = {}, threading.Lock()


def _radarr(tmdb):
    """IMDb, Rotten Tomatoes and Metacritic for a film, from Radarr's own search. Nothing without a Radarr."""
    every = arrs._arrs()
    for a in [every[k] for k in asks.conns("film") if k in every]:
        if a:
            try:
                r = (a.call("movie/lookup/tmdb", params={"tmdbId": tmdb}, timeout=8) or {}).get("ratings") or {}
            except (arrs.Fail, OSError, ValueError, AttributeError):
                return {}
            v = lambda k: (r.get(k) or {}).get("value") or 0
            return {k: n for k, n in (("imdb", round(v("imdb"), 1)), ("rt", round(v("rottenTomatoes"))), ("mc", round(v("metacritic")))) if n}
    return {}


def _text(s):
    s = re.sub(r"\s+", " ", re.sub(r"<[^>]{0,200}>|[*_#>`]{1,3}", "", s or "")).strip()
    return s if len(s) <= LONG else s[:LONG].rsplit(" ", 1)[0] + "…"


def more(item, get=None):
    """{cast: [{pid, name, role, photo}], scores, latest}"""
    film, ident = item["kind"] == "film", int(item["tmdb"])
    with _lock:
        h = _had.get((film, ident))
        if h and time.time() - h[0] < KEEP:
            return h[1]
    get = get or filmography.client(people.key())
    d = get(f"{'movie' if film else 'tv'}/{ident}", append_to_response=("credits" if film else "aggregate_credits") + ",reviews") or {}
    cast = []
    for p in (d.get("credits" if film else "aggregate_credits") or {}).get("cast") or []:
        if p.get("name") and p.get("id") and not p.get("adult"):
            cast.append({"pid": p["id"], "name": p["name"][:120], "role": (p.get("character") or (p.get("roles") or [{}])[0].get("character") or "")[:160], "photo": filmography._photo(p.get("profile_path"))})
    score = {"tmdb": round((d.get("vote_average") or 0) * 10)} if (d.get("vote_count") or 0) >= 5 and d.get("vote_average") else {}
    latest = [{"by": (r.get("author") or "Someone")[:80], "date": (r.get("created_at") or "")[:10], "score": round((r.get("author_details") or {}).get("rating") or 0) or None, "text": _text(r.get("content")),
               "link": r["url"] if str(r.get("url")).startswith("https://www.themoviedb.org/") else ""} for r in (d.get("reviews") or {}).get("results") or [] if _text(r.get("content"))]
    latest.sort(key=lambda r: r["date"], reverse=True)
    out = {"cast": cast[:CAST], "scores": (_radarr(ident) if film else {}) | score, "latest": latest[:REVIEWS]}
    with _lock:
        if len(_had) >= MOST:
            _had.clear()
        _had[(film, ident)] = (time.time(), out)
    return out
