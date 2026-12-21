"""Accounts: PBKDF2 hashes, server-side sessions, lock-out after repeated failures (same approach as Tunerkit).
There is no web set-up page, so nobody on the network can claim the first account. Create it from the server:
  echo -n 'password' | python3 -m tellynest.auth NAME admin"""
import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import sys
import threading
import time

from . import db, settings

ITERATIONS = 310_000
SESSION_DAYS = 30
MAX_FAILS = 5
LOCK_SECONDS = 300
NAME_FAILS, NAME_LOCK = 20, 900
COOKIE = "mbp_session"
INVITE_DAYS = 7
TV_DAYS = 180                   # counted from the last day it was used
PAIR_SECONDS = 600
LETTERS = "BCDFGHJKLMNPQRSTVWXZ"  # no vowels or look-alikes: easy to read off a TV, and no words
# code used in films: its name, then the other ways it's written
LANGS = {"eng": ("English", "en"), "ara": ("Arabic", "ar"), "ben": ("Bengali", "bn"), "chi": ("Chinese", "zh", "zho"), "cze": ("Czech", "cs", "ces"), "dan": ("Danish", "da"),
         "dut": ("Dutch", "nl", "nld"), "fin": ("Finnish", "fi"), "fre": ("French", "fr", "fra"), "ger": ("German", "de", "deu"), "gre": ("Greek", "el", "ell"),
         "heb": ("Hebrew", "he", "iw"), "hin": ("Hindi", "hi"), "hun": ("Hungarian", "hu"), "gle": ("Irish", "ga"), "ita": ("Italian", "it"), "jpn": ("Japanese", "ja"),
         "kor": ("Korean", "ko"), "nor": ("Norwegian", "no", "nb", "nob", "nno"), "pol": ("Polish", "pl"), "por": ("Portuguese", "pt", "pob"), "pan": ("Punjabi", "pa"),
         "rum": ("Romanian", "ro", "ron"), "rus": ("Russian", "ru"), "spa": ("Spanish", "es"), "swe": ("Swedish", "sv"), "tur": ("Turkish", "tr"), "ukr": ("Ukrainian", "uk"),
         "urd": ("Urdu", "ur"), "wel": ("Welsh", "cy", "cym")}
LIBS = tuple(settings.LIBS)          # the one list, kept in settings
NAME_RE = re.compile(r"^[A-Za-z0-9._@-]{3,40}$")


def _hash(password, salt, iterations):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), iterations).hex()


def new_hash(password):
    if len(password) < 10:
        raise ValueError("Use a password of 10 or more characters.")
    salt = secrets.token_hex(16)
    return salt, _hash(password, salt, ITERATIONS), ITERATIONS


def check_name(username):
    if not NAME_RE.fullmatch(username):
        raise ValueError("Usernames are 3 to 40 letters, numbers, dots, dashes, @ or _ (no spaces).")


def check_access(libs, streams):
    if any(x not in LIBS for x in libs):
        raise ValueError("That library doesn't exist.")
    if not 1 <= streams <= 6:
        raise ValueError("Pick 1 to 6 screens.")
    return ",".join(x for x in LIBS if x in libs)


def set_user(username, password, role="viewer"):
    """From the command line: create an account, or give an existing one a new password and role."""
    check_name(username)
    if role not in ("admin", "viewer"):
        raise ValueError("Role is admin or viewer.")
    salt, h, n = new_hash(password)
    with db.conn() as c:
        c.execute("""INSERT INTO users(username, salt, hash, iterations, role, created) VALUES(?,?,?,?,?,?) ON CONFLICT(username) DO UPDATE SET
                     salt=excluded.salt, hash=excluded.hash, iterations=excluded.iterations, role=excluded.role""",
                  (username, salt, h, n, role, int(time.time())))
        c.execute("DELETE FROM sessions WHERE username=? COLLATE NOCASE", (username,))


def _count_try(now, limits):
    """Count this try before looking at the password, so many at the same moment can't get past the limit."""
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        for key, most, seconds in limits:
            f = c.execute("SELECT count, until FROM login_fail WHERE ip=?", (key,)).fetchone()
            if f and f["until"] > now:
                raise ValueError(f"Too many wrong tries. Wait {f['until'] - now} seconds.")
        for key, most, seconds in limits:
            c.execute("""INSERT INTO login_fail VALUES(?,1,0) ON CONFLICT(ip) DO UPDATE SET
                         count=CASE WHEN until>0 THEN 1 ELSE count+1 END, until=0""", (key,))
            c.execute("UPDATE login_fail SET until=? WHERE ip=? AND count>=?", (now + seconds, key, most))


def verify(username, password, ip, outside=False):
    """The account's real name, or ValueError with the reason. Wrong tries count towards the lock-out.
    From outside they also count against the name, for someone who keeps changing address. Signing in at home isn't affected by that."""
    limits = [(ip, MAX_FAILS, LOCK_SECONDS)] + ([("name:" + username.lower(), NAME_FAILS, NAME_LOCK)] if outside else [])
    _count_try(int(time.time()), limits)
    with db.conn() as c:
        u = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    # hash even for unknown names, so timing doesn't reveal which accounts exist
    h = _hash(password, u["salt"] if u else "00" * 16, u["iterations"] if u else ITERATIONS)
    if u is None or not hmac.compare_digest(u["hash"], h):
        raise ValueError("Wrong username or password.")
    with db.conn() as c:
        c.executemany("DELETE FROM login_fail WHERE ip=?", [(k,) for k, _, _ in limits])
    return u["username"]


def device(agent):
    """A name a person would know, from what the browser says about itself"""
    pick = lambda l: next((n for k, n in l if k in agent), "")
    what = pick((("Edg", "Edge"), ("OPR/", "Opera"), ("SamsungBrowser", "Samsung Internet"), ("Firefox/", "Firefox"), ("FxiOS", "Firefox"), ("CriOS", "Chrome"), ("Chrome/", "Chrome"), ("Safari/", "Safari")))
    on = pick((("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("Macintosh", "Mac"), ("CrOS", "Chromebook"), ("Linux", "Linux")))
    return f"{what or 'App'} on {on}" if on else what or "A browser"


def new_session(username, device=""):
    token, now = secrets.token_urlsafe(32), int(time.time())
    with db.conn() as c:
        c.execute("DELETE FROM sessions WHERE expires<?", (now,))
        c.execute("INSERT INTO sessions(token, username, expires, created, device, seen) VALUES(?,?,?,?,?,?)",
                  (_key(token), username, now + SESSION_DAYS * 86400, now, device, now))
    return token


def login(username, password, ip, device="", outside=False):
    return new_session(verify(username, password, ip, outside), device)


def _public(r):
    admin = r["role"] == "admin"            # an admin can open everything
    return {"username": r["username"], "role": r["role"], "streams": r["streams"], "languages": {k: r[k] for k in ("audio", "subs", "sublang")}, "live": admin or bool(r["live"]),
            "record": admin or bool(r["live"] and r["record"]),
            "libs": list(LIBS) if admin else [x for x in r["libs"].split(",") if x]}


def check_languages(audio, subs, sublang):
    if audio not in LANGS and audio != "file" or subs not in ("off", "foreign", "always") or sublang not in LANGS:
        raise ValueError("Pick the languages from the lists.")


def set_languages(username, audio, subs, sublang):
    check_languages(audio, subs, sublang)
    with db.conn() as c:
        c.execute("UPDATE users SET audio=?, subs=?, sublang=? WHERE username=?", (audio, subs, sublang, username))


def picture(username):
    with db.conn() as c:
        r = c.execute("SELECT picture FROM users WHERE username=?", (username,)).fetchone()
    return r["picture"] if r else ""


def picture_mark(data):
    """Changes with the picture, so browsers know when to fetch it again"""
    return hashlib.sha256(data.encode()).hexdigest()[:10] if data else ""


def set_picture(username, data):
    if data:
        try:
            raw = base64.b64decode(data, validate=True)
        except ValueError:
            raw = b""
        if not raw.startswith(b"\xff\xd8\xff") or len(raw) > 45_000:
            raise ValueError("That picture can't be used. Try another one.")
    with db.conn() as c:
        c.execute("UPDATE users SET picture=? WHERE username=?", (data, username))
    return picture_mark(data)


def people():
    with db.conn() as c:
        return [_public(r) | {"created": r["created"]} for r in c.execute("SELECT * FROM users ORDER BY role, username")]


def _keep_an_admin(c, username):
    if not c.execute("SELECT 1 FROM users WHERE role='admin' AND username<>? COLLATE NOCASE", (username,)).fetchone():
        raise ValueError("This is the only admin account, so it has to stay one.")


def update(username, role, libs, live, streams, record=False):
    libs = check_access(libs, streams)
    if role not in ("admin", "viewer"):
        raise ValueError("Pick admin or viewer.")
    with db.conn() as c:
        if role != "admin":
            _keep_an_admin(c, username)
        if not c.execute("UPDATE users SET role=?, libs=?, live=?, streams=?, record=? WHERE username=?", (role, libs, int(live), streams, int(record), username)).rowcount:
            raise ValueError("That account no longer exists.")
        if role != "admin" and not (live and record):
            _drop_bookings(c, username)


def _drop_bookings(c, username):
    """Someone who can't record any more shouldn't keep using the IPTV streams."""
    c.execute("DELETE FROM rec_rules WHERE username=?", (username,))
    c.execute("UPDATE recordings SET status='cancelled' WHERE status='scheduled' AND username=?", (username,))


def set_password(username, password, keep=None):
    """A new password signs the account out everywhere, except the session doing the changing."""
    salt, h, n = new_hash(password)
    _drop_pairs(username)
    with db.conn() as c:
        if not c.execute("UPDATE users SET salt=?, hash=?, iterations=? WHERE username=?", (salt, h, n, username)).rowcount:
            raise ValueError("That account no longer exists.")
        c.execute("DELETE FROM sessions WHERE username=? COLLATE NOCASE AND token<>?", (username, _key(keep)))


def delete(username):
    _drop_pairs(username)
    with db.conn() as c:
        _keep_an_admin(c, username)
        _drop_bookings(c, username)
        for t in ("sessions", "progress", "live_fav", "watchlist", "cont_off", "requests", "menus", "own_reviews", "users"):      # recordings stay, for the admins
            c.execute(f"DELETE FROM {t} WHERE username=? COLLATE NOCASE", (username,))


def _invite_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()       # a long random token: a fast hash is enough


def invite(note, libs, live, streams, record=False, plex=None):
    libs = check_access(libs, streams)
    token = secrets.token_urlsafe(24)
    with db.conn() as c:
        c.execute("INSERT INTO invites(hash, note, libs, live, streams, expires, record, plex) VALUES(?,?,?,?,?,?,?,?)",
                  (_invite_hash(token), note.strip()[:60], libs, int(live), streams, int(time.time()) + INVITE_DAYS * 86400, int(record), plex))
    return token


def invites():
    with db.conn() as c:
        c.execute("DELETE FROM invites WHERE expires<?", (int(time.time()),))
        return [{k: r[k] for k in ("id", "note", "streams", "expires")} | {"live": bool(r["live"]), "record": bool(r["live"] and r["record"]), "plex": r["plex"], "libs": [x for x in r["libs"].split(",") if x]}
                for r in c.execute("SELECT * FROM invites ORDER BY id DESC")]


def find_invite(c, token):
    r = c.execute("SELECT * FROM invites WHERE hash=? AND expires>?", (_invite_hash(token), int(time.time()))).fetchone()
    if not r:
        raise ValueError("This invite has expired or has already been used. Ask for a new one.")
    return r


def accept(token, username, password, device=""):
    """Turn an invite into an account. The invite disappears in the same step, so it works once."""
    with db.conn() as c:
        find_invite(c, token)
    check_name(username)
    salt, h, n = new_hash(password)
    try:
        with db.conn() as c:
            r = find_invite(c, token)
            if not c.execute("DELETE FROM invites WHERE id=?", (r["id"],)).rowcount:
                raise ValueError("This invite has already been used.")
            c.execute("INSERT INTO users(username, salt, hash, iterations, role, created, libs, live, streams, record) VALUES(?,?,?,?,'viewer',?,?,?,?,?)",
                      (username, salt, h, n, int(time.time()), r["libs"], r["live"], r["streams"], r["record"]))
    except sqlite3.IntegrityError:          # rolled back, so the invite is still good
        raise ValueError("That username is taken. Pick another one.")
    return new_session(username, device)


def _key(token):
    """How a session is stored: only a hash, so a copy of the database doesn't let anyone in."""
    token = token or ""
    if not token or ":" in token:                   # a copied hash is not a key
        return ""
    return ("tv:" if token.startswith("tv_") else "s:") + hashlib.sha256(token.encode()).hexdigest()


def session_user(token):
    if not token:
        return None
    now, key = int(time.time()), _key(token)
    with db.conn() as c:
        r = c.execute("""SELECT u.*, s.expires, s.name, s.seen FROM sessions s JOIN users u ON u.username=s.username
                         WHERE s.token=? AND s.expires>?""", (key, now)).fetchone()
        if r and r["name"] and r["expires"] < now + (TV_DAYS - 1) * 86400:
            c.execute("UPDATE sessions SET expires=? WHERE token=?", (now + TV_DAYS * 86400, key))
        if not r:
            return None
        if r["seen"] < now - 600:
            c.execute("UPDATE sessions SET seen=? WHERE token=?", (now, key))
        on = settings.libs_on(c)
    who = _public(r) | {"tv": r["name"]}
    who["libs"] = [x for x in who["libs"] if x in on]           # a library that's switched off is hidden from everyone
    return who


def devices(token):
    """Everything that's signed in, for the admin"""
    me = _key(token)
    with db.conn() as c:
        rows = c.execute("SELECT rowid, * FROM sessions WHERE expires>?", (int(time.time()),)).fetchall()
    out = [{"id": r["rowid"], "user": r["username"], "name": r["name"] or r["device"] or "A browser", "tv": bool(r["name"]), "this": r["token"] == me,
            "created": r["created"] or r["expires"] - SESSION_DAYS * 86400,
            "used": max(r["seen"], r["expires"] - TV_DAYS * 86400 if r["name"] else r["expires"] - SESSION_DAYS * 86400)} for r in rows]
    return sorted(out, key=lambda d: (d["user"].lower(), -d["used"]))


def device_remove(rid, token):
    with db.conn() as c:
        if not c.execute("DELETE FROM sessions WHERE rowid=? AND token<>?", (rid, _key(token))).rowcount:
            raise ValueError("That device has already been signed out.")


def logout(token):
    with db.conn() as c:
        c.execute("DELETE FROM sessions WHERE token=?", (_key(token),))


# ---- TVs: the TV shows a code, someone who is signed in approves it, and the TV collects a key of its own ----
_pairs, _guesses, _pair_lock = {}, {}, threading.Lock()     # in memory: codes only live for ten minutes


def _drop_pairs(username):
    with _pair_lock:
        for k in [k for k, p in _pairs.items() if (p["user"] or "").lower() == username.lower()]:
            del _pairs[k]


def _tidy(now):
    for d in (_pairs, _guesses):
        for k in [k for k, v in d.items() if v["until"] <= now]:
            del d[k]


def pair_start(name, ip):
    name = " ".join("".join(x if x.isprintable() else " " for x in name).split())[:40] or "Apple TV"
    secret, now = secrets.token_urlsafe(32), time.time()
    with _pair_lock:
        _tidy(now)
        mine = [k for k, p in _pairs.items() if p["ip"] == ip]
        for k in mine[:-4]:                         # a TV that keeps asking only pushes out its own old codes
            del _pairs[k]
        if len(_pairs) >= 50:
            raise ValueError("Too many devices are waiting. Try again in a few minutes.")
        code = next(c for c in iter(lambda: "".join(secrets.choice(LETTERS) for _ in range(6)), None) if c not in _pairs)
        _pairs[code] = {"secret": _invite_hash(secret), "name": name, "ip": ip, "until": now + PAIR_SECONDS, "user": None}
    return f"{code[:3]}-{code[3:]}", secret


def pair_find(code, username, approve=False):
    """The name of the TV showing this code. Wrong codes are counted, so they can't be guessed."""
    code, now, who = re.sub(r"[^A-Z]", "", code.upper()), time.time(), username.lower()
    with _pair_lock:
        _tidy(now)
        g = _guesses.get(who)
        if g and g["n"] >= 10:
            raise ValueError("Too many wrong codes. Wait ten minutes, then try again.")
        p = _pairs.get(code)
        if not p or p["user"]:
            _guesses[who] = {"n": (g["n"] if g else 0) + 1, "until": now + PAIR_SECONDS}
            raise ValueError("That code isn't right, or it has expired. Check the code on the TV.")
        if approve:
            p["user"] = username
        return p["name"]


def pair_collect(secret):
    """None while nobody has approved it yet, then the key, once."""
    h, now = _invite_hash(secret), time.time()
    with _pair_lock:
        _tidy(now)
        code = next((k for k, p in _pairs.items() if hmac.compare_digest(p["secret"], h)), None)
        if not code:
            raise ValueError("This code has expired. Ask for a new one.")
        if not _pairs[code]["user"]:
            return None
        p = _pairs.pop(code)
        token, now = "tv_" + secrets.token_urlsafe(32), int(now)
        with db.conn() as c:
            c.execute("INSERT INTO sessions(token, username, expires, name, created) VALUES(?,?,?,?,?)",
                      (_key(token), p["user"], now + TV_DAYS * 86400, p["name"], now))
    return token, p["user"]


def tvs(username):
    with db.conn() as c:
        return [{"id": r["rowid"], "name": r["name"], "created": r["created"], "used": r["expires"] - TV_DAYS * 86400} for r in c.execute(
            "SELECT rowid, * FROM sessions WHERE username=? COLLATE NOCASE AND name<>'' AND expires>? ORDER BY created DESC", (username, int(time.time())))]


def tv_remove(username, rid):
    with db.conn() as c:
        if not c.execute("DELETE FROM sessions WHERE rowid=? AND name<>'' AND username=? COLLATE NOCASE", (rid, username)).rowcount:
            raise ValueError("That TV has already been removed.")


if __name__ == "__main__":
    db.init()
    set_user(sys.argv[1], sys.stdin.read().strip(), sys.argv[2] if len(sys.argv) > 2 else "viewer")
    print("saved", sys.argv[1])
