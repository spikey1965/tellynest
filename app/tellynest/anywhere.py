"""Anywhere Access (0.63): watching away from home. On or off, its limits, and whether the way in works.

Visitors from the internet come through a separate entrance, which marks everything it passes on (main.OUTSIDE).
Tellynest can't touch the router. Switched off, it turns visitors away by itself at once and leaves a note (off_note) for the server's own job,
which then closes the port. The job writes what it sees to STATUS, in a folder Tellynest can only read. Without that job the page says so."""
import ipaddress
import json
import os
import threading
import time
from collections import deque

from . import auth, db, media, settings

STATUS = os.environ.get("TELLYNEST_DOOR_STATUS", "/door/status.json")
OLD = 15 * 60                   # the job runs every 5 minutes: older than this and it has stopped
RECENT = 15 * 60
_lock = threading.Lock()
_seen, _fails = {}, deque(maxlen=20)            # in memory only: who came in, and wrong sign-ins


def off_note():
    return os.path.join(db.DATA, "anywhere-off")


def on():
    return bool(settings.get("anywhere")["on"])


def note():
    """Tell the server's job what was chosen. Also done at every start, so a restored backup is followed too."""
    try:
        if on():
            if os.path.lexists(off_note()):
                os.unlink(off_note())
        else:
            with open(off_note(), "w", encoding="utf-8") as f:
                f.write("Anywhere Access is switched off in Tellynest's settings.\n")
    except OSError as e:
        media.log.warning("Anywhere Access couldn't leave its note for the server: %s", e)


def home_address(ip):
    try:
        a = ipaddress.ip_address(ip)
        return a.is_private or a.is_loopback
    except ValueError:
        return False


def came_in(key, user, ip):
    with _lock:
        if len(_seen) > 300:
            for k in sorted(_seen, key=lambda k: _seen[k]["at"])[:100]:
                del _seen[k]
        _seen[key] = {"user": user, "ip": ip, "at": time.time(), "first": _seen.get(key, {}).get("first") or time.time()}


def failed(name, ip):
    """The name is only kept when it's a real account: people type their password in the wrong box"""
    with db.conn() as c:
        r = c.execute("SELECT username FROM users WHERE username=? AND parent IS NULL", (name,)).fetchone()
    with _lock:
        _fails.appendleft({"name": r["username"] if r else None, "ip": ip, "at": int(time.time())})


def stop(user=None):
    """End what's playing away from home: everyone's, or one account's with its profiles"""
    for s in list(media.sessions.values()):
        if s.outside and (user is None or s.user.lower() == user.lower() or s.user.lower().startswith(user.lower() + "~")):
            media.stop(s.id, s.user)


def save(changes):
    if not isinstance(changes, dict):
        raise ValueError("Pick these settings from the lists.")
    v = settings.get("anywhere") | changes
    settings.save({"anywhere": v})
    note()
    if not v["on"]:
        stop()
        with _lock:
            _seen.clear()


def allow(name, yes):
    with db.conn() as c:
        if not c.execute("UPDATE users SET away=? WHERE username=? AND parent IS NULL", (int(yes), name)).rowcount:
            raise ValueError("That account no longer exists.")
    if not yes:
        stop(name)
        with _lock:
            for k in [k for k, v in _seen.items() if v["user"].split("~")[0].lower() == name.lower()]:
                del _seen[k]


def status():
    """What the server's job last saw, or None without one"""
    try:
        with open(STATUS, encoding="utf-8") as f:
            d = json.loads(f.read(5000))
        return {"at": int(d["at"]), "port": d["port"] if d.get("port") in ("open", "closed", "other") else "unknown", "address": d["address"] if isinstance(d.get("address"), bool) else None,
                "cert": int(d.get("cert") or 0), "uk": int(d.get("uk") or 0)}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def checks(st, now=None):
    """[(id, state, what it means)]: good, bad, wait (on its way) or unknown"""
    now, want = now or time.time(), on()
    if not st or now - st["at"] > OLD:
        why = "The job on the server that checks this hasn't reported " + ("lately." if st else "yet.")
        return [(k, "unknown", why) for k in ("port", "address", "cert", "uk")]
    days = int((st["cert"] - now) // 86400)
    port = {"open": ("good", "Open, and it leads to Tellynest.") if want else ("wait", "Still open. It closes within about 5 minutes, and visitors are already refused."),
            "closed": ("wait", "Closed. It opens within about 5 minutes.") if want else ("good", "Closed."),
            "other": ("bad", "Something else in your home is using it."), "unknown": ("bad", "The router didn't answer. It may have automatic port opening (UPnP) switched off.")}[st["port"]]
    return [("port", *port),
            ("address", *{True: ("good", "Points to your home."), False: ("bad", "It may not point to your home. The server tries again every 5 minutes."), None: ("unknown", "Not checked yet.")}[st["address"]]),
            ("cert", *(("unknown", "Not checked yet.") if not st["cert"] else ("bad", "Run out. Browsers will warn people.") if days < 0 else ("bad", f"Runs out in {days} day{'' if days == 1 else 's'} and hasn't renewed itself.") if days < 14 else
                       ("good", f"Good for {days} more days. It renews itself."))),
            ("uk", *(("unknown", "There's no list of UK addresses.") if not st["uk"] else ("bad", "The list of UK addresses is over 3 months old.") if now - st["uk"] > 93 * 86400 else
                     ("good", "Visitors from other countries are turned away.")))]


FOUR_K = 30                     # Mbit/s to allow for a 4K original: most need 15 to 25, a few up to 45


def overview(url):
    """Everything on the page"""
    v, enc, conv = settings.get("anywhere"), settings.get("encode"), settings.get("convert")
    st = status()
    found = checks(st)
    states = [s for _, s, _ in found]
    state = "none" if not url else "off" if not v["on"] else "bad" if "bad" in states else "wait" if "wait" in states else "unknown" if "unknown" in states else "good"
    with db.conn() as c:
        people = [{"username": r["username"], "admin": r["role"] == "admin", "away": bool(r["away"]), "twostep": bool(r["totp"])} for r in c.execute("SELECT * FROM users WHERE parent IS NULL ORDER BY role, username")]
        names = {r["username"]: f"{r['parent']} › {r['display']}" for r in c.execute("SELECT username, parent, display FROM users WHERE parent IS NOT NULL")}
    playing = [{"user": names.get(s.user, s.user), "what": s.label, "live": s.live, "height": s.height, "copy": s.mode == "copy"} for s in list(media.sessions.values()) if s.outside]
    now = time.time()
    with _lock:
        recent = [{"user": names.get(x["user"], x["user"]), "ip": x["ip"], "at": int(x["at"]), "home": home_address(x["ip"])} for x in sorted(_seen.values(), key=lambda x: -x["at"]) if now - x["at"] < RECENT]
        last = max((x["at"] for x in _seen.values() if not home_address(x["ip"])), default=None)
        fails = list(_fails)
    # what one person needs at each size, with room for busy scenes
    needs = [] if conv["quality"] else [[2160, FOUR_K]]
    needs += [[int(k), round(kbps * media.RATES[enc["rate"]] * 1.25 / 1000, 1)] for k, (_, kbps) in media.QUALITY.items()]
    return v | {"url": url, "state": state, "checks": [{"id": i, "state": s, "text": t} for i, s, t in found], "checked": st and st["at"], "height": min(enc["away"], conv["quality"] or 2160),
                "away": enc["away"], "needs": needs, "people": people, "playing": playing, "recent": recent, "last": last and int(last), "fails": fails}
