"""What Library Doctor may read, with a key an admin makes in Settings: which films and episodes are here, where their files are,
and whether they have details. The key opens /api/ld/ and nothing else, works at home only, and can change nothing except ask for a
rescan. Only a hash of it is kept (/config/ldkey.json, mode 600), so it's shown once.

Each folder is a library of its own, so a film in both Films and Films in 4K is never reported as two copies of the same thing."""
import hashlib
import hmac
import json
import logging
import os
import secrets
import subprocess
import threading
import time

from . import db, library, media, settings, titleinfo

log = logging.getLogger("tellynest.ldread")
HEADER = "x-tellynest-key"
MOST = 1000                         # rows a page
ROOTS = ("movies", "movie4k", "tv", "tv4k")          # not sports, recordings, trailers or what's coming soon
_again = threading.Event()
_running = threading.Lock()


# ---------- the key ----------
def _path():
    return os.path.join(db.DATA, "ldkey.json")


def _read():
    try:
        with open(_path()) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(d):
    with open(os.open(_path() + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(d, f)
    os.replace(_path() + ".tmp", _path())


def _hash(key):
    return hashlib.sha256(key.encode()).hexdigest()


def status():
    d = _read()
    return {"on": bool(d.get("hash")), "made": d.get("made"), "used": _used["at"] or None}


_used = {"at": 0}


def make():
    """A new key. The old one stops working. The server's id stays the same, so Library Doctor keeps its history."""
    key = "tnk_" + secrets.token_urlsafe(32)
    _write({"id": _read().get("id") or secrets.token_hex(8), "hash": _hash(key), "made": int(time.time())})
    _used["at"] = 0
    return key


def remove():
    d = _read()
    if d:
        _write({"id": d.get("id")})
    _used["at"] = 0


def allowed(key):
    want = _read().get("hash")
    ok = bool(want and key) and hmac.compare_digest(_hash(key), want)
    if ok:
        _used["at"] = int(time.time())
    return ok


# ---------- what's here ----------
def info(version):
    return {"id": _read().get("id") or "", "version": version, "name": "Tellynest", "scanning": library.state["running"] or _running.locked(), "last": library.state["last"],
            "error": library.state["error"], "watching": len(list(media.sessions.values()))}


def libraries():
    names = settings.get("libs")
    return [{"id": r, "kind": k, "title": names[r]["name"], "path": os.path.join(library.MEDIA, library.folder(r))}
            for r, k in library.active() if r in ROOTS and _known(r)]


def _known(root):
    """A folder most people don't have (Films in 4K, say) isn't a library until something has been in it."""
    with db.conn() as c:
        return bool(c.execute("SELECT 1 FROM files WHERE root=? LIMIT 1", (root,)).fetchone())


class _Facts:
    """What is known about titles, read once per request."""
    def __init__(self):
        self.found = titleinfo.load()
        self.theirs = (library._json("metadata.json") or {}).get("titles") or {}
        try:
            self.art = set(os.listdir(os.path.join(db.DATA, "art")))
        except OSError:
            self.art = set()

    def ids(self, key):
        """{"tmdb": .., "tvdb": .., "imdb": ..}: from the folder's name, or what TMDB answered"""
        _, by, ident = (key.split(":", 2) + ["", ""])[:3]
        out = {by: ident} if by in ("tmdb", "tvdb", "imdb") else {}
        if n := (self.found.get(key) or {}).get("tmdb"):
            out.setdefault("tmdb", str(n))
        return out

    def matched(self, key):
        """False only when it was looked up and not found. Not looked up yet, or nothing to look it up with: None."""
        if key in self.theirs:
            return True
        i = self.found.get(key)
        return bool(i["tmdb"]) if i and "tmdb" in i else True if self.ids(key) else None

    def poster(self, key, own):
        """False only when the details are here and the poster isn't."""
        if own(key) or library.art_name(key, "poster") in self.art:
            return True
        return False if key in self.theirs or (self.found.get(key) or {}).get("tmdb") else None


def _file(r):
    p = json.loads(r["probe"]) if r["probe"] else None
    v, a = (p or {}).get("video") or {}, ((p or {}).get("audio") or [{}])[0]
    secs = (p or {}).get("duration") or 0
    return {"path": r["path"], "size": r["size"], "container": os.path.splitext(r["path"])[1][1:].lower(), "known": bool(p), "duration": int(secs * 1000),
            "width": v.get("w") or 0, "height": v.get("h") or 0, "video": v.get("codec") or "", "audio": a.get("codec") or "", "bitrate": int(r["size"] * 8 / secs / 1000) if secs else 0}


def _files(rows, until):
    """Two copies of one thing are compared, so their length and picture have to be known: those are read now, if there's time."""
    out = []
    for r in rows:
        r = dict(r)
        if len(rows) > 1 and not r["probe"] and time.monotonic() < until:
            try:
                r["probe"] = json.dumps(media.probe(r))
            except (media.CantPlay, OSError, ValueError, KeyError, subprocess.SubprocessError):
                pass                    # damaged or gone: it stays "not known"
        out.append(_file(r))
    return out


def items(root, what, start=0, size=MOST, show=None, one=None, own=lambda key: None):
    """what: film, show, season or episode. show: only this show's (its key). one: only the item with this id."""
    if root not in ROOTS or what not in ("film", "show", "season", "episode"):
        raise ValueError("There's no such list.")
    facts, until, groups = _Facts(), time.monotonic() + 20, {}
    with db.conn() as c:
        rows = c.execute("""SELECT f.id, f.path, f.size, f.mtime, f.season, f.ep, f.ep_end, f.ep_title, f.probe, t.id tid, t.key, t.kind, t.title, t.year,
                            (SELECT e.title FROM episodes e WHERE e.key=t.key AND e.season=f.season AND e.ep=f.ep) named
                            FROM files f JOIN titles t ON t.id=f.title_id WHERE f.root=? AND (? IS NULL OR t.key=?)
                            ORDER BY t.title COLLATE NOCASE, t.key, f.season, f.ep, f.ep_end, f.path""", (root, show, show)).fetchall()
    for r in rows:
        if (r["kind"] == "film") != (what == "film"):
            continue
        # a double episode is an item of its own, so it's never taken for a second copy of its first half
        part = {"film": "", "show": "", "season": f"{r['season']}", "episode": f"{r['season']}x{r['ep']}-{r['ep_end']}"}[what]
        groups.setdefault(f"{what}|{root}|{part}|{r['key']}", []).append(r)
    ids = [i for i in groups if one is None or i == one]
    out = []
    for i in ids[start:start + min(size, MOST)]:
        g, r = groups[i], groups[i][0]
        x = {"id": i, "kind": what, "title_id": r["tid"], "title": r["title"], "year": r["year"], "ids": facts.ids(r["key"]), "matched": facts.matched(r["key"]),
             "poster": facts.poster(r["key"], own), "added": max(q["mtime"] for q in g)}
        if what in ("season", "episode"):
            x |= {"show": f"show|{root}||{r['key']}", "season": r["season"]}
        if what == "episode":
            x |= {"season_id": f"season|{root}|{r['season']}|{r['key']}", "ep": r["ep"], "ep_end": r["ep_end"], "name": r["named"] or r["ep_title"] or f"Episode {r['ep']}"}
        if what in ("film", "episode"):
            x["files"] = _files(g, until)
        if what == "show":
            x["episodes"] = len({(q["season"], q["ep"]) for q in g})
        out.append(x)
    return {"total": len(ids), "items": out}


def item(ident, own=lambda key: None):
    what, root, _, _ = (ident.split("|", 3) + ["", "", ""])[:4]
    got = items(root, what, one=ident, own=own)["items"]
    return got[0] if got else None


# ---------- the only thing it may ask for ----------
def rescan(ident=""):
    """Look at the folders again. With an item's id, its details are looked up again too."""
    if ident.count("|") >= 3:
        titleinfo.again(ident.split("|", 3)[3])
    _again.set()
    if _running.acquire(blocking=False):
        threading.Thread(target=_scan, daemon=True).start()


def _scan():
    """One at a time. Asked again meanwhile: once more afterwards, because the scan may already have passed that folder."""
    try:
        while _again.is_set():
            _again.clear()
            while not library.scan():
                time.sleep(1)
    finally:
        _running.release()
    if _again.is_set():
        rescan()
