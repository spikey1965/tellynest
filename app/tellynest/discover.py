"""Discover: the latest films and series, from discover.json, which the server writes every morning (tools/discover.py).

Requests go into a queue. A job on the server hands them to Seerr within a minute and writes back how they're getting on,
so Seerr's key never comes into the player. Nothing here talks to the internet."""
import json
import os
import re
import time

from . import db

ART = re.compile(r"[mt]\d{1,9}-[pb]\.jpg")
STATES = {"queued": "Requested, sending to Seerr", "requested": "Requested", "waiting": "Waiting for approval in Seerr",
          "downloading": "Requested, looking for a download", "partly": "Partly downloaded", "available": "Downloaded, it'll be in the library shortly",
          "failed": "The request didn't go through"}
_cache = {"at": None, "data": {"rows": [], "made": 0}}


def data():
    p = os.path.join(db.DATA, "discover.json")
    try:
        at = os.stat(p).st_mtime
        if at != _cache["at"]:
            with open(p) as f:
                d = json.load(f)
            _cache.update(at=at, data=d if isinstance(d, dict) and isinstance(d.get("rows"), list) else {"rows": [], "made": 0})
    except (OSError, ValueError):
        pass
    return _cache["data"]


_coming = {"at": None, "rows": []}


def upcoming():
    """[key, season, ep, title, air time UTC] for the next 60 days, written each morning from Sonarr (tools/import_metadata.py)."""
    p = os.path.join(db.DATA, "upcoming.json")
    try:
        at = os.stat(p).st_mtime
        if at != _coming["at"]:
            with open(p) as f:
                rows = json.load(f)
            _coming.update(at=at, rows=[r for r in rows if isinstance(r, list) and len(r) == 5])
    except (OSError, ValueError):
        pass
    return _coming["rows"]


def items():
    """Everything that can be saved or requested: the lists, and what was opened from the search (0.76)"""
    with db.conn() as c:
        return {r["key"]: json.loads(r["data"]) for r in c.execute("SELECT key, data FROM opened")} | listed()


def listed():
    return {i["key"]: i for i in data().get("calendar", [])} | {i["key"]: i for r in data()["rows"] for i in r["items"]}


def art_path(name):
    return os.path.join(db.DATA, "art", "discover", name) if ART.fullmatch(name) else None


def card(i):
    """What a browser or the Apple TV needs, and nothing it doesn't."""
    keep = ("key", "kind", "title", "year", "overview", "genres", "rating", "cert", "runtime", "cinema", "home", "seasons", "started", "latest", "network", "trailer", "cast")
    return {k: i[k] for k in keep if k in i} | {"poster": f"/api/discover/art/{i['poster']}", "backdrop": f"/api/discover/art/{i['backdrop']}" if i.get("backdrop") else ""}


def request(c, username, i):
    c.execute("INSERT INTO requests VALUES(?,?,?,?,?,?,'queued','',?) ON CONFLICT(key) DO UPDATE SET state='queued', note='', username=excluded.username, at=excluded.at "
              "WHERE requests.state='failed'", (i["key"], i["kind"], i["tmdb"], i.get("tvdb"), i["title"], username, int(time.time())))
    return c.execute("SELECT state, note FROM requests WHERE key=?", (i["key"],)).fetchone()


# for the job on the NAS: docker exec ... python3 -m tellynest.discover pending|report < json
def pending():
    with db.conn() as c:
        return [dict(r) for r in c.execute("SELECT key, kind, tmdb, tvdb, title, state FROM requests WHERE state NOT IN ('available', 'failed')")]


def report(rows):
    with db.conn() as c:
        for r in rows:
            if r.get("state") in STATES:
                c.execute("UPDATE requests SET state=?, note=?, at=at WHERE key=?", (r["state"], str(r.get("note", ""))[:200], r["key"]))


if __name__ == "__main__":
    import sys
    if sys.argv[1:] == ["pending"]:
        print(json.dumps(pending()))
    elif sys.argv[1:] == ["report"]:
        report(json.load(sys.stdin))
