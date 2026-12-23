"""0.53 (Stage E): the first-run setup, for a brand-new install with no accounts yet.

Anyone on the network could open a fresh install, so the first admin account needs the setup code that the server prints in its
own log when it starts with no accounts. Once there is any account, the setup is gone for good: every step answers 404.
Nothing here ever runs on an install that already has people on it."""
import logging
import os
import re
import secrets
import time

from . import auth, db, library, settings

CODE = None                         # the one-time code, only while there are no accounts
log = logging.getLogger("tellynest")
FILMS, SHOWS = "film", "show"
LOOK = 300                          # folders looked at per top folder, so a huge library is still quick
SEASON = re.compile(r"^(season|series|staffel|saison)\s*\d+$|^specials$", re.I)


def needed(c=None):
    if c is None:
        with db.conn() as c:
            return needed(c)
    return c.execute("SELECT 1 FROM users LIMIT 1").fetchone() is None


def start():
    """At start-up: with no accounts, make a code and say it in the log, where only whoever runs the server can see it."""
    global CODE
    if not needed():
        CODE = None
        return
    CODE = _code()
    msg = f"Tellynest has no accounts yet. Open it in a browser and use this setup code: {CODE}"
    log.warning(msg)
    print(msg, flush=True)


def _code():
    a = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"         # no 0/O or 1/I to mix up
    return "".join(secrets.choice(a) for _ in range(4)) + "-" + "".join(secrets.choice(a) for _ in range(4))


def make_admin(code, username, password):
    """The first account, an admin. Returns a session token."""
    now = int(time.time())
    auth._count_try(now, (("setup", 5, 300),))
    if not needed() or not CODE:
        raise LookupError("This server is already set up.")
    if not secrets.compare_digest(re.sub(r"[^A-Z0-9]", "", (code or "").upper()), CODE.replace("-", "")):
        raise ValueError("That setup code isn't right. It's in the server's log, the line that says \"setup code\".")
    auth.check_name(username)
    salt, h, n = auth.new_hash(password)
    a = settings.get("audio")
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        if not needed(c):                          # two at once: only the first one counts
            raise LookupError("This server is already set up.")
        c.execute("INSERT INTO users(username, salt, hash, iterations, role, created, audio, subs, sublang) VALUES(?,?,?,?,'admin',?,?,?,?)",
                  (username, salt, h, n, now, a["lang"], a["subs"], a["sublang"]))
        c.execute("DELETE FROM login_fail WHERE ip='setup'")
    settings.save({"checklist": {"on": 1, "skip": []}})
    _forget()
    return auth.new_session(username, "Setup")


def _forget():
    global CODE
    CODE = None


# ---------- finding the media folders ----------
def _look(top):
    """How many film folders and show folders are in here, from their layout."""
    films = shows = 0
    try:
        names = sorted(os.listdir(top))[:LOOK]
    except OSError:
        return 0, 0
    for d in names:
        p = os.path.join(top, d)
        if d.startswith(".") or not os.path.isdir(p):
            continue
        kind = None
        for dp, dirs, files in os.walk(p):
            dirs[:] = [x for x in dirs if not x.startswith(".") and x.lower() not in library.SKIP_DIRS]
            if dp.count(os.sep) - p.count(os.sep) > 2:
                dirs[:] = []
            if any(SEASON.match(x) for x in dirs) or any(library.parse_episode(f) for f in files if f.lower().endswith(library.VIDEO)):
                kind = SHOWS
                break
            if any(f.lower().endswith(library.VIDEO) and not f.startswith(".") for f in files):
                kind = kind or FILMS
        films += kind == FILMS
        shows += kind == SHOWS
    return films, shows


def folders():
    """What's in /media, and which folder looks like which library."""
    found = []
    try:
        names = sorted(os.listdir(library.MEDIA))
    except OSError:
        names = []
    for d in names:
        p = os.path.join(library.MEDIA, d)
        if d.startswith(".") or not os.path.isdir(p) or not settings.FOLDER.fullmatch(d):
            continue
        films, shows = _look(p)
        found.append({"folder": d, "films": films, "shows": shows})
    pick, used = {}, set()
    for root, kind in library.ROOTS:
        if root == "sports":
            continue
        uhd = root.endswith("4k")
        best = None
        for f in found:
            name = f["folder"].lower()
            fits = (f["films"] > f["shows"]) if kind == "film" else (f["shows"] > f["films"])
            is_uhd = bool(re.search(r"4k|uhd|2160", name))
            if f["folder"] in used or not fits or is_uhd != uhd:
                continue
            score = (name == root, f["films"] + f["shows"])
            if best is None or score > best[0]:
                best = (score, f["folder"])
        if best:
            pick[root] = best[1]
            used.add(best[1])
    loose = sum(1 for d in names if d.lower().endswith(library.VIDEO))
    return {"media": library.MEDIA, "found": found, "pick": pick, "loose": loose}


def use_folders(pick):
    """Keep the choice: each library its folder, the ones with none switched off, then look through them."""
    if not isinstance(pick, dict) or not set(pick) <= set(settings.LIBS) - {"sports"}:
        raise ValueError("That isn't one of the libraries.")
    there = {f["folder"] for f in folders()["found"]}
    for v in pick.values():
        if v and v not in there:
            raise ValueError(f"There's no folder called {v} in {library.MEDIA}.")
    if len([v for v in pick.values() if v]) != len({v for v in pick.values() if v}):
        raise ValueError("Give each library its own folder.")
    if not any(pick.values()):
        raise ValueError("Pick a folder for at least one library.")
    libs = settings.get("libs")
    for root in libs:
        libs[root]["on"] = bool(pick.get(root)) if root != "sports" else False
    settings.save({"libs": libs, "folders": {k: v for k, v in pick.items() if v}})
