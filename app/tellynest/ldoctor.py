"""Library Doctor on the dashboard. Tellynest pairs with it the way Library Doctor's phone app does: a pairing code made in
Library Doctor is swapped once for Tellynest's own key. Library Doctor keeps only a hash of the key and lets it read, never
change settings. The key stays in /config/ldoctor.json (mode 600) and is never sent to a browser."""
import json
import os
import re
import time
import urllib.error
import urllib.request

from . import db

NAMES = {"quality": "Picture or sound quality", "missing": "Missing episodes or files", "apps": "Problems in your apps",
         "unwatched": "Not watched for a long time", "meta": "Wrong details or posters", "health": "Damaged files",
         "subs": "Subtitles", "queue": "Stuck downloads", "dupes": "Duplicates", "naming": "File names"}
_cache = {"at": 0, "v": None}
TTL = 120


def _path():
    return os.path.join(db.DATA, "ldoctor.json")


def saved():
    try:
        with open(_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(d):
    p = _path()
    with open(os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(d, f)
    os.replace(p + ".tmp", p)


def clean_url(url):
    url = (url or "").strip().rstrip("/")
    if not re.fullmatch(r"https?://[A-Za-z0-9.-]{1,200}(:\d{1,5})?", url):
        raise ValueError("Give Library Doctor's address, like https://librarydoctor.example.com")
    return url


def _call(url, path, token=None, body=None, timeout=15):
    h = {"Accept": "application/json", "User-Agent": "Tellynest"}
    if token:
        h.update({"Authorization": "Bearer " + token} if token.startswith("ldd_") else {"X-Api-Key": token})
    if body is not None:
        h["Content-Type"] = "application/json"
    r = urllib.request.Request(url + path, data=None if body is None else json.dumps(body).encode(), headers=h)
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return json.loads(f.read(200_000))


def _why(e):
    if isinstance(e, urllib.error.HTTPError):
        if e.code == 401:
            return "Library Doctor doesn't know Tellynest's key any more (it was changed or removed there). Connect again."
        if e.code == 403:
            return "Library Doctor's address turned Tellynest away. It only lets in devices at home."
        if e.code == 404:
            return "That address isn't Library Doctor, or its phone pairing is switched off."
        return f"Library Doctor answered with an error ({e.code})."
    return "Library Doctor didn't answer. Check it's running and the address is right."


def pair(url, code):
    url = clean_url(url)
    code = re.sub(r"[^A-Za-z0-9-]", "", code or "")[:40]
    if not code:
        raise ValueError("Type the pairing code from Library Doctor.")
    if re.fullmatch(r"[0-9a-f]{32}", code.lower()):            # 0.76: its API key, copied from its Settings
        try:
            d = _call(url, "/api/devices/me", token=code.lower())
        except urllib.error.HTTPError as e:
            raise ValueError("Library Doctor didn't accept that key. Copy it again from its Settings → API key." if e.code == 401 else _why(e)) from None
        except (OSError, ValueError) as e:
            raise ValueError(_why(e)) from None
        if not d.get("ok"):
            raise ValueError("That address isn't Library Doctor.")
        _save({"url": url, "token": code.lower(), "server": d.get("server") or "", "paired": int(time.time())})
        _cache.update(at=0, v=None)
        return {"server": d.get("server") or ""}
    if len(code) > 20:
        raise ValueError("That isn't a pairing code. Make one in Library Doctor's Settings → Phone app.")
    try:
        d = _call(url, "/api/devices/claim", body={"code": code, "name": "Tellynest", "platform": "web"})
    except (OSError, ValueError) as e:
        raise ValueError(_why(e)) from None
    if not d.get("ok") or not str(d.get("token", "")).startswith("ldd_"):
        raise ValueError(d.get("error") or "Library Doctor didn't accept that code.")
    _save({"url": url, "token": d["token"], "server": d.get("server") or "", "paired": int(time.time())})
    _cache.update(at=0, v=None)
    return {"server": d.get("server") or ""}


def unlink():
    try:
        os.remove(_path())
    except FileNotFoundError:
        pass
    _cache.update(at=0, v=None)


def _score(s):
    """Out of 100. Library Doctor sends the parts as well, with the whole of it as "overall"."""
    s = s.get("overall") if isinstance(s, dict) else s
    return s if isinstance(s, (int, float)) and not isinstance(s, bool) else None


def summary(fresh=False):
    """Library Doctor's headline numbers, kept for a couple of minutes. None when it isn't paired."""
    s = saved()
    if not s.get("token"):
        return None
    if not fresh and _cache["v"] and time.time() - _cache["at"] < TTL:
        return _cache["v"]
    try:
        d = _call(s["url"], "/api/summary", token=s["token"], timeout=5)
        last = d.get("last_scan") or {}
        top = sorted((d.get("by_chk") or {}).items(), key=lambda kv: -kv[1])[:4]
        v = {"ok": True, "url": s["url"], "server": d.get("name") or s.get("server") or "", "score": _score(d.get("score")), "open": d.get("open") or 0,
             "top": [[NAMES.get(k, k.replace("_", " ").capitalize()), n] for k, n in top],
             "last": {"finished": last.get("finished"), "files": last.get("files"), "ok": last.get("ok")} if last else None,
             "trash": d.get("trash") or {"count": 0, "size": 0}, "running": bool(d.get("running")), "progress": d.get("progress"),
             "step": d.get("step") or "", "version": d.get("version") or ""}
    except (OSError, ValueError) as e:
        v = {"ok": False, "url": s["url"], "error": _why(e)}
    _cache.update(at=time.time(), v=v)
    return v
