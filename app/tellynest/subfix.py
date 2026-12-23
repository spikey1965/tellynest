"""0.69: "Find subtitles" and "Something wrong with these?" in the player, carried out by Bazarr.

People ask here; the asking waits in subjobs. On a server with its own jobs (/config/host-jobs) tools/subtitles.py picks it up and holds
the Bazarr keys; anywhere else this does it itself with the address and key from Settings > Subtitles (/config/bazarr.json, like arrs.json).
What was there before is kept in subold, so it can be put back."""
import json
import logging
import os
import sys
import threading
import time

from . import arrs, bazarr, db

log = logging.getLogger("tellynest")
KINDS = {"main": "Bazarr", "uhd": "Bazarr 4K"}
ROOTS = {"movies": "main", "tv": "main", "movie4k": "uhd", "tv4k": "uhd"}
WHAT = {"find": "Find subtitles", "other": "Try different ones", "sync": "Fix the timing", "undo": "Put the old ones back"}
DAILY = {"get": 10, "sync": 20}                # a person a day; the owner has no limit here
WAIT, STALE, ALIVE, MISSING, KEEP = 4 * 60, 20 * 60, 21 * 60, 1800, 90 * 86400
_save, _soon = threading.Lock(), threading.Event()
_at = lambda name: os.path.join(db.DATA, name)


# ---------- is there anything to carry it out ----------
def load():
    try:
        with open(_at("bazarr.json")) as f:
            d = json.load(f)
        return {k: v for k, v in d.items() if k in KINDS and isinstance(v, dict) and arrs.URL.fullmatch(v.get("url", "")) and arrs.KEY.fullmatch(v.get("key", ""))}
    except (OSError, ValueError, AttributeError):
        return {}


def ready(root):
    if root not in ROOTS:
        return False
    if arrs.host_jobs():
        try:
            return time.time() - os.stat(_at("subs-job")).st_mtime < ALIVE         # the server's own job says it's there
        except OSError:
            return False
    return bool(load())


# ---------- asking ----------
def name_of(f):
    return f["title"] + (f" S{f['season']} E{f['ep']}" if f["season"] is not None else "")


def _old(c, path, now=None):
    """What was there before, as long as the files are still as this left them"""
    r = c.execute("SELECT * FROM subold WHERE path=?", (path,)).fetchone()
    if not r:
        return None
    return r if json.loads(r["now"]) == (now or bazarr.prints(bazarr.sidecars(path))) else None


def offer(c, f, subs, lang):
    """What the player can offer for this file: subs are its text subtitles, lang the person's own (eng)"""
    from . import media
    mine = [s for s in subs if s["id"][0] in "fe" and media.language(s["lang"]) == lang and not s["forced"]]
    return {"find": not mine, "undo": bool(_old(c, f["path"])), "sync": [s["id"] for s in subs if s.get("ours")]}


def ask(c, user, owner, who, f, what, sub, lang):
    """The id of the job. ValueError with something to show when it can't be done."""
    now, day = int(time.time()), int(time.mktime(time.localtime()[:3] + (0,) * 5 + (-1,)))
    c.execute("BEGIN IMMEDIATE")
    r = c.execute("SELECT id, username, what FROM subjobs WHERE path=? AND state IN ('queued','claimed')", (f["path"],)).fetchone()
    if r:
        if r["what"] == what and r["username"].lower() == user.lower():
            return r["id"]                      # pressed twice
        raise ValueError("Someone's already changing these. Try again in a minute.")
    if what == "undo" and not _old(c, f["path"]):
        raise ValueError("The old ones aren't there any more.")
    if what == "sync" and not (sub and bazarr.tag(f["path"], sub)):
        raise ValueError("The timing of these can't be fixed for you. Use Subtitle timing instead.")
    group = {"find": ("find", "other"), "other": ("find", "other"), "sync": ("sync", "sync")}.get(what)
    if group and not owner:
        n, most = c.execute("SELECT count(*) FROM subjobs WHERE username=? AND created>=? AND what IN (?,?)", (user, day, *group)).fetchone()[0], DAILY["sync" if what == "sync" else "get"]
        if n >= most:
            raise ValueError(f"That's {most} today. Try again tomorrow.")
    if c.execute("SELECT count(*) FROM subjobs WHERE state IN ('queued','claimed')").fetchone()[0] >= 5:
        raise ValueError("It's busy with other subtitles. Try again in a few minutes.")
    i = c.execute("""INSERT INTO subjobs(username, who, title, path, root, season, what, sub, lang, state, created, at) VALUES(?,?,?,?,?,?,?,?,?,'queued',?,?)""",
                  (user, who, name_of(f), f["path"], f["root"], f["season"], what, sub or "", lang, now, now)).lastrowid
    return i


def poke():
    """After the asking is saved: wake whoever does it"""
    try:
        with open(_at("subs-wanted"), "w") as f:
            f.write("1")
    except OSError:
        log.warning("couldn't leave a note for the subtitles job")
    _soon.set()


def tidy(c):
    now = int(time.time())
    c.execute("UPDATE subjobs SET state='failed', note='Nothing picked this up. Try again later.', at=? WHERE state='queued' AND at<?", (now, now - WAIT))
    c.execute("UPDATE subjobs SET state='failed', note='That didn''t finish. Try again.', before='', at=? WHERE state='claimed' AND at<?", (now, now - STALE))


def answer(c, jid, user):
    tidy(c)
    r = c.execute("SELECT state, note, name, changed, path FROM subjobs WHERE id=? AND username=?", (jid, user)).fetchone()
    return r and dict(r)


# ---------- whoever carries it out: take what's waiting, say how it went ----------
def pending():
    out, now = [], int(time.time())
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        tidy(c)
        busy = c.execute("SELECT 1 FROM subjobs WHERE state='claimed'").fetchone()
        for j in [] if busy else c.execute("SELECT * FROM subjobs WHERE state='queued' ORDER BY id LIMIT 1").fetchall():        # one at a time
            have = bazarr.sidecars(j["path"])
            old = _old(c, j["path"], bazarr.prints(have))
            if j["what"] == "other" and j["sub"] in have:             # the one they don't want: never again for this file
                c.execute("INSERT OR IGNORE INTO subtried VALUES(?,?)", (j["path"], bazarr.print_of(have[j["sub"]])))
            shift = {r["sub"][2:]: r["shift"] for r in c.execute("SELECT sub, shift, stamp FROM sub_shift WHERE path=? AND sub LIKE 'f:%'", (j["path"],))
                     if r["stamp"] == _stamp(j["path"], r["sub"][2:])}
            c.execute("UPDATE subjobs SET state='claimed', at=?, before=? WHERE id=?", (now, json.dumps({"files": have, "shift": shift}), j["id"]))
            out.append({k: j[k] for k in ("id", "path", "root", "season", "what", "sub", "lang")}
                       | {"tried": [r[0] for r in c.execute("SELECT mark FROM subtried WHERE path=?", (j["path"],))], "old": json.loads(old["files"]) if old else {}})
            if j["what"] == "undo" and not old:
                out.pop()
                c.execute("UPDATE subjobs SET state='failed', note='The old ones aren''t there any more.', before='' WHERE id=?", (j["id"],))
    return out


def _stamp(path, name):
    try:
        return int(os.stat(os.path.join(os.path.dirname(path), name)).st_mtime)
    except OSError:
        return None


def done(rows):
    now = int(time.time())
    with db.conn() as c:
        c.execute("BEGIN IMMEDIATE")
        for x in rows:
            j = c.execute("SELECT * FROM subjobs WHERE id=? AND state='claimed'", (x["id"],)).fetchone()
            if not j:
                continue
            c.executemany("INSERT OR IGNORE INTO subtried VALUES(?,?)", [(j["path"], str(m)[:60]) for m in x.get("tried") or []])
            after = bazarr.prints(bazarr.sidecars(j["path"]))
            was, ok = json.loads(j["before"] or "{}"), bool(x.get("ok"))
            if ok and j["what"] == "undo":
                r = c.execute("SELECT shift FROM subold WHERE path=?", (j["path"],)).fetchone()
                for n, s in json.loads(r["shift"] if r else "{}").items():                  # and the timing people had set on them
                    if n in after:
                        c.execute("INSERT OR REPLACE INTO sub_shift VALUES(?,?,?,?)", (j["path"], "f:" + n, _stamp(j["path"], n), s))
                c.execute("DELETE FROM subold WHERE path=?", (j["path"],))
            elif was.get("files") and after != bazarr.prints(was["files"]):
                if c.execute("SELECT now FROM subold WHERE path=?", (j["path"],)).fetchone() and _old(c, j["path"], bazarr.prints(was["files"])):
                    c.execute("UPDATE subold SET now=?, at=? WHERE path=?", (json.dumps(after), now, j["path"]))                  # still the first ones
                else:
                    c.execute("INSERT OR REPLACE INTO subold VALUES(?,?,?,?,?)", (j["path"], json.dumps(was["files"]), json.dumps(was["shift"]), json.dumps(after), now))
            name = str(x.get("name") or "")
            c.execute("UPDATE subjobs SET state=?, note=?, name=?, changed=?, before='', at=? WHERE id=?",
                      ("done" if ok else "failed", str(x.get("note") or "")[:300], name if name in after else "", int(bool(x.get("changed"))), now, j["id"]))
        for t in ("subjobs", "subold"):
            c.execute(f"DELETE FROM {t} WHERE at<?" + (" AND state IN ('done','failed')" if t == "subjobs" else ""), (now - KEEP,))


def keep_missing(d):
    tmp = _at("subs-missing.json.tmp")
    with open(tmp, "w") as f:
        json.dump(d, f)
    os.replace(tmp, _at("subs-missing.json"))


# ---------- Settings > Subtitles ----------
def status(c):
    try:
        with open(_at("subs-missing.json")) as f:
            gone = json.load(f)
    except (OSError, ValueError):
        gone = None
    have, host = load(), arrs.host_jobs()
    tidy(c)
    return {"host": host, "on": ready("tv"), "missing": gone, "links": {k: {"name": n, "url": have.get(k, {}).get("url", ""), "key": k in have} for k, n in KINDS.items()},
            "jobs": [dict(r) | {"what": WHAT.get(r["what"], r["what"])} for r in c.execute("SELECT who, title, what, state, note, at FROM subjobs ORDER BY id DESC LIMIT 20")]}


def save(new):
    if arrs.host_jobs():
        raise PermissionError("This server's own job looks after Bazarr here.")
    if not isinstance(new, dict) or not set(new) <= set(KINDS):
        raise ValueError("That isn't one of the connections.")
    with _save:
        have = load()
        for k, v in new.items():
            if not isinstance(v, dict):
                raise ValueError("That connection isn't right.")
            url, key = _url(v.get("url")), str(v.get("key") or "").strip()
            if not url:
                have.pop(k, None)
                continue
            key = key or (have.get(k, {}).get("key", "") if have.get(k, {}).get("url") == url else "")        # a kept key only goes to the address it was given for
            if not arrs.KEY.fullmatch(key):
                raise ValueError(f"{KINDS[k]}: paste its API key (in Bazarr: Settings > General).")
            have[k] = {"url": url, "key": key}
        fd = os.open(_at("bazarr.json.tmp"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(have, f)
        os.replace(_at("bazarr.json.tmp"), _at("bazarr.json"))
    _soon.set()


def _url(u):
    try:
        return arrs._clean_url(u)
    except ValueError:
        raise ValueError("Type the address like http://192.168.1.20:6767, with nothing after it.") from None


def test(kind, url, key):
    if arrs.host_jobs():
        raise PermissionError("This server's own job looks after Bazarr here.")
    if kind not in KINDS:
        raise ValueError("That isn't one of the connections.")
    url, key = _url(url), (key or "").strip()
    if not url:
        raise ValueError("Type its address first.")
    if not key:
        kept = load().get(kind, {})
        key = kept.get("key", "") if kept.get("url") == url else ""
    if not arrs.KEY.fullmatch(key):
        return {"ok": False, "said": "Paste its API key first."}
    try:
        v = ((bazarr.Bazarr(url, key).call("system/status") or {}).get("data") or {}).get("bazarr_version")
    except bazarr.Fail as e:
        return {"ok": False, "said": str(e)}
    except AttributeError:
        v = None
    return {"ok": True, "said": f"Connected to Bazarr {v}."} if v else {"ok": False, "said": "Something answered, but it isn't Bazarr."}


def once(have):
    """Do what's waiting. True when there was something."""
    jobs = pending()
    for j in jobs:
        v = have.get(ROOTS[j["root"]]) or have.get("main")
        done([bazarr.Bazarr(v["url"], v["key"]).run(j) if v else {"id": j["id"], "ok": False, "note": "Bazarr isn't connected for this library."}])
    return bool(jobs)


def run_forever(stop):
    if arrs.host_jobs():
        return
    last = 0
    while not stop.is_set():
        have = load()
        try:
            while have and once(have):
                pass
            if have and time.time() - last > MISSING:
                last = time.time()
                keep_missing(bazarr.together([bazarr.Bazarr(v["url"], v["key"]).missing() for v in have.values()]))
        except bazarr.Fail as e:
            log.info("subtitles: %s", e)
        except Exception:
            log.exception("subtitles")
        _soon.wait(60)
        _soon.clear()


if __name__ == "__main__":                    # the NAS side: pending / done / missing
    if sys.argv[1:] == ["pending"]:
        print(json.dumps(pending()))
    elif sys.argv[1:] == ["done"]:
        done(json.load(sys.stdin))
    elif sys.argv[1:] == ["missing"]:
        keep_missing(json.load(sys.stdin))
    else:
        sys.exit("pending, done or missing")
