"""0.76: requests from people who aren't an admin.

Everyone's setting is "no", "ask" (an admin says yes first) or "yes" (it goes straight through), with a limit for a week. What someone asks for
is kept here, in petitions, and never in requests: that table is what Radarr and Sonarr are sent from, so nothing gets there without a yes.
They pick the title and the seasons. The quality is the admin's."""
import json
import logging
import time

from . import alerts, arrs, asks, auth, db, downloads

log = logging.getLogger("tellynest")
HOW, WEEK, KEEP, AGAIN = ("no", "ask", "yes"), 7 * 86400, 90 * 86400, 30 * 86400
MOST = (0, 1, 2, 3, 5, 10, 20)          # a week, 0 = no limit
SAYS = {"waiting": "Waiting for an OK", "declined": "Not this time"}


def level(acct, role, outside):
    """What this visitor may do: "no", "ask" or "yes" """
    if arrs.host_jobs():
        return "yes" if role == "admin" and not acct["tv"] else "no"
    if acct["tv"] or acct.get("maxage") is not None:
        return "no"
    if role == "admin":
        return "yes"
    how = acct.get("ask") or "no"
    return "ask" if outside and how == "yes" else how          # away from home nobody is an admin, and nothing starts by itself


def libs(kind, acct, role):
    """The connected Radarrs or Sonarrs this person can see the result of; an admin has them all"""
    return [k for k in asks.conns(kind) if role == "admin" or k in acct["libs"]]


def used(c, home):
    return [r["at"] for r in c.execute("SELECT at FROM petitions WHERE home=? AND state<>'declined' AND at>? ORDER BY at", (home, int(time.time()) - WEEK))]


def left(c, acct):
    """How many more this week, for the account and its profiles together. None: no limit"""
    most = acct.get("ask_most") or 0
    return max(0, most - len(used(c, acct["home"]))) if most else None


def add(user, acct, item, lib, seasons, more, state):
    """Write it down once. Returns False when they'd already asked."""
    kind = item["kind"]
    seasons = sorted({n for n in seasons or [] if isinstance(n, int) and not isinstance(n, bool) and 0 <= n < 10000}) if kind == "show" else []
    if kind == "show" and ":tvdb:" not in item["key"]:
        raise ValueError("TheTVDB doesn't have this series yet, so Sonarr can't get it.")
    if kind == "show" and not seasons and not more:
        raise ValueError("Pick at least one season.")
    now = int(time.time())
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        c.execute("DELETE FROM petitions WHERE state<>'waiting' AND at<?", (now - KEEP,))
        old = c.execute("SELECT id FROM petitions WHERE username=? AND key=? AND state='waiting'", (user, item["key"])).fetchone()
        if old:
            return False
        if left(c, acct) == 0:
            at = used(c, acct["home"])[-acct["ask_most"]] + WEEK
            raise ValueError(f"That's your {acct['ask_most']} for this week. You can ask again on {time.strftime('%A', time.localtime(at))}.")
        here = bool(downloads._real(c, item["key"], acct["libs"]))
        c.execute("""INSERT INTO petitions(username, home, key, kind, tmdb, tvdb, title, lib, seasons, more, here, state, at, decided) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (user, acct["home"], item["key"], kind, item["tmdb"], item.get("tvdb"), item["title"][:200], lib, json.dumps(seasons), int(bool(more)), int(here), state, now, now if state == "approved" else 0))
        if state == "waiting":
            text = f"{called(c, user)} asked for {item['title']}"
            tell_admins(c, text)
    if state == "waiting":
        phone("Tellynest: a request", text + ". Say yes or no in Settings > Requests.")
    return True


def called(c, user):
    r = c.execute("SELECT username, display, parent FROM users WHERE username=?", (user,)).fetchone()
    return f"{r['display']} ({r['parent']})" if r and r["parent"] else r["username"] if r else user


def tell(c, user, key, text, link):
    c.execute("INSERT INTO notices(username, key, title_id, text, at, seen, link) VALUES(?,?,NULL,?,?,0,?)", (user, key, text[:300], int(time.time()), link))


def tell_admins(c, text):
    for r in c.execute("SELECT username FROM users WHERE role='admin' AND parent IS NULL").fetchall():
        tell(c, r["username"], "", text, "#/settings/requests")


def phone(title, text):
    """To the admin's Gotify, when there is one. Nobody waits for it."""
    def go():
        try:
            if alerts.saved().get("token"):
                alerts.send(title, text, 5)
        except Exception as e:
            log.info("requests: Gotify: %s", e)
    alerts._start(go)


def ref(r):
    return ("m" if r["kind"] == "film" else "t") + str(r["tmdb"])


def item(key):
    """What was asked for, from what was written down then: it may have left Discover since"""
    with db.conn() as c:
        r = c.execute("SELECT * FROM petitions WHERE key=? AND state='waiting' ORDER BY at, id LIMIT 1", (key,)).fetchone()
    return dict(r) if r else None


def approve(key, pick, seasons, more):
    """One yes answers everyone who's waiting for this title"""
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        l = c.execute("SELECT * FROM petitions WHERE key=? AND state='waiting' ORDER BY at, id", (key,)).fetchall()
        if not l:
            raise LookupError
        first = dict(l[0])
        asks.ask(c, first["username"], first, pick, seasons, more)          # a wrong choice stops here, and nothing was changed
        c.execute("UPDATE petitions SET state='approved', decided=?, lib=?, seasons=CASE kind WHEN 'show' THEN ? ELSE seasons END WHERE key=? AND state='waiting'", (int(time.time()), pick.split(":")[0], json.dumps(sorted(set(seasons or []))), key))
        for r in l:
            downloads.want(c, r["username"], key, r["title"])
            tell(c, r["username"], key, f"{r['title']}: your request was approved", "#/discover/" + ref(r))
    return first


def decline(key, note):
    note = " ".join((note or "").split())[:200]
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        l = c.execute("SELECT * FROM petitions WHERE key=? AND state='waiting'", (key,)).fetchall()
        if not l:
            raise LookupError
        c.execute("UPDATE petitions SET state='declined', note=?, decided=? WHERE key=? AND state='waiting'", (note, int(time.time()), key))
        for r in l:
            tell(c, r["username"], key, f"{r['title']}: not this time" + (f". {note}" if note else ""), "#/discover/" + ref(r))


def cancel(user, key):
    with db.conn() as c:
        return c.execute("DELETE FROM petitions WHERE username=? AND key=? AND state='waiting'", (user, key)).rowcount


def mine(c, user):
    """{key: how their own request stands}, only while that's still news"""
    out = {}
    for r in c.execute("SELECT * FROM petitions WHERE username=? AND (state='waiting' OR state='declined' AND decided>?) ORDER BY at, id", (user, int(time.time()) - AGAIN)):
        out[r["key"]] = {"state": r["state"], "said": SAYS[r["state"]], "note": r["note"], "tmdb": r["tmdb"], "kind": r["kind"]}
    done = {r["key"]: r["at"] for r in c.execute("SELECT key, max(at) at FROM petitions WHERE username=? AND state='approved' GROUP BY key", (user,))}
    return {k: v for k, v in out.items() if v["state"] == "waiting" or k not in done or c.execute("SELECT 1 FROM petitions WHERE username=? AND key=? AND state='declined' AND at>=?", (user, k, done[k])).fetchone()}


def own(c, user):
    """Someone's own list, for the top of Discover"""
    out = []
    for r in c.execute("""SELECT p.*, q.state qs, q.note qn FROM petitions p LEFT JOIN requests q ON q.key=p.key WHERE p.username=? ORDER BY p.at DESC, p.id DESC LIMIT 20""", (user,)):
        said, note = (SAYS[r["state"]], r["note"]) if r["state"] != "approved" else (asks.SAID.get(r["qs"], "Approved"), r["qn"] or "")
        out.append({"key": r["key"], "ref": ref(r), "title": r["title"], "at": r["at"], "state": r["state"], "said": "In the library" if r["state"] == "approved" and r["qs"] == "available" else said, "note": note, "seasons": json.loads(r["seasons"])})
    return out


def page():
    """Settings > Requests"""
    with db.conn() as c:
        wait = {}
        for r in c.execute("SELECT * FROM petitions WHERE state='waiting' ORDER BY at, id"):
            w = wait.setdefault(r["key"], {"key": r["key"], "ref": ref(r), "kind": r["kind"], "title": r["title"], "at": r["at"], "who": [], "seasons": [], "more": False})
            w["who"].append(called(c, r["username"]))
            w["seasons"] = sorted(set(w["seasons"]) | set(json.loads(r["seasons"])))
            w["more"] |= bool(r["more"])
        going = [{"ref": ref(r), "title": r["title"], "at": r["at"], "who": called(c, r["username"]), "bad": r["state"] == "failed", "said": f"Sending to {asks.app_name(r['kind'])}" if r["state"] == "queued" else asks.SAID.get(r["state"], ""), "note": r["note"]}
                 for r in c.execute("SELECT * FROM requests WHERE state<>'available' ORDER BY at DESC LIMIT 60")]
        no = [{"ref": ref(r), "title": r["title"], "at": r["decided"], "who": called(c, r["username"]), "note": r["note"]} for r in c.execute("SELECT * FROM petitions WHERE state='declined' ORDER BY decided DESC LIMIT 20")]
        people = [{"username": r["username"], "admin": r["role"] == "admin", "how": r["asking"], "most": r["ask_most"], "used": len(used(c, r["username"]))} for r in c.execute("SELECT * FROM users WHERE parent IS NULL ORDER BY role, username")]
    return {"waiting": list(wait.values()), "going": going, "declined": no, "people": people, "limits": MOST}


def waiting():
    with db.conn() as c:
        return c.execute("SELECT count(DISTINCT key) FROM petitions WHERE state='waiting'").fetchone()[0]


def allow(name, how, most):
    if how not in HOW or most not in MOST:
        raise ValueError("Pick from the list.")
    with db.conn() as c:
        if not c.execute("UPDATE users SET asking=?, ask_most=? WHERE username=? AND parent IS NULL", (how, most, name)).rowcount:
            raise ValueError("That account no longer exists.")


def moved(c, key, title, state, note):
    """From the sending thread: it has only just come in, or can't be had. New seasons of something that was here already make no "Ready to watch" by themselves."""
    now, l = int(time.time()), c.execute("SELECT * FROM petitions WHERE key=? AND state='approved' AND told=0", (key,)).fetchall()
    if not l:
        return
    c.execute("UPDATE petitions SET told=? WHERE key=? AND state='approved' AND told=0", (now, key))
    if state == "failed":
        tell_admins(c, f"The request for {title} didn't go through" + (f": {note}" if note else ""))
        return
    for r in l:
        if r["here"]:
            n = json.loads(r["seasons"])
            tell(c, r["username"], key, f"Ready to watch: {title}" + (f", season {', '.join(map(str, n))}" if n else ", new episodes"), "#/discover/" + ref(r))
