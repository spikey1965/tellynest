"""0.52: Movie night. Someone picks who's watching; everyone opens the link on their own phone and says yes or no to each film;
the films everyone said yes to come first. Only films every one of them may open. Home only, website only, gone after 24 hours."""
import json
import random
import secrets
import time

from . import auth, db, downloads

LAST = 24 * 3600
MOST = 30
GOOD = 6.8                      # "highly rated": TMDB score at least this


def _prune(c):
    old = [r["id"] for r in c.execute("SELECT id FROM nights WHERE made<?", (int(time.time()) - LAST,))]
    for i in old:
        c.execute("DELETE FROM night_votes WHERE night=?", (i,))
        c.execute("DELETE FROM nights WHERE id=?", (i,))


def _name(r):
    return r["display"] or r["username"]


def choices(c, home, is_admin):
    """Who can be picked: the account and its profiles; an admin can add the other accounts too"""
    rows = c.execute("SELECT username, display, parent FROM users WHERE username=? OR parent=? ORDER BY parent IS NOT NULL, display COLLATE NOCASE", (home, home)).fetchall()
    out = [{"name": r["username"], "display": _name(r), "mine": True} for r in rows]
    if is_admin:
        out += [{"name": r["username"], "display": _name(r), "mine": False} for r in c.execute(
            "SELECT username, display FROM users WHERE parent IS NULL AND username<>? COLLATE NOCASE ORDER BY username COLLATE NOCASE", (home,))]
    return out


def _may_open(c, people):
    """Title ids of films every one of these people can open: their libraries, and each one's age limit"""
    ok = None
    for p in people:
        libs, who = downloads._libs(c, p)
        if libs is None:
            return set()
        ids = set()
        for r in c.execute("""SELECT DISTINCT t.id, t.cert FROM titles t JOIN files f ON f.title_id=t.id
                              WHERE t.kind='film' AND f.root IN (SELECT value FROM json_each(?))""", (json.dumps(libs),)):
            if not who["parent"] or auth.age_ok(r["cert"], who["maxage"], bool(who["unrated"])):
                ids.add(r["id"])
        ok = ids if ok is None else ok & ids
    return ok or set()


def make(c, host, home, is_admin, people, genre="", most_mins=0):
    _prune(c)
    allowed = {x["name"].lower(): x["name"] for x in choices(c, home, is_admin)}
    picked = list(dict.fromkeys([host] + [allowed[p.lower()] for p in people if p.lower() in allowed]))
    if len(picked) < 2:
        raise ValueError("Pick at least one more person.")
    ok = _may_open(c, picked)
    rows = {r["id"]: r for r in c.execute("SELECT id, key, title, rating, runtime, genres FROM titles WHERE kind='film'") if r["id"] in ok}

    def fits(r):
        return (not genre or genre in json.loads(r["genres"] or "[]")) and (not most_mins or (r["runtime"] or 0) and r["runtime"] <= most_mins)
    rows = {i: r for i, r in rows.items() if fits(r)}
    seen = {r["key"] for r in c.execute(f"SELECT key FROM progress WHERE done=1 AND username IN ({','.join('?' * len(picked))})", picked)}
    by_key = {r["key"]: i for i, r in rows.items()}
    wanted = [by_key[r["key"]] for r in c.execute(f"SELECT key FROM watchlist WHERE username IN ({','.join('?' * len(picked))}) ORDER BY added DESC", picked)
              if r["key"] in by_key]
    rated = sorted((i for i, r in rows.items() if r["key"] not in seen and (r["rating"] or 0) >= GOOD), key=lambda i: -(rows[i]["rating"] or 0))[:120]
    random.shuffle(rated)
    pool = list(dict.fromkeys(wanted + rated))[:MOST]
    if not pool:
        raise ValueError("No films fit all of you. Try another genre or length.")
    random.shuffle(pool)
    nid = secrets.token_urlsafe(9)
    c.execute("INSERT INTO nights VALUES(?,?,?,?,?)", (nid, host, json.dumps(picked), json.dumps(pool), int(time.time())))
    return nid


def _night(c, nid, user):
    _prune(c)
    n = c.execute("SELECT * FROM nights WHERE id=?", (nid,)).fetchone()
    if not n or user.lower() not in [p.lower() for p in json.loads(n["people"])]:
        raise LookupError                          # not there, or not one of the people: the same answer
    return n


def show(c, nid, user):
    n = _night(c, nid, user)
    people, pool = json.loads(n["people"]), json.loads(n["pool"])
    names = {r["username"].lower(): _name(r) for r in c.execute(f"SELECT username, display FROM users WHERE username IN ({','.join('?' * len(people))})", people)}
    films = {r["id"]: r for r in c.execute(f"SELECT id, title, year, runtime, overview, cert, genres, rating FROM titles WHERE id IN ({','.join('?' * len(pool))})", pool)}
    votes = c.execute("SELECT username, title_id, yes FROM night_votes WHERE night=?", (nid,)).fetchall()
    mine = {v["title_id"]: bool(v["yes"]) for v in votes if v["username"].lower() == user.lower()}
    done = {p: sum(1 for v in votes if v["username"].lower() == p.lower()) for p in people}
    yes = {}
    for v in votes:
        if v["yes"]:
            yes.setdefault(v["title_id"], []).append(names.get(v["username"].lower(), v["username"]))
    items = [{"id": i, "title": f["title"], "year": f["year"], "runtime": f["runtime"], "overview": f["overview"], "cert": f["cert"],
              "genres": json.loads(f["genres"] or "[]")[:3], "rating": f["rating"]} for i in pool if (f := films.get(i))]
    ranked = sorted((x for x in items if yes.get(x["id"])), key=lambda x: (-len(yes[x["id"]]), pool.index(x["id"])))
    return {"id": nid, "host": names.get(n["username"].lower(), n["username"]), "made": n["made"], "ends": n["made"] + LAST,
            "people": [{"name": names.get(p.lower(), p), "voted": done[p], "of": len(items)} for p in people],
            "items": items, "mine": mine,
            "everyone": [x["id"] for x in ranked if len(yes[x["id"]]) == len(people)],
            "most": [{"id": x["id"], "yes": yes[x["id"]]} for x in ranked]}


def vote(c, nid, user, title_id, yes):
    n = _night(c, nid, user)
    if title_id not in json.loads(n["pool"]):
        raise LookupError
    c.execute("INSERT OR REPLACE INTO night_votes VALUES(?,?,?,?)", (nid, user, title_id, int(bool(yes))))


def mine(c, user):
    _prune(c)
    out = []
    for n in c.execute("SELECT * FROM nights ORDER BY made DESC"):
        if user.lower() in [p.lower() for p in json.loads(n["people"])]:
            out.append({"id": n["id"], "made": n["made"], "people": len(json.loads(n["people"]))})
    return out
