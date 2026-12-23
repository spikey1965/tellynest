"""0.70: people's films and series, asked from TMDB (themoviedb.org) and cut down to what a people page needs.

Only the standard library is used: tools/people.py on the NAS loads this same file, so the key can stay outside the player."""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.themoviedb.org/3/"
PER_SECOND = 8                      # TMDB allows about 40; the nightly job uses some of that
KEY = re.compile(r"[0-9a-f]{32}|[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{40,}\.[A-Za-z0-9_-]{20,}")
JOBS = {"Director": "Director", "Writer": "Writer", "Screenplay": "Writer", "Story": "Writer", "Teleplay": "Writer", "Novel": "Writer", "Creator": "Creator",
        "Director of Photography": "Cinematographer", "Original Music Composer": "Composer", "Music": "Composer"}
MOST = {"Director": 4, "Creator": 4, "Writer": 5, "Cinematographer": 3, "Composer": 3}
TALK = {10763, 10767}               # news and talk shows
SELF = re.compile(r"(?i)\s*(self|himself|herself|themselves|themself)\b|.*\((archive (footage|sound)|uncredited archive footage)\)")
_lock, _next = threading.Lock(), [0.0]


class Fail(Exception):
    """Something to try again later"""


class Refused(Fail):
    pass


def client(key, api=None):
    def get(path, **q):
        headers = {"Accept": "application/json", "User-Agent": "media-player/1.0"}
        q = {"language": "en-GB"} | q
        if len(key) > 40:
            headers["Authorization"] = "Bearer " + key
        else:
            q["api_key"] = key
        for attempt in range(3):
            with _lock:
                at = max(time.monotonic(), _next[0])
                _next[0] = at + 1 / PER_SECOND
            time.sleep(max(0, at - time.monotonic()))
            wait = 1
            try:
                with urllib.request.urlopen(urllib.request.Request((api or API) + path + "?" + urllib.parse.urlencode(q), headers=headers), timeout=15) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                if e.code in (401, 403):
                    raise Refused("TMDB refused the key.") from None
                try:
                    wait = min(20, int(e.headers.get("Retry-After") or 1))
                except ValueError:
                    pass
            except (OSError, ValueError):
                pass
            if attempt < 2:
                time.sleep(wait)
        raise Fail("TMDB didn't answer.")
    return get


def _year(d):
    return int(d[:4]) if re.match(r"\d{4}-", d or "") else None


def _photo(p):
    return f"https://image.tmdb.org/t/p/w185{p}" if p else ""


def credits(get, key):
    """Who made one title: {key, tmdb, people: [[pid, order, name, job, role, photo]]}. tmdb is 0 when TMDB doesn't know it."""
    kind, by, ident = key.split(":", 2)
    none = {"key": key, "tmdb": 0, "people": []}
    if kind == "film":
        d = by == "tmdb" and get(f"movie/{int(ident)}", append_to_response="credits")
        cr = (d or {}).get("credits") or {}
    else:
        if by == "tvdb":
            ident = next((x["id"] for x in (get(f"find/{int(ident)}", external_source="tvdb_id") or {}).get("tv_results") or []), 0)
        elif by != "tmdb":
            return none
        d = ident and get(f"tv/{int(ident)}", append_to_response="aggregate_credits")
        cr = (d or {}).get("aggregate_credits") or {}
    if not d:
        return none
    out, had = [], set()

    def add(p, job, role):
        if p.get("id") and (p["id"], job) not in had:
            had.add((p["id"], job))
            out.append([p["id"], len(out), p.get("name") or "", job, (role or "")[:120], _photo(p.get("profile_path"))])
    for p in (cr.get("cast") or [])[:20]:
        add(p, "Cast", p.get("character") or next((r["character"] for r in p.get("roles") or [] if r.get("character")), ""))
    for p in d.get("created_by") or []:
        add(p, "Creator", "")
    count = {}
    for p in cr.get("crew") or []:
        for j in [p["job"]] if p.get("job") else [x.get("job") for x in p.get("jobs") or []]:
            job = JOBS.get(j)
            if job and (p.get("id"), job) not in had and count.get(job, 0) < MOST[job]:
                count[job] = count.get(job, 0) + 1
                add(p, job, "")
    return {"key": key, "tmdb": d["id"], "people": out}


def person(get, pid):
    """One person and everything they've made: {pid, name, photo, bio, born, died, place, known, titles}, or None"""
    d = get(f"person/{int(pid)}", append_to_response="combined_credits")
    if not d:
        return None
    if not (d.get("biography") or "").strip():                       # a British text is rare; the usual one is American
        d["biography"] = (get(f"person/{int(pid)}", language="en-US") or {}).get("biography") or ""
    cr, by = d.get("combined_credits") or {}, {}

    def of(x):
        kind = {"movie": "m", "tv": "t"}.get(x.get("media_type"))
        if not kind or x.get("adult") or x.get("softcore"):
            return None
        date = x.get("release_date") or x.get("first_air_date") or ""
        return by.setdefault((kind, x["id"]), {"t": kind, "id": x["id"], "title": (x.get("title") or x.get("name") or "")[:200], "date": date, "year": _year(date), "poster": x.get("poster_path") or "",
                                               "rating": round(x["vote_average"], 1) if x.get("vote_count", 0) >= 20 else None, "about": (x.get("overview") or "")[:900], "genres": x.get("genre_ids") or [],
                                               "role": "", "jobs": [], "acts": False, "self": True, "talk": bool(TALK & set(x.get("genre_ids") or []))})
    for x in cr.get("cast") or []:
        if i := of(x):
            role = x.get("character") or ""
            as_self = bool(SELF.match(role))
            if not as_self and not i["acts"]:
                i["role"] = role[:120]
            i["acts"] |= not as_self
            i["self"] &= as_self
            i["role"] = i["role"] or role[:120]
    for x in cr.get("crew") or []:
        if (job := JOBS.get(x.get("job"))) and (i := of(x)):
            i["self"] = False
            if job not in i["jobs"]:
                i["jobs"].append(job)
    titles = sorted((i for i in by.values() if i["title"]), key=lambda i: i["date"] or "9999", reverse=True)[:500]
    for i in titles:
        i["side"] = i.pop("self") or i.pop("talk")                    # hidden at first: as themselves, talk shows and news
        i.pop("talk", None)
        i.pop("acts", None)
    return {"pid": d["id"], "name": d.get("name") or "", "photo": _photo(d.get("profile_path")), "bio": _short(d.get("biography")), "born": d.get("birthday") or "", "died": d.get("deathday") or "",
            "place": (d.get("place_of_birth") or "")[:120], "known": d.get("known_for_department") or "", "titles": titles}


def _short(text, most=1200):
    text = re.sub(r"[ \t]+", " ", re.sub(r"\s*\n\s*", "\n", text or "")).strip()
    text = re.sub(r"(?i)\n?description above from the wikipedia article.*", "", text, flags=re.S).strip()
    return text if len(text) <= most else text[:most].rsplit(" ", 1)[0] + "…"


def show(get, ident):
    """TheTVDB's number for a series, which Sonarr and Seerr want: {tmdb, tvdb}"""
    d = get(f"tv/{int(ident)}/external_ids")
    return {"tmdb": int(ident), "tvdb": (d or {}).get("tvdb_id") or 0}


def work(get, job):
    """One job from the player ("c:<key>", "p:<person>" or "s:<series>") -> what to tell it"""
    what, _, x = job.partition(":")
    try:
        r = {"c": credits, "p": person, "s": show}[what](get, x)
        return {"job": job, "ok": True, "got": r}
    except Refused:
        raise
    except Fail as e:
        return {"job": job, "ok": False, "note": str(e)}
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        return {"job": job, "ok": False, "note": f"TMDB sent something odd ({type(e).__name__})."}
