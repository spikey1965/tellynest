"""What the admin can change on the Settings page. Kept in the database as key -> JSON."""
import json
import re

from . import db

LIBS = {"movies": "Films", "movie4k": "Films in 4K", "tv": "TV shows", "tv4k": "TV shows in 4K", "sports": "Sports"}
DEFAULTS = {"libs": {k: {"on": True, "name": n} for k, n in LIBS.items()}, "scan_hours": 6, "backup": {"on": True, "hour": 3, "keep": 14},
            "dvr": {"early": 1, "late": 3, "keep": 0},                      # minutes, minutes, days (0 = for good)
            "streams": 2,                                                   # channels open at once, watching or recording
            "previews": True,                                               # pictures for skipping, and Skip Intro
            "hidden": [],                                                   # channels nobody is shown
            "convert": {"most": 2, "engine": "auto", "quality": 0},         # 0 = the original picture is allowed
            # 0.62: how a video is converted. On its own, so an older version that doesn't know these still starts.
            # cpu_most 0 = no limit of its own, ahead is seconds, away is the best height outside the home
            "encode": {"rate": "normal", "look": "natural", "ahead": 60, "cpu_most": 0, "never": 0, "away": 1080},
            "reach": {"tv": 2160, "web": 2160, "cast": 1080},               # 0.70.3: the best each kind of device gets (2160 = no limit). Its own key, so an older version still starts
            "checklist": {"on": 0, "skip": []},                             # 0.71: "Finish setting up" on the dashboard: only on new installs; what was put away
            "anywhere": {"on": 1, "most": 0, "upload": 0},                  # 0.63: away from home; most 0 = no limit of its own, upload in Mbit/s (0 = not known)
            "network": {"url": ""},                                         # "" = the address from the NAS setup
            "audio": {"surround": True, "lang": "eng", "subs": "off", "sublang": "eng"},   # surround for TVs; languages new people start with
            "plex_sync": True,                                              # bring linked people's Plex history over every night
            "folders": {},
            "pack": {"on": 1, "each": 50, "all": 200, "keep": 14},          # 0.70: Pack for a trip: GB a person, GB together, days
            "sport_keep": 30}                                               # 0.55: days a sport recording is kept (0 = until deleted by hand)                                                  # 0.53: library -> its folder under /media, when it isn't named like the library
PICK = {"reach": {"tv": (2160, 1080, 720, 480), "web": (2160, 1080, 720, 480), "cast": (1080, 720, 480)},
        "pack": {"on": (0, 1), "each": (20, 50, 100, 200), "all": (100, 200, 500, 1000), "keep": (7, 14, 30)},
        "dvr": {"early": (0, 1, 2, 5, 10), "late": (0, 3, 5, 10, 15, 30), "keep": (0, 7, 30, 90, 365)},
        "convert": {"most": (1, 2, 3, 4), "engine": ("auto", "cpu"), "quality": (0, 1080, 720, 480)},
        "encode": {"rate": ("low", "normal", "high"), "look": ("natural", "bright", "rich"), "ahead": (30, 60, 120, 300), "cpu_most": (0, 1, 2, 3), "never": (0, 1), "away": (2160, 1080, 720, 480)}}
FOLDER = re.compile(r"[^/\\\x00-\x1f.][^/\\\x00-\x1f]{0,99}")      # one folder name, not hidden, no slashes
SCAN_HOURS = (0, 1, 3, 6, 12, 24)               # 0 = only when asked
KEEP = (7, 14, 30)


def clean(key, v):
    """The value, checked, with anything missing filled in."""
    if key == "scan_hours":
        if v not in SCAN_HOURS or isinstance(v, bool):
            raise ValueError("Pick how often to scan from the list.")
        return v
    if key == "libs":
        if not isinstance(v, dict) or not set(v) <= set(LIBS):
            raise ValueError("That isn't one of your libraries.")
        out = {}
        for k, name in LIBS.items():
            x = v.get(k, {})
            n = x.get("name", name) if isinstance(x, dict) else None
            if not isinstance(n, str) or not isinstance(x.get("on", True), bool):
                raise ValueError("That library setting isn't right.")
            n = " ".join("".join(c if c.isprintable() else " " for c in n).split())
            if not 1 <= len(n) <= 40:
                raise ValueError("A library name needs 1 to 40 characters.")
            out[k] = {"on": x.get("on", True), "name": n}
        return out
    if key == "backup":
        v = DEFAULTS["backup"] | v if isinstance(v, dict) else {}
        if set(v) != set(DEFAULTS["backup"]) or not isinstance(v["on"], bool) or type(v["hour"]) is not int or not 0 <= v["hour"] <= 23 or v["keep"] not in KEEP:
            raise ValueError("Pick the backup settings from the lists.")
        return v
    if key in PICK:
        v = DEFAULTS[key] | v if isinstance(v, dict) else {}
        if set(v) != set(PICK[key]) or any(type(x) not in (int, str) or x not in PICK[key][k] for k, x in v.items()):
            raise ValueError("Pick these settings from the lists.")
        return v
    if key == "checklist":
        v = DEFAULTS["checklist"] | v if isinstance(v, dict) else {}
        if set(v) != set(DEFAULTS["checklist"]) or v["on"] not in (0, 1) or not isinstance(v["skip"], list) or not set(map(str, v["skip"])) <= {"folders", "live", "family", "away", "apps", "info"}:
            raise ValueError("That list isn't right.")
        return v
    if key == "anywhere":
        v = DEFAULTS["anywhere"] | v if isinstance(v, dict) else {}
        if set(v) != set(DEFAULTS["anywhere"]) or any(type(x) is not int for x in v.values()) or v["on"] not in (0, 1) or not 0 <= v["most"] <= 6 or not 0 <= v["upload"] <= 10000:
            raise ValueError("Pick these settings from the lists. The upload speed is a whole number of Mbit/s, up to 10000.")
        return v
    if key == "audio":
        from .auth import LANGS             # auth reads settings, so not at the top
        v = DEFAULTS["audio"] | v if isinstance(v, dict) else {}
        if set(v) != set(DEFAULTS["audio"]) or not isinstance(v["surround"], bool) or v["lang"] not in (*LANGS, "file") or v["subs"] not in ("off", "foreign", "always") or v["sublang"] not in LANGS:
            raise ValueError("Pick the sound settings from the lists.")
        return v
    if key in ("previews", "plex_sync"):
        if not isinstance(v, bool):
            raise ValueError("That setting is on or off.")
        return v
    if key == "streams":
        if type(v) is not int or not 1 <= v <= 4:
            raise ValueError("Pick 1 to 4 streams.")
        return v
    if key == "hidden":
        if not isinstance(v, list) or len(v) > 20000 or any(type(x) is not int or not 0 <= x < 2 ** 63 for x in v):
            raise ValueError("That list of channels isn't right.")
        return sorted(set(v))
    if key == "sport_keep":
        if type(v) is not int or v not in (0, 7, 14, 30, 60):
            raise ValueError("Pick how long to keep sport recordings from the list.")
        return v
    if key == "folders":
        if not isinstance(v, dict) or not set(v) <= set(LIBS) or any(not isinstance(x, str) or x and not FOLDER.fullmatch(x) for x in v.values()):
            raise ValueError("A folder is one name inside the media folder.")
        return {k: x for k, x in v.items() if x and x != k}
    if key == "network":
        u = v.get("url") if isinstance(v, dict) and set(v) == {"url"} else None
        if not isinstance(u, str) or (u := u.strip().rstrip("/").lower()) and not re.fullmatch(r"https?://[a-z0-9]([a-z0-9.-]*[a-z0-9])?(:\d{1,5})?", u):
            raise ValueError("Type the address like https://player.example.com, with nothing after the name.")
        return {"url": u}
    raise ValueError("There's no such setting.")


def get(key, c=None):
    if c is None:
        with db.conn() as c:
            return get(key, c)
    r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return clean(key, json.loads(r["value"])) if r else json.loads(json.dumps(DEFAULTS[key]))


def save(changes):
    changes = {k: clean(k, v) for k, v in changes.items()}          # all of them are checked before any is kept
    with db.conn() as c:
        for k, v in changes.items():
            c.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (k, json.dumps(v)))


def libs_on(c=None):
    return [k for k, v in get("libs", c).items() if v["on"]]
