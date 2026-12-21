"""Problems sent to Gotify, so the admin hears about a failed recording or backup without opening the dashboard.
The Gotify app token is kept in /config/gotify.json (mode 600) and never sent back to a browser.
The same problem is sent once every 6 hours at most, and no more than 20 a day."""
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request

from . import db

AGAIN = 6 * 3600
DAILY = 20
_sent, _day = {}, []
_lock = threading.Lock()
# what's worth a message: errors from anywhere, and these warnings
LOUD = ("tellynest.recorder", "tellynest.backup", "tellynest.live", "tellynest.library", "tellynest.tnlive.catalog")


def _path():
    return os.path.join(db.DATA, "gotify.json")


def saved():
    try:
        with open(_path()) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save(url, token):
    url = (url or "").strip().rstrip("/")
    if not re.fullmatch(r"https?://[A-Za-z0-9.-]{1,200}(:\d{1,5})?(/[A-Za-z0-9._~/-]*)?", url):
        raise ValueError("Give Gotify's address, like https://gotify.example.com")
    old = saved()
    token = (token or "").strip() or (old.get("token") if old.get("url") == url else "")
    if not re.fullmatch(r"[A-Za-z0-9._-]{8,100}", token or ""):
        raise ValueError("Paste the app token from Gotify (Apps → Create application).")
    p = _path()
    with open(os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump({"url": url, "token": token}, f)
    os.replace(p + ".tmp", p)


def forget():
    try:
        os.remove(_path())
    except FileNotFoundError:
        pass


def send(title, text, priority=5):
    s = saved()
    if not s.get("token"):
        raise ValueError("Gotify isn't set up.")
    r = urllib.request.Request(s["url"] + "/message", method="POST", data=json.dumps({"title": title, "message": text, "priority": priority}).encode(),
                               headers={"Content-Type": "application/json", "X-Gotify-Key": s["token"], "User-Agent": "Tellynest"})
    try:
        with urllib.request.urlopen(r, timeout=10) as f:
            f.read(1000)
    except urllib.error.HTTPError as e:
        raise ValueError("Gotify refused the token." if e.code in (401, 403) else f"Gotify answered with an error ({e.code}).") from None
    except OSError:
        raise ValueError("Gotify didn't answer. Check the address.") from None


def worth(r):
    return r.levelno >= logging.ERROR or (r.levelno >= logging.WARNING and r.name.startswith(LOUD))


def maybe(text, bad):
    """Send a problem if Gotify is set up and it hasn't been sent lately. Runs on its own thread: logging never waits."""
    if not os.path.exists(_path()):
        return False
    key = re.sub(r"\d+", "#", text)[:200]
    now = time.time()
    with _lock:
        if now - _sent.get(key, 0) < AGAIN:
            return False
        _day[:] = [t for t in _day if now - t < 86400]
        if len(_day) >= DAILY:
            return False
        _sent[key] = now
        _day.append(now)

    def go():
        try:
            send("Tellynest: something went wrong" if bad else "Tellynest", text, 8 if bad else 5)
        except Exception:
            pass
    _start(go)
    return True


def _start(fn):
    threading.Thread(target=fn, daemon=True).start()
