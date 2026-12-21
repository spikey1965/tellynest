"""Fresh details and dated reviews from TMDB (themoviedb.org), for import_metadata.py.

The key is read from /root/.config/tmdb-token on the NAS and never goes into the player. New and coming titles are
looked up every night, the rest about once a week. Answers are kept in tmdb.json, so a night without TMDB loses nothing;
anything older than 150 days is dropped, because TMDB allows six months."""
import concurrent.futures
import datetime
import html
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

TOKEN = os.environ.get("TMDB_TOKEN_FILE", "/root/.config/tmdb-token")
API = "https://api.themoviedb.org/3/"
DAY = 86400
PER_SECOND = 20                     # TMDB allows about 40
_lock, _next = threading.Lock(), [0.0]


class Refused(Exception):
    pass


def _get(key, path, **q):
    headers = {"Accept": "application/json", "User-Agent": "media-player/1.0"}
    if len(key) > 40:
        headers["Authorization"] = "Bearer " + key
    else:
        q["api_key"] = key
    for attempt in range(4):
        with _lock:
            at = max(time.monotonic(), _next[0])
            _next[0] = at + 1 / PER_SECOND
        time.sleep(max(0, at - time.monotonic()))
        try:
            with urllib.request.urlopen(urllib.request.Request(API + path + "?" + urllib.parse.urlencode(q), headers=headers), timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if e.code in (401, 403):
                raise Refused() from None
            if attempt == 3:
                raise OSError(f"HTTP {e.code}") from None
            time.sleep(min(30, int(e.headers.get("Retry-After") or 2 ** attempt)))
        except (OSError, ValueError) as e:
            if attempt == 3:
                raise OSError(type(e).__name__) from None
            time.sleep(2 ** attempt)


def _plain(text):
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"<[^>]+>", " ", text or ""))
    text = re.sub(r"https?://\S+", "", re.sub(r"[*_#>`~]{1,3}", "", html.unescape(text)))
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= 900 else text[:900].rsplit(" ", 1)[0] + "…"


def _reviews(key, path, first):
    """The newest ten. TMDB lists the oldest first, so the last pages matter."""
    found, pages = list(first.get("results") or []), first.get("total_pages") or 1
    for n in range(max(2, pages - 1), pages + 1):
        found += (_get(key, path + "/reviews", page=n) or {}).get("results") or []
    seen = {r["id"]: r for r in found}
    out = []
    for r in sorted(seen.values(), key=lambda r: r.get("created_at") or "", reverse=True):
        if text := _plain(r.get("content")):
            out.append({"by": r.get("author") or "TMDB member", "date": (r.get("created_at") or "")[:10], "score": (r.get("author_details") or {}).get("rating"),
                        "text": text, "link": r.get("url") or ""})
    return out[:10]


def _photo(p):
    return f"https://image.tmdb.org/t/p/w185{p}" if p else ""


def _film(key, ident):
    d = _get(key, f"movie/{ident}", append_to_response="credits,reviews,release_dates")
    if not d:
        return {}
    uk = next((c["release_dates"] for c in d["release_dates"]["results"] if c["iso_3166_1"] == "GB"), [])
    first = lambda *kinds: min((x["release_date"][:10] for x in uk if x["type"] in kinds), default=None)
    return {"overview": d.get("overview") or "", "runtime": d.get("runtime") or None, "rating": round(d["vote_average"], 1) if d.get("vote_count", 0) >= 20 else None,
            "cert": next((x["certification"] for x in uk if x.get("certification")), ""), "cinema": first(2, 3), "home": first(4, 5),
            "cast": [[p["name"], p.get("character") or "", _photo(p.get("profile_path"))] for p in d["credits"]["cast"][:20]],
            "directors": list(dict.fromkeys(p["name"] for p in d["credits"]["crew"] if p.get("job") == "Director")), "latest": _reviews(key, f"movie/{ident}", d["reviews"])}


def _show(key, tvdb, known):
    ident = known or next((x["id"] for x in (_get(key, f"find/{tvdb}", external_source="tvdb_id") or {}).get("tv_results") or []), None)
    d = ident and _get(key, f"tv/{ident}", append_to_response="aggregate_credits,reviews,content_ratings")
    if not d:
        return {}
    return {"tmdb": ident, "overview": d.get("overview") or "", "rating": round(d["vote_average"], 1) if d.get("vote_count", 0) >= 20 else None,
            "cert": next((x["rating"] for x in d["content_ratings"]["results"] if x["iso_3166_1"] == "GB"), ""),
            "cast": [[p["name"], next((r["character"] for r in p.get("roles") or [] if r.get("character")), ""), _photo(p.get("profile_path"))]
                     for p in d["aggregate_credits"]["cast"][:20]], "latest": _reviews(key, f"tv/{ident}", d["reviews"]),
            "seasons": [[s["season_number"], s.get("poster_path") or ""] for s in d.get("seasons") or [] if isinstance(s.get("season_number"), int)]}


def update(out, titles):
    """Returns (what is known, one line for the log). A line with "TMDB problem" makes the nightly job send an alert."""
    path, now = f"{out}/tmdb.json", time.time()
    try:
        with open(path) as f:
            known = json.load(f)
    except (OSError, ValueError):
        known = {}
    known = {k: v for k, v in known.items() if k in titles and now - v["at"] < 150 * DAY}
    try:
        with open(TOKEN) as f:
            key = f.read().strip()
    except OSError:
        return known, "TMDB not set up"
    recent = str(datetime.date.today() - datetime.timedelta(days=180))
    due = []
    for k, t in titles.items():
        old = known.get(k)
        fresh = max(t.get("cinema") or "", t.get("home") or "") >= recent
        if not old or now - old["at"] > (.8 * DAY if fresh else (6 + hash_day(k)) * DAY) or k.startswith("show:") and "seasons" not in old:
            due.append(k)
    failed, refused = 0, threading.Event()

    def one(k):
        if refused.is_set():
            return k, None
        kind, _, ident = k.split(":", 2)
        try:
            return k, _film(key, ident) if kind == "film" else _show(key, ident, known.get(k, {}).get("tmdb"))
        except Refused:
            refused.set()
        except (OSError, KeyError, TypeError, ValueError):
            pass
        return k, None
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        for k, d in pool.map(one, due):
            if d is None:
                failed += 1
            else:
                known[k] = {"at": int(now), **d}
    with open(path + ".part", "w") as f:
        json.dump(known, f)
    os.replace(path + ".part", path)
    note = f"TMDB: {len(due) - failed} of {len(due)} looked up"
    if refused.is_set():
        note += ". TMDB problem: it refused the key"
    elif failed > max(5, len(due) / 4):
        note += f". TMDB problem: {failed} lookups failed"
    return known, note


def hash_day(k):
    return sum(map(ord, k)) % 3        # spreads the weekly lookups over three days
