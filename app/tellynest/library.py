"""Finds films and episodes from file and folder names. Media is only ever read."""
import hashlib
import json
import logging
import os
import re
import threading
import time

from . import db, settings

log = logging.getLogger("tellynest.library")
MEDIA = os.environ.get("TELLYNEST_MEDIA", "/media")
ROOTS = (("movies", "film"), ("movie4k", "film"), ("tv", "show"), ("tv4k", "show"), ("sports", "show"))       # sports: Sportarr's folder, a league is a show
VIDEO = (".mkv", ".mp4", ".m4v", ".avi", ".mov", ".ts", ".webm")
FOLDER = re.compile(r"^(?P<title>.+?)(?:\s+\((?P<year>\d{4})\))?(?:\s*\{(?P<src>tmdb|tvdb|imdb)-(?P<id>\w+)\})?\s*$")
EPISODE = re.compile(r"S(\d{1,4})E(\d{1,4})(?:-?E(\d{1,4})|-(\d{2,3})(?!\d))?", re.I)
EXTRA_KINDS = {"trailer": "Trailer", "featurette": "Featurette", "behindthescenes": "Behind the scenes", "deleted": "Deleted scene", "interview": "Interview"}
SKIP_DIRS = {"plex versions"}          # Plex's own copies
EXTRA_DIRS = {"trailers", "extras", "featurettes", "behind the scenes", "deleted scenes", "interviews", "samples", "sample"}
INFO = "tmdb-info.json"             # 0.72: what titleinfo.py found; Radarr's and Sonarr's own details win
_lock = threading.Lock()
state = {"running": False, "last": None, "error": None, "files": 0, "titles": 0}


def parse_folder(name, kind):
    m = FOLDER.match(name)
    title = m["title"].strip()
    year = int(m["year"]) if m["year"] else None
    ident = f"{m['src']}:{m['id']}" if m["id"] else f"name:{title.lower()}:{year or ''}"
    return f"{kind}:{ident}", title, year


def parse_episode(name):
    """(season, first episode, last episode, title from the file name) or None"""
    m = EPISODE.search(name)
    if not m:
        return None
    first = int(m[2])
    last = int(m[3] or m[4] or first)
    rest = os.path.splitext(name[m.end():])[0]
    return int(m[1]), first, max(first, last), re.sub(r"^\s*-\s*", "", rest.split("[")[0]).strip()


def is_extra(rel):
    parts = rel.split("/")
    stem = os.path.splitext(parts[-1])[0].lower()
    return any(p.lower() in EXTRA_DIRS for p in parts[:-1]) or stem.endswith(("-sample", *("-" + k for k in EXTRA_KINDS)))


def extra_name(rel):
    """What to call an extra, or None for samples"""
    stem = os.path.splitext(os.path.basename(rel))[0]
    if stem.lower().endswith("-sample") or any(p.lower() in ("sample", "samples") for p in rel.split("/")[:-1]):
        return None
    for k, n in EXTRA_KINDS.items():
        if stem.lower().endswith("-" + k):
            return n
    return stem


def label(name, uhd):
    tags = [t for t in re.findall(r"\[([^\]]+)\]", name) if not re.match(r"^(h|x)26[45]$", t)]
    return " · ".join(tags) or ("4K" if uhd else "Video")


def folder(root):
    """The library's folder under /media: its own name unless the setup picked another (0.53)."""
    return settings.get("folders").get(root, root)


def _walk(root, kind, episodes=True, extras=None):
    base = os.path.join(MEDIA, folder(root))
    for d in sorted(os.listdir(base)):
        top = os.path.join(base, d)
        if d.startswith(".") or not os.path.isdir(top):
            continue
        key, title, year = parse_folder(d, kind)
        for dp, dirs, names in os.walk(top):
            dirs[:] = [x for x in dirs if x.lower() not in SKIP_DIRS and (extras is not None or x.lower() not in EXTRA_DIRS)]
            for n in names:
                path = os.path.join(dp, n)
                if not n.lower().endswith(VIDEO) or n.startswith("."):
                    continue
                if is_extra(rel := os.path.relpath(path, top)):
                    if extras is not None and (what := extra_name(rel)):
                        extras.append((key, path, what))
                    continue
                ep = parse_episode(n) if kind == "show" else None
                if kind == "show" and episodes and not ep:
                    continue
                try:
                    st = os.stat(path)
                except OSError:
                    continue            # moved away while scanning
                yield key, title, year, path, st, ep


def save_extras(c, root, extras):
    c.execute("CREATE TEMP TABLE IF NOT EXISTS seen_extra(path TEXT PRIMARY KEY)")
    c.execute("DELETE FROM seen_extra")
    for key, path, what in extras:
        try:
            st = os.stat(path)
        except OSError:
            continue
        c.execute("INSERT OR IGNORE INTO seen_extra VALUES(?)", (path,))
        c.execute("""INSERT INTO files(title_id,root,path,size,mtime,label,uhd) SELECT id,?,?,?,?,?,0 FROM titles WHERE key=?
                     ON CONFLICT(path) DO UPDATE SET title_id=excluded.title_id, root=excluded.root, label=excluded.label,
                     probe=CASE WHEN size=excluded.size AND mtime=excluded.mtime THEN probe END, size=excluded.size, mtime=excluded.mtime""",
                  ("extra:" + root, path, st.st_size, int(st.st_mtime), what, key))
    c.execute("DELETE FROM files WHERE root=? AND path NOT IN (SELECT path FROM seen_extra)", ("extra:" + root,))


def scan_soon():
    """Trailers of films and shows that aren't here yet. Agregarr puts them in /media/placeholder/<library>/<title>."""
    for root, kind in active():
        best = {}
        try:
            for key, title, year, path, st, _ in _walk(f"placeholder/{root}", kind, False):
                m = re.search(r"\{(tmdb|tvdb|imdb)-(\w+)\}", os.path.basename(path))      # the id is in the file name, not the folder's
                key = f"{kind}:{m[1]}:{m[2]}" if m else key
                if key not in best or st.st_size > best[key][3].st_size:
                    best[key] = (title, year, path, st)
        except OSError:
            best = {}                   # no such folder: nothing is coming soon in this library
        with db.conn() as c:
            c.executemany("DELETE FROM files WHERE id=?", [(r["id"],) for r in c.execute("SELECT id, path FROM files WHERE root=?", ("soon:" + root,)).fetchall()
                                                           if r["path"] not in {b[2] for b in best.values()}])
            for key, (title, year, path, st) in best.items():
                c.execute("INSERT OR IGNORE INTO titles(key, kind, title, year) VALUES(?,?,?,?)", (key, kind, title, year))
                c.execute("""INSERT INTO files(title_id,root,path,size,mtime,label,uhd) SELECT id,?,?,?,?,'Trailer',0 FROM titles WHERE key=?
                             ON CONFLICT(path) DO UPDATE SET title_id=excluded.title_id,
                             probe=CASE WHEN size=excluded.size AND mtime=excluded.mtime THEN probe END, size=excluded.size, mtime=excluded.mtime""",
                          ("soon:" + root, path, st.st_size, int(st.st_mtime), key))


def active():
    """Libraries that are switched on. The others keep their list, so switching one back on is quick."""
    on = settings.libs_on()
    return [(r, k) for r, k in ROOTS if r in on]


AFTER = []          # run after each scan that worked, e.g. downloads.check: "Ready to watch" notices


def scan():
    if not _lock.acquire(blocking=False):
        return False
    state.update(running=True, error=None)
    try:
        t, libs, missing = time.time(), active(), 0
        for root, kind in libs:
            try:
                extras = []
                found = list(_walk(root, kind, extras=extras))
            except FileNotFoundError:            # 0.75.4: most people don't have all five folders, so only one that used to have something, or was picked by hand, is worth a warning
                missing += 1
                with db.conn() as c:
                    if c.execute("SELECT 1 FROM files WHERE root=?", (root,)).fetchone():
                        state["error"] = f"The {folder(root)} folder can't be found, so the old list was kept"
                    elif folder(root) != root:   # picked by hand, so it should be there
                        state["error"] = f"The {folder(root)} folder can't be found"
                continue
            except OSError as e:
                state["error"] = f"{root}: {type(e).__name__}"
                continue
            with db.conn() as c:
                have = c.execute("SELECT COUNT(*) FROM files WHERE root=?", (root,)).fetchone()[0]
                if not found and have:       # unplugged or unmounted folder: keep what we know
                    state["error"] = f"{root} looks empty, kept the old list"
                    continue
                ids = {r["key"]: r["id"] for r in c.execute("SELECT id, key FROM titles")}
                seen = set()
                for key, title, year, path, st, ep in found:
                    if key not in ids:
                        ids[key] = c.execute("INSERT INTO titles(key, kind, title, year) VALUES(?,?,?,?)",
                                             (key, kind, title, year)).lastrowid
                    uhd = int(root.endswith("4k") or "2160p" in path)
                    s, e1, e2, et = ep or (None, None, None, "")
                    c.execute("""INSERT INTO files(title_id,root,path,size,mtime,season,ep,ep_end,label,uhd,ep_title)
                                 VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(path) DO UPDATE SET title_id=excluded.title_id,
                                 probe=CASE WHEN size=excluded.size AND mtime=excluded.mtime THEN probe END,
                                 size=excluded.size, mtime=excluded.mtime, season=excluded.season, ep=excluded.ep,
                                 ep_end=excluded.ep_end, label=excluded.label, uhd=excluded.uhd, ep_title=excluded.ep_title""",
                              (ids[key], root, path, st.st_size, int(st.st_mtime), s, e1, e2,
                               label(os.path.basename(path), uhd), uhd, et))
                    seen.add(path)
                gone = [r["id"] for r in c.execute("SELECT id, path FROM files WHERE root=?", (root,)) if r["path"] not in seen]
                c.executemany("DELETE FROM files WHERE id=?", [(i,) for i in gone])
                save_extras(c, root, extras)
        if libs and missing == len(libs) and not state["error"]:
            state["error"] = "None of the folders could be found. Check them in Settings, Libraries."
        scan_soon()
        with db.conn() as c:
            c.execute("UPDATE titles SET added=COALESCE((SELECT MAX(mtime) FROM files WHERE title_id=titles.id AND root NOT LIKE '%:%'), added)")
        load_metadata()
        load_details()
        with db.conn() as c:
            state["files"] = c.execute("SELECT COUNT(*) FROM files WHERE root NOT LIKE '%:%'").fetchone()[0]
            state["titles"] = c.execute("SELECT COUNT(DISTINCT title_id) FROM files WHERE root NOT LIKE '%:%'").fetchone()[0]
        state["last"] = int(time.time())
        log.info("scan: %s files, %s titles in %.1f s", state["files"], state["titles"], time.time() - t)
        for fn in AFTER:
            try:
                fn()
            except Exception:
                log.exception("after scan")
    except Exception as e:
        state["error"] = f"{type(e).__name__}: {e}"
        log.exception("scan failed")
    finally:
        state["running"] = False
        _lock.release()
    return True


def _json(name):
    """One of the files in /config, or None when there isn't one"""
    try:
        with open(os.path.join(db.DATA, name)) as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def load_metadata():
    """Descriptions written by tools/import_metadata.py (read from Radarr/Sonarr on the host)."""
    data = _json("metadata.json") or {}
    mine = {k: i for k, i in (_json(INFO) or {}).items() if i.get("tmdb") and k not in data.get("titles", {})}
    if not data and not mine:
        return
    data = {"titles": data.get("titles", {}) | {k: i["title"] for k, i in mine.items()}, "episodes": data.get("episodes", []) + [[k, *e] for k, i in mine.items() for e in i["episodes"]]}
    with db.conn() as c:
        for key, m in data["titles"].items():
            c.execute("UPDATE titles SET title=?, year=COALESCE(?,year), overview=?, genres=?, rating=?, cert=?, runtime=?, cinema=?, home=?, collection=? WHERE key=?",
                      (m["title"], m["year"], m["overview"], json.dumps(m["genres"]), m["rating"], m["cert"], m["runtime"], m.get("cinema"), m.get("home"), m.get("collection"), key))
        c.execute("DELETE FROM episodes")
        c.executemany("INSERT OR REPLACE INTO episodes VALUES(?,?,?,?,?)", data["episodes"])


def load_details():
    """Cast, reviews and similar titles, also written by tools/import_metadata.py."""
    data, mine = _json("details.json"), _json(INFO)
    if data is None and mine is None:
        return
    data = {k: {"cast": i["cast"], "directors": i["directors"], "scores": i["scores"]} for k, i in (mine or {}).items() if i.get("tmdb")} | (data or {})
    with db.conn() as c:
        c.execute("DELETE FROM people_in")
        c.execute("DELETE FROM details")
        for key, d in data.items():
            c.executemany("INSERT INTO people_in VALUES(?,?,?,?,?)", [(key, i, *x) for i, x in enumerate(d["cast"])])
            c.execute("INSERT INTO details(key, directors, reviews, similar, latest, scores, words) VALUES(?,?,?,?,?,?,?)",
                      (key, *(json.dumps(d.get(k, [])) for k in ("directors", "reviews", "similar", "latest")), json.dumps(d.get("scores") or {}), json.dumps(d.get("words", []))))


def set_name(title):
    """A film series as it's shown: "Blade Runner Collection" is "Blade Runner"."""
    return re.sub(r"\s+Collection$", "", title or "")


def set_art(name):
    """The file name of a box set's own picture. The end keeps names without plain letters apart."""
    return art_name(f"boxset:{name[:80]}:{hashlib.sha256(name.encode()).hexdigest()[:8]}", "poster")


def art_name(key, what):
    return re.sub(r"[^A-Za-z0-9]+", "-", key) + f"-{what}.jpg"
