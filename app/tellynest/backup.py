"""Backups of what can't be rebuilt: accounts, saved places, favourites, series to record and settings.
Films, descriptions and the guide come back by themselves, so a backup stays small."""
import gzip
import io
import json
import logging
import math
import os
import re
import threading
import time
import zlib

from . import auth, db, settings, mail

log = logging.getLogger(__name__)
TABLES = ("users", "progress", "live_fav", "live_seen", "watchlist", "rec_rules", "settings", "cont_off", "requests", "menus", "own_reviews", "lists", "wants", "notices", "reports", "sub_shift", "petitions", "sport_booked")
NAME = re.compile(r"(auto|manual|before-restore)-\d{8}-\d{6}(-\d)?\.json\.gz")
KEEP_OTHERS = 10                # the ones made by hand, and those made just before restoring
MAX_FILE, MAX_OPEN = 20_000_000, 200_000_000
state = {"error": None}
_lock = threading.RLock()


def folder():
    return os.path.join(db.DATA, "backups")


def path(name):
    if not NAME.fullmatch(name) or not os.path.isfile(os.path.join(folder(), name)):
        raise ValueError("That backup is no longer there.")
    return os.path.join(folder(), name)


def listing():
    try:
        names = [n for n in os.listdir(folder()) if NAME.fullmatch(n)]
    except FileNotFoundError:
        return []
    out = [{"name": n, "kind": NAME.fullmatch(n)[1], "size": s.st_size, "made": int(s.st_mtime)} for n in names for s in [os.stat(os.path.join(folder(), n))]]
    return sorted(out, key=lambda b: (b["made"], b["name"]), reverse=True)


def make(kind="manual"):
    with _lock:
        with db.conn() as c:
            c.execute("BEGIN")                  # one moment in time for every table
            tables = {t: [dict(r) for r in c.execute(f"SELECT * FROM {t}")] for t in TABLES}
            keep = settings.get("backup", c)["keep"]
        for r in tables["rec_rules"]:
            del r["id"]
        os.makedirs(folder(), mode=0o700, exist_ok=True)
        name = stem = f"{kind}-{time.strftime('%Y%m%d-%H%M%S')}"
        for n in range(1, 10):
            if not os.path.exists(os.path.join(folder(), name + ".json.gz")):
                break
            name = f"{stem}-{n}"
        name += ".json.gz"
        tmp = os.path.join(folder(), "making.tmp")
        data = gzip.compress(json.dumps({"app": "tellynest", "format": 1, "made": int(time.time()), "tables": tables}).encode())
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:       # it holds scrambled passwords, so nobody else may read it
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, os.path.join(folder(), name))
        for old in [b for b in listing() if b["kind"] == kind][keep if kind == "auto" else KEEP_OTHERS:]:
            os.unlink(os.path.join(folder(), old["name"]))
        return name


def delete(name):
    os.unlink(path(name))


def _no(_):
    raise ValueError


def read(data):
    """The tables in a backup, or a ValueError that says what's wrong. It may have come from anywhere, so nothing in it is trusted."""
    bad = ValueError("That file isn't a Tellynest backup.")
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
            raw = f.read(MAX_OPEN + 1)
        if len(raw) > MAX_OPEN:
            raise bad
        d = json.loads(raw, parse_constant=_no)
        if d["app"] != "tellynest" or not isinstance(d["tables"], dict):
            raise bad
        if d["format"] != 1:
            raise ValueError("That backup was made by a newer version. Update Tellynest first.")
    except ValueError as e:
        raise e if str(e).startswith("That backup was") else bad
    except (OSError, EOFError, zlib.error, KeyError, TypeError, RecursionError):
        raise bad
    out = {}
    with db.conn() as c:
        for t in TABLES:
            cols = {r["name"]: r for r in c.execute(f"PRAGMA table_info({t})")}
            if t not in d["tables"]:            # made before this existed: what's here now is kept
                continue
            rows = d["tables"][t]
            if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                raise bad
            out[t] = []
            for r in rows:
                r = {k: v for k, v in r.items() if k in cols and not (t == "rec_rules" and k == "id")}
                for k, v in r.items():
                    number = cols[k]["type"] in ("INTEGER", "REAL")
                    if v is None and not cols[k]["notnull"] and not cols[k]["pk"]:
                        continue
                    if isinstance(v, bool) or not isinstance(v, (int, float) if number else str) or number and (abs(v) >= 2 ** 63 or not math.isfinite(v)):
                        raise bad
                if any(x["notnull"] and x["dflt_value"] is None and k not in r for k, x in cols.items()):
                    raise bad
                out[t].append(r)
    try:
        names = {u["username"].lower() for u in out["users"] if not u.get("parent")}
        for u in out["users"]:
            if u.get("parent"):             # a profile: named after its account, which has to be in the backup too
                if u["parent"].lower() not in names or not u["username"].lower().startswith(u["parent"].lower() + "~"):
                    raise bad
                auth.check_name(u["parent"])
                if u.get("maxage") not in (None, *auth.AGES) or not re.fullmatch(r"[0-9a-z]{1,24}", u["username"].split("~", 1)[1]):
                    raise bad
            else:
                auth.check_name(u["username"])
            if u.get("pin") and not re.fullmatch(r"[0-9a-f]{32}\$[0-9a-f]{64}", u["pin"]):
                raise bad
            auth.check_access([x for x in u.get("libs", "").split(",") if x] if not u.get("parent") else [], u.get("streams", 2))
            auth.check_languages(u.get("audio", "eng"), u.get("subs", "off"), u.get("sublang", "eng"))
            bytes.fromhex(u["salt"]), bytes.fromhex(u["hash"])
            if not 0 <= u.get("sport_gb", 100) <= 10_000:
                raise bad
            if u.get("asking", "ask") not in ("no", "ask", "yes") or not 0 <= u.get("ask_most", 5) <= 1000:
                raise bad
            mail.address(u.get("email", ""))
            if u["role"] not in ("admin", "viewer") or not 1 <= u["iterations"] <= 5_000_000:
                raise bad
        out["settings"] = [{"key": s["key"], "value": json.dumps(settings.clean(s["key"], json.loads(s["value"])))} for s in out.get("settings", []) if s["key"] in settings.DEFAULTS]
    except (ValueError, KeyError, TypeError):
        raise bad
    return out


def restore(data, me):
    """Put a backup back. The admin doing it keeps their own account as it is, so they can't lock themselves out.
    Returns the people whose account changed. Recordings are left alone."""
    new = read(data)
    with _lock:
        make("before-restore")
        with db.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            old = {r["username"].lower(): dict(r) for r in c.execute("SELECT * FROM users")}
            c.execute("DELETE FROM users WHERE username<>?", (me,))
            for t in TABLES[1:]:
                if t in new:
                    c.execute(f"DELETE FROM {t}")
            for t in TABLES:
                for r in new.get(t, []):
                    if t == "users" and r["username"].lower() == me.lower():
                        continue
                    c.execute(f"INSERT OR REPLACE INTO {t}({','.join(r)}) VALUES({','.join('?' * len(r))})", list(r.values()))
            c.execute("DELETE FROM resets")
            for t in ("watchlist", "wants", "notices", "reports", "petitions"):
                c.execute(f"DELETE FROM {t} WHERE username NOT IN (SELECT username FROM users)")
            now = {r["username"].lower(): dict(r) for r in c.execute("SELECT * FROM users")}
            changed = [u for u in old if now.get(u) != old[u]]
            c.executemany("DELETE FROM sessions WHERE username=? COLLATE NOCASE OR home=? COLLATE NOCASE", [(u, u) for u in old if u not in now or now[u]["hash"] != old[u]["hash"]])
            may = json.dumps([u["username"] for u in now.values() if u["role"] == "admin" or u["live"] and u["record"]])
            c.execute("DELETE FROM rec_rules WHERE username NOT IN (SELECT value FROM json_each(?))", (may,))
            from . import recorder
            for r in c.execute("""SELECT username FROM recordings WHERE status='scheduled' AND username NOT IN (SELECT value FROM json_each(:m))
                                  UNION SELECT username FROM rec_shares WHERE gone=0 AND username NOT IN (SELECT value FROM json_each(:m))""", {"m": may}).fetchall():
                recorder.drop(c, r["username"])
    log.info("a backup was restored")
    return changed


def due(now=None):
    s, t = settings.get("backup"), time.localtime(now)
    return s["on"] and t.tm_hour >= s["hour"] and not any(b["name"].startswith(time.strftime("auto-%Y%m%d", t)) for b in listing())


def run_forever(stopped):
    while True:
        try:
            if due():
                make("auto")
            state["error"] = None
        except Exception as e:
            state["error"] = f"The nightly backup failed ({type(e).__name__})."
            log.exception("backup failed")
        if stopped.wait(600):
            return
