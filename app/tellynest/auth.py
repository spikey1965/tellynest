"""Accounts: PBKDF2 hashes, server-side sessions, lock-out after repeated failures (same approach as Tunerkit).
There is no web set-up page, so nobody on the network can claim the first account. Create it from the server:
  echo -n 'password' | python3 -m tellynest.auth NAME admin"""
import base64
import hashlib
import hmac
import json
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
RESET_MINUTES = 30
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

# ---- age ratings: UK ones, with American and TV ones counted as the nearest UK one (R and TV-MA as 18, to be safe) ----
AGES = {0: "U", 8: "PG", 12: "12", 15: "15", 18: "18"}
CERTS = {"U": 0, "UC": 0, "G": 0, "TV-Y": 0, "TV-G": 0, "PG": 8, "TV-PG": 8, "TV-Y7": 8, "TV-Y7-FV": 8,
         "12": 12, "12A": 12, "PG-13": 12, "TV-14": 12, "15": 15, "MA15+": 15, "M": 15}
NO_RATING = {"", "NR", "NOT RATED", "UNRATED", "TBC", "E", "EXEMPT"}
PROFILES = 6                     # besides the account's own
PIN_FAILS, PIN_LOCK = 5, 300


def cert_age(cert):
    """The age a rating is for, or None when there's no rating. Anything not known is counted as 18."""
    c = (cert or "").strip().upper()
    return None if c in NO_RATING else CERTS.get(c, 18)


def age_ok(cert, maxage, unrated):
    if maxage is None:
        return True
    a = cert_age(cert)
    return bool(unrated) if a is None else a <= maxage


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
        a = settings.get("audio", c)
        c.execute("""INSERT INTO users(username, salt, hash, iterations, role, created, audio, subs, sublang) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(username) DO UPDATE SET
                     salt=excluded.salt, hash=excluded.hash, iterations=excluded.iterations, role=excluded.role""",
                  (username, salt, h, n, role, int(time.time()), a["lang"], a["subs"], a["sublang"]))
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


class NotAway(ValueError):
    """The right password, for an account that may only be used at home"""


class NeedCode(ValueError):
    """The password was right, and this account also asks for a code when signing in from away"""


def _totp(secret, step):
    """The 6-digit code an authenticator app shows (RFC 6238: SHA-1, 30 seconds)"""
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    d = hmac.new(key, step.to_bytes(8, "big"), hashlib.sha1).digest()
    o = d[-1] & 15
    return f"{(int.from_bytes(d[o:o + 4], 'big') & 0x7fffffff) % 1000000:06d}"


def _code_step(secret, code, after=0, now=None):
    """The time step the code belongs to, allowing for a clock 30 seconds out either way, or None. A code already used doesn't work again."""
    code = re.sub(r"\s", "", code or "")
    step = int((now or time.time()) // 30)
    for s in (step, step - 1, step + 1):
        if s > after and hmac.compare_digest(_totp(secret, s), code):
            return s
    return None


def _backup_hash(code):
    return hashlib.sha256(re.sub(r"[^a-z0-9]", "", code.lower()).encode()).hexdigest()


def twostep_start():
    """A new secret for the person to put in their authenticator app. Nothing is saved until a code from it is checked."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def twostep_on(username, secret, code):
    if not re.fullmatch(r"[A-Z2-7]{32}", secret or ""):
        raise ValueError("Start again: that setup key isn't right.")
    step = _code_step(secret, code)
    if step is None:
        raise ValueError("That code didn't match. Check the phone's clock and try the newest code.")
    codes = ["-".join(secrets.token_hex(3)[i:i + 3] for i in (0, 3)) for _ in range(8)]
    with db.conn() as c:
        c.execute("UPDATE users SET totp=?, totp_codes=?, totp_step=? WHERE username=? AND parent IS NULL", (secret, json.dumps([_backup_hash(x) for x in codes]), step, username))
    return codes


def twostep_off(username):
    with db.conn() as c:
        c.execute("UPDATE users SET totp='', totp_codes='[]', totp_step=0 WHERE username=?", (username,))


def twostep_state(username):
    with db.conn() as c:
        r = c.execute("SELECT totp, totp_codes FROM users WHERE username=?", (username,)).fetchone()
    return {"on": bool(r and r["totp"]), "codes_left": len(json.loads(r["totp_codes"] or "[]")) if r and r["totp"] else 0}


def _second_step(u, code):
    """True if the code from the app, or one of the backup codes, is right. Each works once."""
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        r = c.execute("SELECT totp, totp_codes, totp_step FROM users WHERE username=?", (u,)).fetchone()
        step = _code_step(r["totp"], code, r["totp_step"])
        if step is not None:
            c.execute("UPDATE users SET totp_step=? WHERE username=?", (step, u))
            return True
        left, h = json.loads(r["totp_codes"] or "[]"), _backup_hash(code or "")
        if code and h in left:
            left.remove(h)
            c.execute("UPDATE users SET totp_codes=? WHERE username=?", (json.dumps(left), u))
            return True
    return False


def _who(typed):
    """The username someone means: the username itself, or the email address of one account. An address two accounts share can't say which."""
    typed = (typed or "").strip()
    if "@" in typed:
        with db.conn() as c:
            known = c.execute("SELECT 1 FROM users WHERE username=?", (typed,)).fetchone()
        l = [] if known else by_email(typed)
        if len(l) == 1:
            return l[0]
    return typed


def verify(username, password, ip, outside=False, code=None, twostep=False):
    """The account's real name, or ValueError with the reason. Wrong tries count towards the lock-out.
    From outside they also count against the name, for someone who keeps changing address. Signing in at home isn't affected by that."""
    username = _who(username)               # before counting, so the name and the address share the same tries
    limits = [(ip, MAX_FAILS, LOCK_SECONDS)] + ([("name:" + username.lower(), NAME_FAILS, NAME_LOCK)] if outside else [])
    _count_try(int(time.time()), limits)
    with db.conn() as c:
        u = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    # hash even for unknown names, so timing doesn't reveal which accounts exist
    h = _hash(password, u["salt"] if u else "00" * 16, u["iterations"] if u else ITERATIONS)
    if u is None or u["parent"] or not hmac.compare_digest(u["hash"], h):
        raise ValueError("Wrong username or password.")
    if twostep and outside and u["totp"]:           # the wrong tries aren't cleared until the code is right too, so codes can't be guessed
        if not code:
            raise NeedCode("Enter the 6-digit code from your authenticator app.")
        if not _second_step(u["username"], code):
            raise ValueError("That code didn't work. Use the newest one, or one of your backup codes.")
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
        c.execute("INSERT INTO sessions(token, username, expires, created, device, seen, home) VALUES(?,?,?,?,?,?,?)",
                  (_key(token), username, now + SESSION_DAYS * 86400, now, device, now, username))
    return token


def login(username, password, ip, device="", outside=False, code=None):
    name = verify(username, password, ip, outside, code, twostep=True)
    if outside:
        with db.conn() as c:
            if not c.execute("SELECT away FROM users WHERE username=?", (name,)).fetchone()["away"]:
                raise NotAway("This account only works at home.")
    return new_session(name, device)


def _public(r):
    admin = r["role"] == "admin"            # an admin can open everything
    return {"username": r["username"], "role": r["role"], "streams": r["streams"], "languages": {k: r[k] for k in ("audio", "subs", "sublang")}, "live": admin or bool(r["live"]),
            "record": admin or bool(r["live"] and r["record"]),
            "ask": "yes" if admin else r["asking"], "ask_most": 0 if admin else r["ask_most"],                      # 0.76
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
        return [_public(r) | {"created": r["created"], "twostep": bool(r["totp"]), "email": r["email"], "profiles": [p["display"] for p in c.execute("SELECT display FROM users WHERE parent=? ORDER BY display", (r["username"],))]}
                for r in c.execute("SELECT * FROM users WHERE parent IS NULL ORDER BY role, username")]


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
        if not c.execute("UPDATE users SET role=?, libs=?, live=?, streams=?, record=? WHERE username=? AND parent IS NULL", (role, libs, int(live), streams, int(record), username)).rowcount:
            raise ValueError("That account no longer exists.")
        if role != "admin" and not (live and record):
            _drop_bookings(c, username)


def _drop_bookings(c, username):
    """Someone who can't record any more shouldn't keep using the IPTV streams."""
    c.execute("DELETE FROM rec_rules WHERE username=?", (username,))
    from . import recorder
    recorder.drop(c, username)


def set_password(username, password, keep=None):
    """A new password signs the account out everywhere, except the session doing the changing."""
    salt, h, n = new_hash(password)
    _drop_pairs(username)
    with db.conn() as c:
        if not c.execute("UPDATE users SET salt=?, hash=?, iterations=? WHERE username=? AND parent IS NULL", (salt, h, n, username)).rowcount:
            raise ValueError("That account no longer exists.")
        c.execute("DELETE FROM sessions WHERE (username=? COLLATE NOCASE OR home=? COLLATE NOCASE) AND token<>?", (username, username, _key(keep)))
        c.execute("DELETE FROM resets WHERE username=?", (username,))


def _not_their_email(c, name, own=""):
    """A username can't be someone else's email address: they sign in with that"""
    if "@" in name and c.execute("SELECT 1 FROM users WHERE email=? COLLATE NOCASE AND parent IS NULL AND username<>?", (name, own)).fetchone():
        raise ValueError("That username is taken. Pick another one.")


def rename(username, new):
    """0.76: another username. Everything of the account's and its profiles' goes with it, in one step, and nobody is signed out."""
    new = (new or "").strip()
    check_name(new)
    _drop_pairs(username)
    try:
        with db.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            r = c.execute("SELECT username FROM users WHERE username=? AND parent IS NULL", (username,)).fetchone()
            if not r:
                raise ValueError("That account no longer exists.")
            old, low = r["username"], r["username"].lower()
            if c.execute("SELECT 1 FROM users WHERE username=? AND username<>? COLLATE NOCASE", (new, old)).fetchone():
                raise ValueError("That username is taken. Pick another one.")
            _not_their_email(c, new, old)
            mine = lambda n: n.lower() == low or n.lower().startswith(low + "~")          # the account, or one of its profiles
            moved = lambda n: new + n[len(old):] if isinstance(n, str) and mine(n) else n
            if any(mine(x["username"]) for x in c.execute("SELECT username FROM recordings WHERE status='recording'")):
                raise ValueError("Something is recording for this account. Try again when it's finished.")
            c.create_function("moved", 1, moved)
            for t in [x["name"] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]:
                for col in [x["name"] for x in c.execute(f"PRAGMA table_info({t})").fetchall()]:
                    if col == "username" or (t, col) in (("users", "parent"), ("sessions", "home"), ("petitions", "home"), ("reports", "who"), ("subjobs", "who")):
                        c.execute(f"UPDATE {t} SET {col}=moved({col}) WHERE {col} IS NOT moved({col}) COLLATE BINARY")          # BINARY: bob to Bob is a change too
            for t, col in (("recordings", "kept_by"), ("nights", "people")):               # lists of names
                for x in c.execute(f"SELECT rowid AS i, {col} AS l FROM {t} WHERE {col}<>'[]'").fetchall():
                    l = json.loads(x["l"])
                    if [moved(n) for n in l] != l:
                        c.execute(f"UPDATE {t} SET {col}=? WHERE rowid=?", (json.dumps([moved(n) for n in l]), x["i"]))
    except sqlite3.IntegrityError:          # rolled back
        raise ValueError("That username can't be used. Pick another one.") from None
    return old, new


OWN_TABLES = ("sessions", "progress", "live_fav", "live_seen", "watchlist", "cont_off", "requests", "menus", "own_reviews", "lists", "wants", "notices", "reports", "screen_time", "nights", "night_votes", "packed", "petitions", "resets", "sport_booked", "users")      # recordings stay, for the admins


def delete(username):
    _drop_pairs(username)
    with db.conn() as c:
        if c.execute("SELECT 1 FROM users WHERE username=? AND parent IS NOT NULL", (username,)).fetchone():
            raise ValueError("That's a profile. Remove it from its account's Profiles.")
        _keep_an_admin(c, username)
        _drop_bookings(c, username)
        from . import recorder
        recorder.drop(c, username, True)            # shared recordings go on for the others
        names = [username] + [r["username"] for r in c.execute("SELECT username FROM users WHERE parent=?", (username,))]       # its profiles go too
        c.execute("DELETE FROM sessions WHERE home=? COLLATE NOCASE", (username,))
        for name in names:
            for t in OWN_TABLES:
                c.execute(f"DELETE FROM {t} WHERE username=? COLLATE NOCASE", (name,))


# ---- 0.76: a forgotten username or password, by email ----
def email(username):
    with db.conn() as c:
        r = c.execute("SELECT email FROM users WHERE username=? AND parent IS NULL", (username,)).fetchone()
    return r["email"] if r else ""


def set_email(username, address):
    """Links sent to the old address stop working"""
    with db.conn() as c:
        if not c.execute("UPDATE users SET email=? WHERE username=? AND parent IS NULL", (address, username)).rowcount:
            raise ValueError("That account no longer exists.")
        c.execute("DELETE FROM resets WHERE username=?", (username,))


def by_email(address):
    """The accounts with this address: a family can share one"""
    if not address:
        return []
    with db.conn() as c:
        return [r["username"] for r in c.execute("SELECT username FROM users WHERE email=? COLLATE NOCASE AND parent IS NULL ORDER BY username", (address,))]


def new_reset(username):
    token, now = secrets.token_urlsafe(32), int(time.time())
    with db.conn() as c:
        c.execute("DELETE FROM resets WHERE expires<?", (now,))
        c.execute("INSERT INTO resets VALUES(?,?,?)", (_invite_hash(token), username, now + RESET_MINUTES * 60))          # only a hash is kept
    return token


def find_reset(token, c=None):
    if c is None:
        with db.conn() as c:
            return find_reset(token, c)
    r = c.execute("SELECT u.username FROM resets r JOIN users u ON u.username=r.username WHERE r.hash=? AND r.expires>? AND u.parent IS NULL", (_invite_hash(token), int(time.time()))).fetchone()
    if not r:
        raise ValueError("This link has expired or has already been used. Ask for a new one from the sign-in page.")
    return r["username"]


def use_reset(token, password, ip=""):
    """The new password, and the link is used up in the same step. It doesn't sign anyone in: two-step sign-in and "only at home" still count."""
    name = find_reset(token)
    salt, h, n = new_hash(password)
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        name = find_reset(token, c)
        c.execute("UPDATE users SET salt=?, hash=?, iterations=? WHERE username=?", (salt, h, n, name))
        c.execute("DELETE FROM resets WHERE username=?", (name,))
        c.execute("DELETE FROM sessions WHERE username=? COLLATE NOCASE OR home=? COLLATE NOCASE", (name, name))
        c.executemany("DELETE FROM login_fail WHERE ip=?", [(ip,), ("name:" + name.lower(),)])          # the wrong tries that led here
    _drop_pairs(name)
    return name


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
            _not_their_email(c, username)
            a = settings.get("audio", c)            # new people start with the languages chosen in Settings, and follow the Plex user they were invited as
            c.execute("INSERT INTO users(username, salt, hash, iterations, role, created, libs, live, streams, record, audio, subs, sublang, plex) VALUES(?,?,?,?,'viewer',?,?,?,?,?,?,?,?,?)",
                      (username, salt, h, n, int(time.time()), r["libs"], r["live"], r["streams"], r["record"], a["lang"], a["subs"], a["sublang"], r["plex"]))
    except sqlite3.IntegrityError:          # rolled back, so the invite is still good
        raise ValueError("That username is taken. Pick another one.")
    return new_session(username, device)


def _key(token):
    """How a session is stored: only a hash, so a copy of the database doesn't let anyone in."""
    token = token or ""
    if not token or ":" in token:                   # a copied hash is not a key
        return ""
    return ("tv:" if token.startswith("tv_") else "s:") + hashlib.sha256(token.encode()).hexdigest()


def account(username):
    """What an account or profile may do, for the jobs that run without anyone signed in. None when it's gone."""
    with db.conn() as c:
        r = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        p = c.execute("SELECT * FROM users WHERE username=?", (r["parent"],)).fetchone() if r and r["parent"] else None
    if not r or r["parent"] and not p:
        return None
    return _public(p) | {"username": r["username"], "role": "viewer", "live": _public(p)["live"] and bool(r["live"]), "record": False} if p else _public(r)


def session_user(token, agent="", outside=False):
    if not token:
        return None
    now, key = int(time.time()), _key(token)
    with db.conn() as c:
        r = c.execute("""SELECT u.*, s.expires, s.name, s.seen, s.device, s.outside FROM sessions s JOIN users u ON u.username=s.username
                         WHERE s.token=? AND s.expires>?""", (key, now)).fetchone()
        if r and r["name"] and r["expires"] < now + (TV_DAYS - 1) * 86400:
            c.execute("UPDATE sessions SET expires=? WHERE token=?", (now + TV_DAYS * 86400, key))
        if not r:
            return None
        if r["seen"] < now - 600 or bool(r["outside"]) != bool(outside):
            c.execute("UPDATE sessions SET seen=?, outside=?, device=? WHERE token=?", (now, int(bool(outside)), r["device"] or ("" if r["name"] or not agent else device(agent)), key))
        on = settings.libs_on(c)
        p = c.execute("SELECT * FROM users WHERE username=?", (r["parent"],)).fetchone() if r["parent"] else None
        if r["parent"] and not p:
            return None
    if p:                           # a profile: its account's libraries and screens, never admin, never recording, Live TV only if allowed
        base = _public(p)
        who = base | {"username": r["username"], "role": "viewer", "languages": {k: r[k] for k in ("audio", "subs", "sublang")},
                      "live": base["live"] and bool(r["live"]), "record": False, "ask": "no" if base["ask"] == "no" else "ask", "maxage": r["maxage"], "unrated": bool(r["unrated"]),
                      "home": p["username"], "profile": r["display"]}
    else:
        who = _public(r) | {"maxage": None, "unrated": True, "home": r["username"], "profile": r["username"]}
    who["tv"], who["away"] = r["name"], bool((p or r)["away"])
    who["libs"] = [x for x in who["libs"] if x in on]           # a library that's switched off is hidden from everyone
    return who


def _called(r):
    return r["label"] or r["name"] or r["device"] or "A browser"


def device_rename(rid, label):
    """The owner's own name for a device. Empty goes back to the usual one"""
    label = re.sub(r"[\x00-\x1f\x7f]", "", label or "").strip()
    if len(label) > 40:
        raise ValueError("Keep the name to 40 characters.")
    with db.conn() as c:
        if not c.execute("UPDATE sessions SET label=? WHERE rowid=?", (label, rid)).rowcount:
            raise ValueError("That device has been signed out.")


def device_watched(token, what):
    with db.conn() as c:
        c.execute("UPDATE sessions SET watched=?, watched_at=? WHERE token=?", (what[:200], int(time.time()), _key(token)))


def devices(token):
    """Everything that's signed in, for the admin"""
    me = _key(token)
    with db.conn() as c:
        rows = c.execute("""SELECT s.rowid, s.*, CASE WHEN u.parent IS NULL THEN s.username ELSE u.parent || ' › ' || u.display END who
                            FROM sessions s LEFT JOIN users u ON u.username=s.username WHERE s.expires>?""", (int(time.time()),)).fetchall()
    out = [{"id": r["rowid"], "user": r["username"], "who": r["who"] or r["username"], "name": _called(r), "own": r["label"], "kind": r["name"] or r["device"] or "A browser", "tv": bool(r["name"]), "this": r["token"] == me,
            "mark": r["token"].partition(":")[2][:16], "outside": bool(r["outside"]), "watched": r["watched"], "watched_at": r["watched_at"], "created": r["created"],
            "used": max(r["seen"], r["expires"] - TV_DAYS * 86400 if r["name"] else r["expires"] - SESSION_DAYS * 86400)} for r in rows]
    return sorted(out, key=lambda d: (d["user"].lower(), -d["used"]))


def device_label(token):
    """What this phone, browser or TV is called, as the devices list shows it"""
    with db.conn() as c:
        r = c.execute("SELECT label, name, device FROM sessions WHERE token=?", (_key(token),)).fetchone()
    return _called(r) if r else "A browser"


def own_devices(home, token):
    """Everything signed in to this account, on any of its profiles"""
    me = _key(token)
    with db.conn() as c:
        rows = c.execute("""SELECT s.rowid, s.*, COALESCE(NULLIF(u.display, ''), u.username) who FROM sessions s LEFT JOIN users u ON u.username=s.username
                            WHERE s.expires>? AND (s.home=? COLLATE NOCASE OR s.home='' AND s.username=? COLLATE NOCASE)""", (int(time.time()), home, home)).fetchall()
    out = [{"id": r["rowid"], "name": _called(r), "tv": bool(r["name"]), "this": r["token"] == me, "profile": r["who"],
            "used": max(r["seen"], r["expires"] - TV_DAYS * 86400 if r["name"] else r["expires"] - SESSION_DAYS * 86400)} for r in rows]
    return sorted(out, key=lambda d: (not d["this"], -d["used"]))


def own_device_remove(home, rid, token):
    with db.conn() as c:
        if not c.execute("""DELETE FROM sessions WHERE rowid=? AND token<>? AND (home=? COLLATE NOCASE OR home='' AND username=? COLLATE NOCASE)""", (rid, _key(token), home, home)).rowcount:
            raise ValueError("That device has already been signed out.")


def device_remove(rid, token):
    with db.conn() as c:
        if not c.execute("DELETE FROM sessions WHERE rowid=? AND token<>?", (rid, _key(token))).rowcount:
            raise ValueError("That device has already been signed out.")


def logout(token):
    with db.conn() as c:
        c.execute("DELETE FROM sessions WHERE token=?", (_key(token),))


# ---- profiles: more than one person on one account, each with their own history, and an age limit for children ----
def _pin(pin):
    if not re.fullmatch(r"\d{4}", pin or ""):
        raise ValueError("A PIN is 4 numbers.")
    salt = secrets.token_hex(16)
    return f"{salt}${_hash(pin, salt, 100_000)}"


def _check_age(maxage):
    if maxage is not None and maxage not in AGES:
        raise ValueError("Pick an age limit from the list.")


def _display(name):
    name = " ".join("".join(x if x.isprintable() else " " for x in name or "").split())[:24]
    if not name:
        raise ValueError("Give the profile a name.")
    return name


def profiles(home):
    """The account itself first, then its profiles"""
    with db.conn() as c:
        rows = c.execute("SELECT * FROM users WHERE username=? OR parent=? ORDER BY parent IS NOT NULL, display COLLATE NOCASE", (home, home)).fetchall()
    return [{"name": r["username"], "display": r["display"] or r["username"], "main": not r["parent"], "pin": bool(r["pin"]),
             "maxage": r["maxage"], "unrated": bool(r["unrated"]), "live": bool(r["live"]), "picture": picture_mark(r["picture"]), "plex": r["plex"],
             "screen": {"weekday": r["st_weekday"], "weekend": r["st_weekend"], "bed_from": r["bed_from"], "bed_to": r["bed_to"]}} for r in rows]


def add_profile(home, display, maxage, unrated, live, pin=""):
    display, _ = _display(display), _check_age(maxage)
    base = re.sub(r"[^a-z0-9]+", "", display.lower())[:20] or "profile"
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        h = c.execute("SELECT * FROM users WHERE username=? AND parent IS NULL", (home,)).fetchone()
        if not h:
            raise ValueError("That account no longer exists.")
        if c.execute("SELECT count(*) FROM users WHERE parent=?", (home,)).fetchone()[0] >= PROFILES:
            raise ValueError(f"An account can have {PROFILES} profiles besides its own.")
        if c.execute("SELECT 1 FROM users WHERE parent=? AND display=? COLLATE NOCASE", (home, display)).fetchone() or display.lower() == home.lower():
            raise ValueError("There's already a profile with that name.")
        name, n = f"{home}~{base}", 2
        while c.execute("SELECT 1 FROM users WHERE username=?", (name,)).fetchone():
            name, n = f"{home}~{base}{n}", n + 1
        salt = secrets.token_hex(16)                # no password: it's never used to sign in
        c.execute("""INSERT INTO users(username, salt, hash, iterations, role, created, libs, live, streams, record, audio, subs, sublang, parent, display, maxage, unrated, pin)
                     VALUES(?,?,?,?, 'viewer', ?, '', ?, 1, 0, ?, ?, ?, ?, ?, ?, ?, ?)""",
                  (name, salt, secrets.token_hex(32), ITERATIONS, int(time.time()), int(live), h["audio"], h["subs"], h["sublang"], home, display, maxage, int(unrated), _pin(pin) if pin else ""))
    return name


def _mine(c, home, name):
    r = c.execute("SELECT * FROM users WHERE username=? AND (username=? OR parent=?)", (name, home, home)).fetchone()
    if not r:
        raise ValueError("That profile no longer exists.")
    return r


def change_profile(home, name, display=None, maxage=None, unrated=None, live=None, pin=None, nolimit=False):
    """pin: None leaves it, "" takes it off, 4 numbers set it. The account's own profile only takes a PIN."""
    with db.conn() as c:
        r = _mine(c, home, name)
        if pin == "" and not r["parent"] and c.execute("""SELECT 1 FROM users WHERE parent=? AND (st_weekday IS NOT NULL OR st_weekend IS NOT NULL OR bed_from<>'')""",
                                                       (name,)).fetchone():
            raise ValueError("A profile in this account has screen time set, so this PIN has to stay. Take the screen time off first.")
        if pin is not None:
            c.execute("UPDATE users SET pin=? WHERE username=?", (_pin(pin) if pin else "", name))
        if not r["parent"]:
            return
        if display is not None:
            display = _display(display)
            if c.execute("SELECT 1 FROM users WHERE parent=? AND display=? COLLATE NOCASE AND username<>?", (home, display, name)).fetchone():
                raise ValueError("There's already a profile with that name.")
            c.execute("UPDATE users SET display=? WHERE username=?", (display, name))
        if maxage is not None or nolimit:
            _check_age(maxage)
            c.execute("UPDATE users SET maxage=? WHERE username=?", (None if nolimit else maxage, name))
        if unrated is not None:
            c.execute("UPDATE users SET unrated=? WHERE username=?", (int(unrated), name))
        if live is not None:
            c.execute("UPDATE users SET live=? WHERE username=?", (int(live), name))


def remove_profile(home, name):
    with db.conn() as c:
        if not _mine(c, home, name)["parent"]:
            raise ValueError("The account's own profile can't be removed.")
        for t in OWN_TABLES:            # devices on it are signed out: they don't move to the grown-up profile
            c.execute(f"DELETE FROM {t} WHERE username=? COLLATE NOCASE", (name,))
    _drop_pairs(name)


def home_pin_ok(home, pin):
    """0.52: the account's own PIN, for "+30 minutes" on a child's screen. Wrong PINs lock, the same lock as switching profiles."""
    with db.conn() as c:
        r = c.execute("SELECT pin FROM users WHERE username=? AND parent IS NULL", (home,)).fetchone()
    if not r or not r["pin"]:
        raise ValueError("The account has no PIN, so a grown-up needs to add time from their own profile.")
    _count_try(int(time.time()), [("pin:" + home.lower(), PIN_FAILS, PIN_LOCK)])
    salt, _, h = r["pin"].partition("$")
    if not hmac.compare_digest(_hash(pin or "", salt, 100_000), h):
        raise ValueError("That PIN isn't right.")
    with db.conn() as c:
        c.execute("DELETE FROM login_fail WHERE ip=?", ("pin:" + home.lower(),))


def switch(token, name, pin, ip):
    """Move this device to another profile of the same account. A profile with a PIN needs it, and wrong PINs lock for a while."""
    key = _key(token)
    with db.conn() as c:
        s = c.execute("SELECT username, home FROM sessions WHERE token=?", (key,)).fetchone()
        if not s:
            raise ValueError("Please sign in.")
        home = s["home"] or s["username"]
        r = _mine(c, home, name)
    if r["pin"] and r["username"] != s["username"]:
        limits = [("pin:" + home.lower(), PIN_FAILS, PIN_LOCK)]
        _count_try(int(time.time()), limits)
        salt, _, h = r["pin"].partition("$")
        if not hmac.compare_digest(_hash(pin or "", salt, 100_000), h):
            raise ValueError("That PIN isn't right.")
        with db.conn() as c:
            c.execute("DELETE FROM login_fail WHERE ip=?", ("pin:" + home.lower(),))
    with db.conn() as c:
        c.execute("UPDATE sessions SET username=?, home=? WHERE token=?", (r["username"], home, key))
    return r["display"] or r["username"]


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
            u = c.execute("SELECT parent FROM users WHERE username=?", (p["user"],)).fetchone()
            c.execute("INSERT INTO sessions(token, username, expires, name, created, home) VALUES(?,?,?,?,?,?)",
                      (_key(token), p["user"], now + TV_DAYS * 86400, p["name"], now, (u and u["parent"]) or p["user"]))
    return token, p["user"]


def tvs(username):
    with db.conn() as c:
        return [{"id": r["rowid"], "name": _called(r), "created": r["created"], "used": r["expires"] - TV_DAYS * 86400} for r in c.execute(
            "SELECT rowid, * FROM sessions WHERE username=? COLLATE NOCASE AND name<>'' AND expires>? ORDER BY created DESC", (username, int(time.time())))]


def tv_remove(username, rid):
    with db.conn() as c:
        if not c.execute("DELETE FROM sessions WHERE rowid=? AND name<>'' AND username=? COLLATE NOCASE", (rid, username)).rowcount:
            raise ValueError("That TV has already been removed.")


if __name__ == "__main__":
    db.init()
    set_user(sys.argv[1], sys.stdin.read().strip(), sys.argv[2] if len(sys.argv) > 2 else "viewer")
    print("saved", sys.argv[1])
