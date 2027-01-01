"""Tellynest: the web server and its JSON API. Everything except the login page needs an account."""
import base64
import datetime
import hashlib
import asyncio
import json
import logging
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import threading
import http.client
import urllib.error
import urllib.request
import time
from collections import deque
from contextlib import asynccontextmanager
from urllib.parse import quote, urlparse

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import discmore, sportauto, alerts, arrs, auth, bazarr, subfix, chansearch, livepics, mail, sportart, backup, db, discover, downloads, ldoctor, qr, library, live, media, plex, previews, mysports, nights, recorder, reports, screen, settings, setup
from . import titleinfo, ldread
from . import chancheck, fixtures, sportarr          # 0.61
from . import anywhere, converting
from . import speed          # 0.77
from . import people as peoplepages, pack          # 0.70
from . import seasons as seasonal
from . import asks, crests, discfill, filmography, petitions          # 0.76: Discover and requests without a server job

VERSION = "0.77.0"
URL = os.environ.get("TELLYNEST_URL", "").rstrip("/")          # the https address, for invite links and phones
# What a Chromecast is sent to. It asks Google's DNS, not the home one, so it needs an address the whole internet knows.
CAST_URL = os.environ.get("TELLYNEST_CAST_URL", "").rstrip("/")
CAST_SRC = f" {CAST_URL}" if CAST_URL else ""          # an AirPlay address is given to the page's video as a second source
mimetypes.add_type("application/manifest+json", ".webmanifest")
HERE = os.path.dirname(__file__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
for _n in ("httpx", "httpcore"):         # they write whole addresses, and an IPTV address has the login in it
    logging.getLogger(_n).setLevel(logging.WARNING)
_stop = threading.Event()
STARTED = int(time.time())
problems = deque(maxlen=30)


# the built-in tuner (tnlive): IPTV playlists and guides set up inside Tellynest
try:
    from tnlive import addon as tuner
except ImportError:
    tuner = None
if tuner is not None:
    tuner.EXTRA = chansearch.extra_ok                     # 0.56: switched-off channels an admin opens from Sports search


class Problems(logging.Handler):
    """Keeps the latest warnings for the dashboard, without addresses: those can hold passwords."""
    def emit(self, r):
        try:
            text = re.sub(r"\w+://\S+", "(address)", tuner.scrub(r.getMessage()) if tuner else r.getMessage())
            what = " ".join(text.split())[:300]
            problems.append({"at": int(r.created), "what": what, "bad": r.levelno >= logging.ERROR})
            if alerts.worth(r):
                alerts.maybe(what, r.levelno >= logging.ERROR)
        except Exception:
            pass


logging.getLogger("tellynest").addHandler(Problems(logging.WARNING))
if downloads.check not in library.AFTER:
    library.AFTER.append(downloads.check)          # 0.49: after each scan, "Ready to watch" for what someone was waiting for
if reports.after_scan not in library.AFTER:
    library.AFTER.append(reports.after_scan)       # 0.50: a new file where a reported one was = fixed, and the reporter is told


def _scan_loop():
    last = 0
    while True:
        try:
            hours = settings.get("scan_hours")
            if not last or hours and time.time() - last >= hours * 3600:
                last = time.time()
                library.scan()
        except Exception:
            logging.getLogger(__name__).exception("scan loop")
        if _stop.wait(60):
            return


def can_write():
    """The commonest first-run trip: Docker made the folders itself, so they belong to root"""
    for d in (db.DATA, media.WORK):
        if not os.path.isdir(d) or not os.access(d, os.W_OK):
            raise RuntimeError(f"Tellynest can't write to {d}. On the server, give that folder to the user the container runs as: sudo chown {os.getuid()}:{os.getgid()} <the folder>, then start it again.")


@asynccontextmanager
async def lifespan(_):
    can_write()
    db.init()
    setup.start()                           # 0.53: a brand-new install prints its setup code in the log
    try:
        downloads.seed()                    # 0.49: what was asked for before, so arrivals get a notice
    except Exception:
        logging.getLogger("tellynest").exception("wants seed")
    media.sweep()
    anywhere.note()
    if tuner:
        try:
            await tuner.start()
        except Exception:
            logging.getLogger("tellynest").exception("live TV add-on didn't start")
    threading.Thread(target=media.tend_forever, args=(_stop,), daemon=True).start()
    threading.Thread(target=_scan_loop, daemon=True).start()
    threading.Thread(target=live.refresh_forever, args=(_stop,), daemon=True).start()
    threading.Thread(target=backup.run_forever, args=(_stop,), daemon=True).start()
    threading.Thread(target=recorder.run_forever, args=(_stop,), daemon=True).start()
    threading.Thread(target=previews.run_forever, args=(_stop,), daemon=True).start()
    threading.Thread(target=plex.run_forever, args=(_stop,), daemon=True).start()
    threading.Thread(target=downloads.watch_forever, args=(_stop,), daemon=True).start()
    threading.Thread(target=screen.tick_forever, args=(_stop,), daemon=True).start()       # 0.52
    threading.Thread(target=arrs.run_forever, args=(_stop,), daemon=True).start()
    threading.Thread(target=discfill.run_forever, args=(_stop,), daemon=True).start()      # 0.76: only with a TMDB key in Settings
    threading.Thread(target=asks.run_forever, args=(_stop,), daemon=True).start()          # 0.76: only with Radarr or Sonarr in Settings
    threading.Thread(target=subfix.run_forever, args=(_stop,), daemon=True).start()        # 0.69: only with Bazarr connected in Settings
    threading.Thread(target=pack.run_forever, args=(_stop,), daemon=True).start()        # 0.70: Pack for a trip
    threading.Thread(target=peoplepages.run_forever, args=(_stop,), daemon=True).start()        # 0.70: only with a TMDB key in Settings
    threading.Thread(target=titleinfo.run_forever, args=(_stop,), daemon=True).start()     # 0.72: descriptions and posters without Radarr or Sonarr
    threading.Thread(target=sportarr.run_forever, args=(_stop,), daemon=True).start()      # 0.61: only with Sportarr connected in Settings
    threading.Thread(target=livepics.run_forever, args=(_stop,), daemon=True).start()      # 0.54: small copies of live sport pictures          # 0.53: only with /config/arrs.json, never with host-jobs
    threading.Thread(target=sportauto.run_forever, args=(_stop,), daemon=True).start()        # 0.76: record every match, and the bell before one
    threading.Thread(target=crests.run_forever, args=(_stop,), daemon=True).start()        # 0.76: league and team logos, only with a TheSportsDB key and photos on
    threading.Thread(target=sportart.run_forever, args=(_stop,), daemon=True).start()      # 0.60: photos for the top of the Sports page
    if os.environ.get("CUDA_CACHE_PATH"):
        threading.Thread(target=media.warm, daemon=True).start()
    yield
    _stop.set()
    if tuner:
        await tuner.stop()
    recorder.shutdown()
    media.stop_all()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
if tuner:
    from tnlive import admin as tuner_admin
    app.include_router(tuner.router)
    app.include_router(tuner_admin.make_router(lambda request: admin(request)))
OPEN = {"/", "/health", "/api/setup", "/api/setup/admin", "/api/login", "/api/invite/check", "/api/invite/accept", "/api/forgot", "/api/reset", "/api/reset/check", "/sw.js", "/api/tv/start", "/api/tv/collect"}
# What a TV's key is good for: browsing and playing. Never accounts, invites, passwords or approving another TV.
TV_MAY = re.compile(r"/hls/.+|/api/speed/live|/api/(boxset|speed|screen|report|library|person|logout|live|recordings|languages|discover|calendar|profiles|profiles/switch|lists|home/because|home/season|sports/calendar|sports/where|sports/logo/[a-z0-9.-]+)|/api/(title|watchlist|art|play|live|recordings|rules|beat|stop|progress|watched|subs|continue|discover|lists)/.+")


OUTSIDE = "x-tellynest-outside"         # the entrance for visitors from the internet always adds this, so it can't be left off
HOME_ONLY = re.compile(r"/health|/api/tv/(start|collect)|/api/setup(/admin)?")
HOME_SIGNED = re.compile(r"/api/nights(/.*)?|/api/setup/folders|/api/settings/arrs(/.*)?|/api/settings/bazarr(/.*)?|/api/settings/tmdb|/api/trip(/.*)?|/api/settings/sportarr(/.*)?|/api/settings/sportsdb|/api/settings/ldkey(/.*)?")          # 0.52: Movie night is for the people at home (checked after the sign-in)


def highest(request):
    """The best quality this visitor may have: 0 is no limit. Away from home it's 1080p, so 4K doesn't fill the broadband,
    unless the admin allows 4K (0.70.1): then it's the same as at home. A Chromecast gets 1080p too: it comes in from outside, and most of them can't show more."""
    q, reach = settings.get("convert")["quality"], settings.get("reach")
    cast = getattr(request.state, "cast", False)
    caps = [reach["cast"] if cast else reach["tv"] if (getattr(request.state, "acct", None) or {}).get("tv") else reach["web"]]      # 0.70.3: each kind of device has its own
    if request.state.outside:                   # 0.62: the admin can make it less than 1080p
        caps.append(settings.get("encode")["away"])
    caps = [x for x in (q, *caps) if x and x != 2160]
    return min(caps) if caps else 0


def this_device(request):
    """The same for everything one phone, browser or TV plays. Not its key, only a mark made from it."""
    return hashlib.sha256((request.state.token or "").encode()).hexdigest()[:16]


CORS = {"Access-Control-Allow-Origin": "*"}        # the Chromecast's player page is on Google's site. The key is in the address, no cookies


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    if OUTSIDE in request.headers and not await asyncio.to_thread(anywhere.on):          # 0.63: switched off means nobody gets in, a Chromecast included
        return PlainTextResponse("Watching away from home is switched off.", status_code=403)
    if path.startswith("/cast/"):       # a Chromecast: no account, only the key in the address, which the route checks
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=CORS | {"Access-Control-Allow-Methods": "GET", "Access-Control-Allow-Headers": "*", "Access-Control-Max-Age": "86400"})
        r = await call_next(request)
        r.headers.update(CORS)
        r.headers["X-Content-Type-Options"] = "nosniff"
        return r
    if request.method not in ("GET", "HEAD"):
        origin = request.headers.get("origin")
        if origin and urlparse(origin).netloc != request.headers.get("host"):
            return PlainTextResponse("Cross-site request refused", status_code=403)
    if tuner and path.startswith(("/o/", "/s/")):       # the built-in tuner's addresses: this machine only, checked there
        return await call_next(request)
    request.state.user = None
    out = request.state.outside = OUTSIDE in request.headers
    if out and HOME_ONLY.fullmatch(path):
        return JSONResponse({"detail": "This only works at home."}, status_code=404)
    if path.startswith("/api/ld/"):         # Library Doctor's own key: this and nothing else, at home only. An account doesn't open it
        if not await asyncio.to_thread(ldread.allowed, request.headers.get(ldread.HEADER, "")):
            return JSONResponse({"detail": "That key isn't right, or it was removed."}, status_code=401)
        if out:
            return JSONResponse({"detail": "This only works at home."}, status_code=404)
    elif path not in OPEN and not path.startswith("/static/"):
        kind, _, key = request.headers.get("authorization", "").partition(" ")
        token = request.state.token = key.strip() if kind.lower() == "bearer" else request.cookies.get(auth.COOKIE)
        acct = await asyncio.to_thread(auth.session_user, token, request.headers.get("user-agent", ""), out)
        if not acct:
            return JSONResponse({"detail": "Please sign in."}, status_code=401)
        if acct["tv"] and not TV_MAY.fullmatch(path):
            return JSONResponse({"detail": "Do this on your phone or computer."}, status_code=403)
        if out and not acct["away"] and path != "/api/logout":
            return JSONResponse({"detail": "This account only works at home."}, status_code=403)
        if out:                         # nobody is an admin from outside, whatever their account says
            acct["role"] = "viewer"
            if HOME_SIGNED.fullmatch(path):
                return JSONResponse({"detail": "This only works at home."}, status_code=404)
        request.state.user, request.state.role, request.state.acct = acct["username"], acct["role"], acct
        if out:
            anywhere.came_in(this_device(request), acct["username"], request.client.host if request.client else "")
    r = await call_next(request)
    r.headers.setdefault("X-Content-Type-Options", "nosniff")
    r.headers.setdefault("Referrer-Policy", "same-origin")
    r.headers.setdefault("X-Frame-Options", "DENY")
    r.headers.setdefault("Content-Security-Policy", f"default-src 'self'; script-src 'self' https://www.gstatic.com; img-src 'self' data: http: https:; media-src 'self' blob:{CAST_SRC}; "
                         "worker-src 'self' blob:; frame-ancestors 'none'; form-action 'self'; base-uri 'none'; object-src 'none'")
    if path.startswith("/api/"):
        r.headers.setdefault("Cache-Control", "no-store")
    return r


class Static(StaticFiles):
    """Browsers must ask whether a file changed, or they carry on running an old version after an update."""
    def file_response(self, *a, **k):
        r = super().file_response(*a, **k)
        r.headers["Cache-Control"] = "no-cache"
        return r


app.mount("/static", Static(directory=os.path.join(HERE, "static")), name="static")
with open(os.path.join(HERE, "static", "index.html"), encoding="utf-8") as _f:          # the version in each address skips copies saved before this
    INDEX = re.sub(r'(/static/[\w.-]+\.(?:js|css|svg|png|webmanifest))"', rf'\1?v={VERSION}"', _f.read())


@app.get("/")
def index():
    return Response(INDEX, media_type="text/html", headers={"Cache-Control": "no-cache"})


@app.get("/sw.js")
def service_worker():
    return FileResponse(os.path.join(HERE, "static", "sw.js"), media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/health")
def health():
    with db.conn() as c:
        c.execute("SELECT 1 FROM titles LIMIT 1")
    return {"ok": True, "version": VERSION}


@app.post("/api/login")
def login(request: Request, username: str = Body(max_length=200), password: str = Body(max_length=200), code: str | None = Body(None, max_length=20)):
    try:
        token = auth.login(username, password, request.client.host if request.client else "", auth.device(request.headers.get("user-agent", "")), request.state.outside, code)
    except auth.NeedCode as e:
        return JSONResponse({"detail": str(e), "code": True}, status_code=401)
    except auth.NotAway as e:
        raise HTTPException(401, str(e))
    except ValueError as e:
        if request.state.outside:
            anywhere.failed(username, request.client.host if request.client else "")
        raise HTTPException(401, str(e))
    return signed_in(request, token)


def signed_in(request, token):
    r = JSONResponse({"ok": True})
    r.set_cookie(auth.COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True, samesite="lax",
                 secure=request.url.scheme == "https")
    return r


@app.post("/api/logout")
def logout(request: Request):
    auth.logout(request.state.token)
    r = JSONResponse({"ok": True})
    r.delete_cookie(auth.COOKIE)
    return r


_small_jobs = threading.BoundedSemaphore(3)


def _small(p, width):
    """0.75.1: a smaller copy of a big picture, made once and kept in art/small. The picture itself if that doesn't work"""
    try:
        out = os.path.join(db.DATA, "art", "small", f"{os.path.basename(p)[:-4]}-{width}.jpg")
        if os.path.exists(out) and os.path.getmtime(out) >= os.path.getmtime(p):
            return out
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with _small_jobs:
            part = f"{out}.{secrets.token_hex(4)}"
            try:
                subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-y", "-threads", "2", "-i", p, "-vf", f"scale='min({width},iw)':-2:flags=lanczos", "-frames:v", "1", "-q:v", "3", "-f", "image2", part],
                               check=True, timeout=20, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                os.replace(part, out)
            finally:
                if os.path.exists(part):
                    os.remove(part)
        return out
    except (OSError, subprocess.SubprocessError):
        return p


def _set_art(name):
    return os.path.join(db.DATA, "art", library.set_art(name))


@app.get("/api/boxset")
def boxset(name: str, request: Request):
    """The picture of a box set, for anyone with one of its films in their library."""
    with db.conn() as c:
        ids = {r["id"] for r in c.execute("""SELECT t.id FROM titles t WHERE t.kind='film' AND t.collection=?
               AND EXISTS(SELECT 1 FROM files WHERE title_id=t.id AND root IN (SELECT value FROM json_each(?)))""", (name, json.dumps(request.state.acct["libs"])))}
        ids -= _hidden(c, request)
    if not ids or not os.path.exists(p := _set_art(name)):
        raise HTTPException(404)
    return FileResponse(_small(p, 400), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400, stale-while-revalidate=1209600"})


@app.get("/api/library")
def lib(request: Request):
    """Everything the browse pages need, in one go."""
    roots = json.dumps(request.state.acct["libs"])
    with db.conn() as c:
        titles = [dict(r) | {"genres": json.loads(r["genres"])} for r in c.execute(
            """SELECT t.id, t.key, t.kind, t.title, t.year, t.genres, t.rating, t.added, t.collection, MAX(f.uhd) uhd, MIN(f.uhd) only_uhd,
               MAX(' ' || replace(replace(f.label, '·', ' '), '-', ' ') || ' ' LIKE '% DV %' OR f.label LIKE '%DoVi%') dv, MAX(f.label LIKE '%HDR%') hdr, MAX(f.mtime) newest, MAX(f.root='sports') sport
               FROM titles t JOIN files f ON f.title_id=t.id AND f.root IN (SELECT value FROM json_each(?))
               GROUP BY t.id ORDER BY t.title COLLATE NOCASE""", (roots,))]
        prog = [dict(r) for r in c.execute("""SELECT * FROM progress WHERE username=?
                ORDER BY updated DESC, CASE WHEN done THEN -(season * 10000 + ep) ELSE ep END""", (request.state.user,))]
        soon = [dict(r) | {"genres": json.loads(r["genres"]), "poster": f"/api/art/{r['id']}/poster"} for r in c.execute(
            """SELECT t.id, t.kind, t.title, t.year, t.overview, t.genres, t.cert, t.runtime, t.cinema, t.home, f.id file, MAX(f.size) size
               FROM titles t JOIN files f ON f.title_id=t.id AND f.root IN (SELECT 'soon:' || value FROM json_each(?))
               WHERE NOT EXISTS(SELECT 1 FROM files x WHERE x.title_id=t.id AND x.root IN (SELECT value FROM json_each(?)))
               GROUP BY t.id ORDER BY COALESCE(t.home, t.cinema, '9'), t.title COLLATE NOCASE""", (roots, roots))]
        hide = _hidden(c, request)
        if hide:
            titles = [t for t in titles if t["id"] not in hide]
            soon = [t for t in soon if t["id"] not in hide]
        by_key = {t["key"]: t for t in titles}
        done_films = {p["key"] for p in prog if p["done"] and p["key"].startswith("film:")}
        off = {r["key"]: r["at"] for r in c.execute("SELECT key, at FROM cont_off WHERE username=?", (request.state.user,))}
        cont, seen = [], set()
        for p in prog:
            t = by_key.get(p["key"])
            if not t or p["key"] in seen:
                continue
            seen.add(p["key"])                      # only the latest thing watched in each show
            if p["updated"] <= off.get(p["key"], 0):
                continue
            s, e, pos, dur = p["season"], p["ep"], p["pos"], p["dur"]
            if p["done"]:
                if t["kind"] == "film":
                    continue
                n = c.execute("""SELECT season, ep FROM files WHERE title_id=? AND season>0 AND (season, ep)>(?,?)
                                 AND NOT (season=? AND ep_end<=?) AND root IN (SELECT value FROM json_each(?))
                                 ORDER BY season, ep LIMIT 1""", (t["id"], s, e, s, e, roots)).fetchone()
                if not n:
                    continue
                s, e, pos, dur = n["season"], n["ep"], 0, 0
            cont.append({"id": t["id"], "season": s, "ep": e, "pos": pos, "dur": dur})
        ids = by_key | {r["key"]: r for r in c.execute("SELECT id, key FROM titles WHERE id IN (SELECT value FROM json_each(?))", (json.dumps([x["id"] for x in soon]),))}
        keys = [r["key"] for r in c.execute("SELECT key FROM watchlist WHERE username=? ORDER BY added DESC, rowid DESC", (request.state.user,))]
        saved = [ids[k]["id"] for k in keys if k in ids]
        found = {} if request.state.acct.get("maxage") is not None else discover.items()
        more = [discover.card(found[k]) for k in keys if k not in ids and k in found]      # saved from Discover, not in the library yet
        n_profiles = c.execute("SELECT count(*) FROM users WHERE parent=?", (request.state.acct["home"],)).fetchone()[0]
        own_lists = _lists(c, request)
    mine = _own_posters()
    for t in titles:
        k = t.pop("key")
        t["watched"] = k in done_films
        t["poster"] = f"/api/art/{t['id']}/poster" + (f"?v={mine[k]}" if k in mine else "")
    sets = sorted(n for n in {t["collection"] for t in titles if t["kind"] == "film" and t["collection"]} if os.path.exists(_set_art(n)))
    return {"titles": titles, "sets": sets, "soon": soon, "continue": cont[:20], "watchlist": saved, "watchlist_more": more, "lists": own_lists, "menu": _menu(request.state.user), "languages": request.state.acct["languages"], "language_choices": [[k, v[0]] for k, v in auth.LANGS.items()],
            "scan": library.state if request.state.role == "admin" else {"running": library.state["running"]}, "user": request.state.user, "picture": auth.picture_mark(auth.picture(request.state.user)),
            "names": {k: v["name"] for k, v in settings.get("libs").items()}, "role": request.state.role, "version": VERSION, "url": settings.get("network")["url"] or URL, "most": highest(request),
            "asks": request.state.role == "admin" and not arrs.host_jobs(), "rate": media.RATES[settings.get("encode")["rate"]], "never": bool(settings.get("encode")["never"]),
            "live": request.state.acct["live"] and bool(live.playlist_url()),
            "record": request.state.acct["record"] and recorder.enabled(),
            "recs": request.state.acct["record"] and (recorder.enabled() or recorder.has_any(request.state.user, request.state.role == "admin")),      # 0.61: may be watched without live TV
            "plex": request.state.acct["maxage"] is None and plex.available(),         # 0.70.2
            "trip": not request.state.outside and pack.why_not() is None,          # 0.70
            "leagues": request.state.acct["live"] and bool(live.playlist_url()) and bool(mysports.leagues()),
            "profile": {"name": request.state.acct["profile"], "limit": request.state.acct.get("maxage"), "main": request.state.user.lower() == request.state.acct["home"].lower(),
                        "others": n_profiles}}


def _file(c, fid, request):
    if fid < 0:                 # a recording
        r = recorder.as_file(c, -fid, request.state.user, request.state.role == "admin")
        if not r:
            raise HTTPException(404, "That recording is no longer there.")
        return r
    f = c.execute("SELECT f.*, t.key, t.title, t.kind, t.cert FROM files f JOIN titles t ON t.id=f.title_id WHERE f.id=?", (fid,)).fetchone()
    if not f or f["root"].split(":")[-1] not in request.state.acct["libs"] or not _age_ok(request, f["cert"]):        # the same answer either way
        raise HTTPException(404, "That file is no longer in the library.")
    if ":" in f["root"]:             # a trailer or another extra
        return dict(f) | {"key": "trailer:" + f["key"], "title": f"{f['title']} ({f['label'].lower()})", "kind": "trailer"}
    return dict(f)


@app.get("/api/title/{tid}")
def title(tid: int, request: Request):
    with db.conn() as c:
        t = c.execute("SELECT * FROM titles WHERE id=?", (tid,)).fetchone()
        files = [f for f in c.execute("SELECT * FROM files WHERE title_id=? ORDER BY season, ep, uhd, size DESC", (tid,))
                 if f["root"] in request.state.acct["libs"]]
        if not t or not files or not _age_ok(request, t["cert"]):
            raise HTTPException(404, "Not in the library.")
        hide = _hidden(c, request)
        prog = {(r["season"], r["ep"]): r for r in c.execute("SELECT * FROM progress WHERE username=? AND key=?", (request.state.user, t["key"]))}
        meta = {(r["season"], r["ep"]): r for r in c.execute("SELECT * FROM episodes WHERE key=?", (t["key"],))}
        libs = json.dumps(request.state.acct["libs"])
        extras = {r["label"]: r["id"] for r in c.execute("""SELECT id, label FROM files WHERE title_id=? AND size>50000
                  AND root IN (SELECT 'extra:' || value FROM json_each(?)) ORDER BY label<>'Trailer' DESC, label DESC, size""", (tid, libs))}
        cast = [dict(r) for r in c.execute("SELECT name, role, photo FROM people_in WHERE key=? ORDER BY ord", (t["key"],))]
        d = c.execute("SELECT * FROM details WHERE key=?", (t["key"],)).fetchone()
        like = json.loads(d["similar"]) if d else []
        have = {r["key"]: r["id"] for r in c.execute("""SELECT key, id FROM titles WHERE key IN (SELECT value FROM json_each(?)) AND id<>? AND EXISTS(
                SELECT 1 FROM files WHERE title_id=titles.id AND root IN (SELECT value FROM json_each(?)))""", (json.dumps(like), tid, libs))}
        pids, crew = peoplepages.crew(c, t["key"])
        for p in cast:
            p["pid"] = pids.get(p["name"].lower())
    more = {"cast": cast, "crew": crew, "extras": [{"id": i, "name": n} for n, i in reversed(extras.items())], "similar": [have[k] for k in like if k in have and have[k] not in hide][:16],
            "directors": json.loads(d["directors"]) if d else [], "reviews": json.loads(d["reviews"]) if d else [], "latest": json.loads(d["latest"]) if d else [],
            "scores": json.loads(d["scores"]) if d else {}}
    with db.conn() as c:
        more["own_reviews"] = [dict(r) | {"mine": r["by"].lower() == request.state.user.lower()} for r in c.execute(
            "SELECT username AS by, stars, text, at FROM own_reviews WHERE key=? ORDER BY username=? COLLATE NOCASE DESC, at DESC", (t["key"], request.state.user))]
    items = {}
    for f in files:
        k = (f["season"] or 0, f["ep"] or 0)
        if k not in items:
            p, m = prog.get(k), meta.get(k)
            items[k] = {"season": k[0], "ep": k[1], "ep_end": f["ep_end"], "title": (m and m["title"]) or f["ep_title"],
                        "overview": m["overview"] if m else "", "files": [],
                        "pos": p["pos"] if p else 0, "dur": p["dur"] if p else 0, "done": bool(p and p["done"])}
            if t["kind"] == "show" and os.path.exists(os.path.join(db.DATA, "art", library.art_name(t["key"], f"e{k[0]}x{k[1]}"))):
                items[k]["still"] = f"/api/art/{tid}/e{k[0]}x{k[1]}"
        items[k]["files"].append({"id": f["id"], "label": f["label"], "uhd": f["uhd"], "size": f["size"]})
    out = {k: t[k] for k in ("id", "kind", "title", "year", "overview", "rating", "cert", "runtime")}
    if t["kind"] == "show" and _can_ask(request, "show") and discfill.on() and asks.conns("show"):          # 0.76: other seasons of it
        with db.conn() as c:
            n = c.execute("SELECT tmdb FROM credited WHERE key=? AND tmdb>0", (t["key"],)).fetchone()
        out["ref"] = f"t{n['tmdb']}" if n else None
    if request.state.role == "admin" and not request.state.acct["tv"]:          # the seasonal rows it's in, to change by hand
        with db.conn() as c:
            out["seasons"] = seasonal.of_title(c, t)
    if t["kind"] == "show":
        seasons = {}
        for i in items.values():
            s = seasons.setdefault(i["season"], {"season": i["season"], "eps": 0, "watched": 0})
            s["eps"] += 1
            s["watched"] += i["done"]
        for s in seasons.values():
            own = os.path.exists(os.path.join(db.DATA, "art", library.art_name(t["key"], f"s{s['season']}")))
            s["poster"] = f"/api/art/{tid}/s{s['season']}" if own else f"/api/art/{tid}/poster"
        more["season_cards"] = sorted(seasons.values(), key=lambda s: s["season"] or 10 ** 6)
        soon = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(time.time() - 3 * 3600))
        nxt = next((u for u in discover.upcoming() if u[0] == t["key"] and u[4] >= soon), None)
        more["next"] = {"season": nxt[1], "ep": nxt[2], "title": nxt[3], "at": nxt[4]} if nxt else None
    ver = _own_posters().get(t["key"])
    return out | more | {"genres": json.loads(t["genres"]), "items": list(items.values()), "poster": f"/api/art/{tid}/poster" + (f"?v={ver}" if ver else ""),
                         "fanart": f"/api/art/{tid}/fanart", "own_poster": bool(ver),
                         "logo": f"/api/art/{tid}/logo" if os.path.exists(os.path.join(db.DATA, "art", library.art_name(t["key"], "logo")[:-4] + ".png")) else None}


@app.get("/api/person")
def person_page(request: Request, name: str = "", pid: int = 0, title: int = 0):
    """Someone who made something in this person's libraries. With only a name (the Apple TV app) it's the library's own list;
    pid, or the title they were picked from, brings everything they've made (0.70)."""
    child, poke = request.state.acct.get("maxage") is not None, False
    with db.conn() as c:
        hide, on = _hidden(c, request), peoplepages.ready()
        t = _title(c, title, request) if title else None
        if not pid and t:
            pid = peoplepages.find(c, name, t["key"]) or 0
            if not pid and on and not peoplepages.done_title(c, t["key"]) and peoplepages.want(c, "c:" + t["key"]):
                people_wait, poke = True, True
            else:
                people_wait = False
        else:
            people_wait = False
        if pid and peoplepages.known(c, pid):
            d = peoplepages.page(c, pid, request.state.acct["libs"], hide, child)
            if not d["fresh"] and on and peoplepages.want(c, f"p:{pid}"):
                poke = people_wait = True
            if not d["titles"] and (child or not d["known"] and not people_wait):
                raise HTTPException(404, "Nothing with that person in your library.")
            asked = {r["key"]: r["state"] for r in c.execute("SELECT key, state FROM requests")} if _may_request(request) else {}
            for m in d["missing"]:
                k, _ = peoplepages.title_key(c, m["t"], m["id"])
                m["asked"] = asked.get(k) not in (None, "failed")
            d["state"] = "wait" if people_wait and not d["known"] else "ready" if d["known"] else "off"
        else:
            rows = [dict(r) for r in c.execute("""SELECT t.id, p.name, p.role, p.photo FROM people_in p JOIN titles t ON t.key=p.key WHERE p.name=? AND EXISTS(
                    SELECT 1 FROM files WHERE title_id=t.id AND root IN (SELECT value FROM json_each(?))) GROUP BY t.id ORDER BY t.year DESC""",
                                                (name, json.dumps(request.state.acct["libs"])))]
            rows = [r for r in rows if r["id"] not in hide]
            if not rows and not people_wait:
                raise HTTPException(404, "Nothing with that person in your library.")
            d = {"name": rows[0]["name"] if rows else name, "photo": next((r["photo"] for r in rows if r["photo"]), ""), "titles": [{"id": r["id"], "role": r["role"]} for r in rows],
                 "state": "wait" if people_wait else "off"}
    if poke:
        peoplepages.poke()
    return d


def _may_request(request):
    return _ask_level(request) != "no"


def _ask_level(request):
    return petitions.level(request.state.acct, request.state.role, request.state.outside)


def _can_ask(request, kind):
    return _may_request(request) and (asks.can(kind) if arrs.host_jobs() else bool(petitions.libs(kind, request.state.acct, request.state.role)))


def _missing(c, request, pid, t, ident):
    grown_up(request)
    i = peoplepages.missing_title(c, pid, t, ident) if t in ("m", "t") and peoplepages.known(c, pid) else None
    if not i:
        raise HTTPException(404, "That isn't in their list any more.")
    return i


@app.get("/api/person/{pid}/title/{t}/{ident}")
def person_title(pid: int, t: str, ident: int, request: Request):
    """Something they made that isn't in the library: what it is, and whether it can be requested"""
    poke = False
    with db.conn() as c:
        i, may = _missing(c, request, pid, t, ident), _may_request(request)
        key, _ = peoplepages.title_key(c, t, ident)
        own = not arrs.host_jobs()                       # 0.76: it's asked for on its Discover page, where the quality and seasons are picked
        wait = not own and not key and may and peoplepages.ready() and peoplepages.want(c, f"s:{ident}")
        poke = wait
        r = c.execute("SELECT state, note FROM requests WHERE key=?", (key,)).fetchone() if key and may else None
        here = c.execute("""SELECT t.id FROM titles t LEFT JOIN credited x ON x.key=t.key WHERE (t.key=? OR x.tmdb=? AND t.kind=?) AND EXISTS(SELECT 1 FROM files WHERE title_id=t.id AND root IN
                         (SELECT value FROM json_each(?)))""", (key or "", ident, "film" if t == "m" else "show", json.dumps(request.state.acct["libs"]))).fetchone()
    if poke:
        peoplepages.poke()
    return {"own": own and discfill.on(), "t": t, "id": ident, "title": i["title"], "kind": "film" if t == "m" else "show", "year": i["year"], "date": i["date"], "overview": i["about"], "rating": i["rating"], "poster": i["poster"],
            "genres": peoplepages.genres(i["genres"]), "role": i["role"], "jobs": i["jobs"], "here": here["id"] if here else None, "may_request": may, "wait": wait, "key": key,
            "request": {"state": r["state"], "said": discover.STATES[r["state"]], "note": r["note"]} if r else None}


@app.post("/api/person/{pid}/title/{t}/{ident}/request")
def person_request(pid: int, t: str, ident: int, request: Request):
    """The same way as Discover's Request button: admins only, and only at home. The title comes from the saved list, not from the browser."""
    admin(request)
    if not arrs.host_jobs():
        raise HTTPException(409, "Open it in Discover to request it.")
    with db.conn() as c:
        i = _missing(c, request, pid, t, ident)
        key, tvdb = peoplepages.title_key(c, t, ident)
        if not key:
            raise HTTPException(503, "This series is still being looked up. Try again in a few seconds.")
        r = discover.request(c, request.state.user, {"key": key, "kind": "film" if t == "m" else "show", "tmdb": ident, "tvdb": tvdb, "title": i["title"]})
        downloads.want(c, request.state.user, key, i["title"])
    return {"state": r["state"], "said": discover.STATES[r["state"]]}


# ---------- 0.70: Pack for a trip (at home only: the files are big, and the way out is the broadband's upload) ----------
def _pack_subs(f, p, langs):
    """The text subtitles to put in a packed file, already moved to the timing people set: (WebVTT, language, on at the start)"""
    subs = _text_subs(f, p)
    lang = langs.get("sublang", "eng")
    audio = media.pick_audio(p["audio"], None, langs.get("audio") if langs.get("audio") != "file" else "")
    on = media.pick_subs(subs, audio["lang"] if audio else "", langs.get("subs", "off"), lang)
    pick = on or media.pick_subs(subs, "", "always", lang)
    r = None
    for _ in range(300 if pick else 0):
        try:
            r = _subs(f, pick, 0)
            if r.status_code != 202:
                break
        except HTTPException as e:
            if e.status_code != 503:            # 503: another video's are being read out
                break
        if _stop.is_set():
            break
        time.sleep(1)                       # they're being read out of the video
    return (r.body.decode(), lang, bool(on)) if r is not None and r.status_code == 200 and b"-->" in r.body else None


pack.SUBTITLES = _pack_subs


def _trip(request, asking=False):
    if why := pack.why_not():
        raise HTTPException(409, why)
    if asking and request.state.acct.get("maxage") is not None and screen.state(request.state.user)["limited"]:       # packed films can't count towards screen time
        raise HTTPException(403, "This profile has screen time set. Ask a grown-up to pack for you.")


def _trip_files(c, request, tid):
    """[(title, [files], season, ep)] of what's left to watch in one title, in order: a film, or a show from where they'd got to"""
    t = _title(c, tid, request)
    if not t:
        return []
    rows = [dict(r) for r in c.execute("SELECT f.*, t.key, t.title, t.kind, t.year FROM files f JOIN titles t ON t.id=f.title_id WHERE t.id=? AND f.root IN (SELECT value FROM json_each(?)) ORDER BY season, ep",
                                        (tid, json.dumps(request.state.acct["libs"])))]
    mine = {r["path"] for r in c.execute("SELECT path FROM packed WHERE username=? AND key=? AND state<>'failed'", (request.state.user, t["key"]))}
    if not rows:
        return []
    if rows[0]["kind"] == "film":
        return [] if any(r["path"] in mine for r in rows) else [rows]
    prog = {(r["season"], r["ep"]): r for r in c.execute("SELECT * FROM progress WHERE username=? AND key=?", (request.state.user, t["key"]))}
    eps = {}
    for r in rows:
        if r["season"]:                                # not the specials
            eps.setdefault((r["season"], r["ep"]), []).append(r)
    order = sorted(eps)
    seen = lambda k: all((x := prog.get((k[0], e))) and x["done"] for e in range(k[1], max(k[1], eps[k][0]["ep_end"] or 0) + 1))
    last = max((prog[k]["updated"], k) for k in prog)[1] if prog else None                  # carry on from the last one they watched
    after = [k for k in order if not last or k >= last or (eps[k][0]["ep_end"] or 0) >= last[1] and k[0] == last[0]]
    left = [k for k in after if not seen(k)] or [k for k in order if not seen(k)]
    return [eps[k] for k in left if not any(r["path"] in mine for r in eps[k])]


def _trip_words(f):
    if f["season"] is None:
        return f["title"]
    return f"{f['title']} S{f['season']} E{f['ep']}" + (f"–{f['ep_end']}" if (f["ep_end"] or 0) > f["ep"] else "")


@app.get("/api/trip")
def trip(request: Request):
    """What this person has packed, how it's getting on, and how much more fits"""
    with db.conn() as c:
        rows = pack.listing(c, request.state.user)
        ids = {r["key"]: r["id"] for r in c.execute("SELECT id, key FROM titles")}
        why = pack.why_not()
        return {"items": [r | {"title_id": ids.get(r.pop("key"))} for r in rows], "why": why, "room": 0 if why else pack.room(c, request.state.user), "qualities": pack.qualities(), "keep": settings.get("pack", c)["keep"]}


@app.post("/api/trip/plan")
def trip_plan(request: Request, titles: list[int] = Body(max_length=20), hours: float = Body(ge=0.5, le=48), quality: str = Body()):
    """The next unwatched of each, in turn, until there's enough to fill the hours. Nothing is made yet."""
    _trip(request, True)
    if quality not in pack.qualities():
        raise HTTPException(400, "Pick a size from the list.")
    with db.conn() as c:
        lines = [q for q in (_trip_files(c, request, t) for t in dict.fromkeys(titles)) if q]
        free = pack.room(c, request.state.user)
    out, secs, skipped, tries = [], 0, [], 0
    while lines and secs < hours * 3600 and len(out) < pack.MOST and tries < pack.MOST * 2:
        for q in list(lines):
            if not q:
                lines.remove(q)
                continue
            if secs >= hours * 3600 and len(out) >= len(set(titles)):         # everything picked gets a turn
                break
            f, tries = pack.best(q.pop(0)), tries + 1
            try:
                p = media.probe(f)
                est = pack.plan(p, f["size"], quality)[3]
            except (media.CantPlay, subprocess.TimeoutExpired) as e:
                skipped.append({"title": _trip_words(f), "why": str(e) if isinstance(e, media.CantPlay) else "The file took too long to read."})
                continue
            out.append({"file": f["id"], "title": _trip_words(f), "name": f["ep_title"] if f["season"] is not None else str(f["year"] or ""), "dur": p["duration"], "size": est})
            secs += p["duration"]
    return {"items": out, "skipped": skipped, "secs": secs, "size": sum(x["size"] for x in out), "room": free}


@app.post("/api/trip")
def trip_add(request: Request, files: list[int] = Body(max_length=pack.MOST), quality: str = Body()):
    _trip(request, True)
    if quality not in pack.qualities():
        raise HTTPException(400, "Pick a size from the list.")
    rows = []
    with db.conn() as c:
        found = [_file(c, i, request) for i in dict.fromkeys(files) if i > 0]
    for f in found:
        if f["kind"] == "trailer":
            raise HTTPException(400, "Only films and episodes can be packed.")
        try:
            rows.append((f, _trip_words(f), pack.plan(media.probe(f), f["size"], quality)[3]))
        except media.CantPlay as e:
            raise HTTPException(400, f"{_trip_words(f)}: {e}")
    with db.conn() as c:
        n = _try(pack.add, c, request.state.user, request.state.acct["languages"], rows, quality)
    pack.wake()
    return {"added": n}


def _packed(c, request, pid):
    r = c.execute("SELECT * FROM packed WHERE id=? AND username=?", (pid, request.state.user)).fetchone()
    t = r and c.execute("SELECT id FROM titles WHERE key=?", (r["key"],)).fetchone()
    if not r or not t or not _title(c, t["id"], request):         # the age limit and libraries count now, not when it was packed
        raise HTTPException(404, "That isn't packed any more.")
    return r


@app.get("/api/trip/{pid}/file")
def trip_file(pid: int, request: Request):
    with db.conn() as c:
        r = _packed(c, request, pid)
    if r["state"] != "ready" or not os.path.isfile(pack.file(pid)):
        raise HTTPException(404, "That one isn't ready yet.")
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", r["title"].replace("–", "-")).strip() or "Tellynest"
    return FileResponse(pack.file(pid), media_type="video/mp4", filename=f"{name}.mp4", headers={"Cache-Control": "private, no-store"})


@app.post("/api/trip/{pid}/watched")
def trip_watched(pid: int, request: Request):
    """Watched on the trip: ticked off in the library, and the packed copy goes"""
    with db.conn() as c:
        r = _packed(c, request, pid)
        for ep in range(r["ep"] or 0, max(r["ep"] or 0, r["ep_end"] or 0) + 1):
            c.execute("INSERT OR REPLACE INTO progress VALUES(?,?,?,?,0,1,1,?)", (request.state.user, r["key"], r["season"] or 0, ep, int(time.time())))
        if r["key"].startswith("film:"):
            _seen(c, request, r["key"])
        pack.remove(c, request.state.user, pid)
    pack.drop_file(pid)
    return {"ok": True}


@app.post("/api/trip/{pid}/remove")
def trip_remove(pid: int, request: Request):
    with db.conn() as c:
        if not pack.remove(c, request.state.user, pid):
            raise HTTPException(404, "That isn't packed any more.")
    pack.drop_file(pid)
    return {"ok": True}


@app.get("/api/settings/tmdb")
def tmdb_get(request: Request):
    admin(request)
    with db.conn() as c:
        return peoplepages.status(c) | {"info": titleinfo.status()}


@app.post("/api/settings/tmdb")
def tmdb_save(request: Request, key: str = Body("", embed=True, max_length=400)):
    admin(request)
    try:
        said = peoplepages.save_key(key)
        titleinfo.poke()
        discfill.poke()
        return {"said": said}
    except PermissionError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


def _title(c, tid, request, soon=False):
    roots = request.state.acct["libs"]
    t = c.execute("SELECT key, cert FROM titles WHERE id=? AND EXISTS(SELECT 1 FROM files WHERE title_id=titles.id AND root IN (SELECT value FROM json_each(?)))",
                  (tid, json.dumps(roots + ["soon:" + r for r in roots] if soon else roots))).fetchone()
    return t if t and _age_ok(request, t["cert"]) else None


def _age_ok(request, cert):
    a = request.state.acct
    return auth.age_ok(cert, a.get("maxage"), a.get("unrated", True))


def _hidden(c, request):
    """Titles above this profile's age limit: left out of everything it sees, and refused if asked for"""
    if request.state.acct.get("maxage") is None:
        return set()
    return {r["id"] for r in c.execute("SELECT id, cert FROM titles") if not _age_ok(request, r["cert"])}


def grown_up(request):
    """Discover, the Calendar and requests show things without an age rating, so a profile with an age limit doesn't get them"""
    if request.state.acct.get("maxage") is not None:
        raise HTTPException(403, "That isn't on this profile.")


def main_profile(request):
    """Things that belong to the account: only from its own profile"""
    if request.state.user.lower() != request.state.acct.get("home", request.state.user).lower():
        raise HTTPException(403, "Switch to the account's own profile to do that.")


# Posters an admin chose by hand. They live apart from the copied ones, so the nightly job never overwrites them.
def _own_poster(key):
    return os.path.join(db.DATA, "art", "custom", library.art_name(key, "poster"))


def _own_posters():
    """key: when it was chosen, for every hand-picked poster (the time makes browsers fetch the new one)."""
    d = os.path.join(db.DATA, "art", "custom")
    try:
        names = {e.name: int(e.stat().st_mtime) for e in os.scandir(d) if e.name.endswith("-poster.jpg")}
    except OSError:
        return {}
    if not names:
        return {}
    with db.conn() as c:
        return {r["key"]: names[n] for r in c.execute("SELECT key FROM titles") if (n := library.art_name(r["key"], "poster")) in names}


def _jpeg(picture):
    """A small JPEG a browser made, or a 400"""
    try:
        raw = base64.b64decode(picture, validate=True)
    except ValueError:
        raw = b""
    if not raw.startswith(b"\xff\xd8\xff") or len(raw) > 1_000_000:
        raise HTTPException(400, "That picture can't be used. Try another one.")
    return raw


@app.post("/api/art/{tid}/poster")
def own_poster(tid: int, request: Request, picture: str = Body(embed=True, max_length=1_400_000)):
    """Admins: a poster of their own choosing, or "" to go back to the original."""
    admin(request)
    with db.conn() as c:
        t = _title(c, tid, request, soon=True)
    if not t:
        raise HTTPException(404, "Not in the library.")
    p = _own_poster(t["key"])
    if not picture:
        if os.path.exists(p):
            os.remove(p)
        return {"ok": True}
    raw = _jpeg(picture)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".part", "wb") as f:
        f.write(raw)
    os.replace(p + ".part", p)
    return {"ok": True}


@app.get("/api/art/{tid}/{what}")
def art(tid: int, what: str, request: Request, small: bool = False):
    if what == "logo":
        with db.conn() as c:
            t = _title(c, tid, request, soon=True)
        p = t and os.path.join(db.DATA, "art", library.art_name(t["key"], "logo")[:-4] + ".png")
        if not p or not os.path.exists(p):
            raise HTTPException(404)
        return FileResponse(p, media_type="image/png", headers={"Cache-Control": "private, max-age=86400, stale-while-revalidate=1209600"})
    if what not in ("poster", "fanart", "wide") and not re.fullmatch(r"s\d{1,4}|e\d{1,4}x\d{1,4}", what):          # s1, s2: a season's own poster
        raise HTTPException(404)
    with db.conn() as c:
        t = _title(c, tid, request, soon=True)
    p = t and os.path.join(db.DATA, "art", library.art_name(t["key"], what))
    if t and what == "poster" and os.path.exists(own := _own_poster(t["key"])):
        p = own
    if t and what == "wide" and not os.path.exists(p):          # 0.76: only a server job makes the wide ones (Continue watching, episodes); the backdrop will do
        p = os.path.join(db.DATA, "art", library.art_name(t["key"], "fanart"))
        if os.path.exists(p):
            p = _small(p, 1600)
    if not p or not os.path.exists(p):
        raise HTTPException(404)
    if small and what == "fanart":            # the website's backdrops: a 4K picture is several MB
        p = _small(p, 1600)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400, stale-while-revalidate=1209600"})


def admin(request):
    if request.state.role != "admin" or request.state.acct["tv"]:
        raise HTTPException(403, "Only an admin can do this.")


@app.post("/api/scan")
def scan(request: Request):
    admin(request)
    threading.Thread(target=library.scan, daemon=True).start()
    return {"ok": True}


def _best_copy(f, p, quality, caps, track, asked, lang, request):
    """(file, facts, quality, sound track) to play. When a 4K file would have to be converted to 1080p and there's a 1080p copy of
    the same thing, that copy looks better and costs nothing. Throws CantPlay when neither will do."""
    most, use = highest(request), track["index"] if track else None
    try:
        mode, height, _ = media.decide(p, quality, caps, most)
        if mode == "copy" or height != 1080 or not f.get("uhd"):
            return f, p, quality, use
        no = None
    except media.CantPlay as e:
        if f["kind"] not in ("film", "show") or quality in ("720", "480"):
            raise
        no = e
    with db.conn() as c:
        others = [f | dict(r) for r in c.execute("SELECT * FROM files WHERE title_id=? AND season IS ? AND ep IS ? AND ep_end IS ? AND uhd=0 AND id<>?",
                                                 (f["title_id"], f["season"], f["ep"], f["ep_end"], f["id"]))]
    for o in others:
        if o["root"] not in request.state.acct["libs"] or not os.path.exists(o["path"]):
            continue
        try:
            q = media.probe(o)
            # another cut, or a speed-up for TV, would put the place and the subtitles out
            if abs(q["duration"] - p["duration"]) > 2 or media.decide(q, "best", caps, most)[0] != "copy" or media.pace(o, q) > 14000:
                continue
        except (media.CantPlay, subprocess.SubprocessError, ValueError, KeyError):
            continue
        want = media.language(track["lang"]) if track else ""
        a = media.pick_audio(q["audio"], None, want or lang)
        if asked and (not a or media.language(a["lang"]) != want or re.search("comment|descri", track["title"], re.I)):
            continue            # they chose a sound this copy doesn't have
        return o, q, "best", a["index"] if a else None
    if no:
        raise no
    return f, p, quality, use


def _when(f, name):
    try:
        return int(os.stat(os.path.join(os.path.dirname(f["path"]), name)).st_mtime)
    except OSError:
        return 0


def _text_subs(f, p0):
    """The subtitles that are text: files next to the video, then the ones inside it"""
    def known(lang):                # Film.en.forced.srt, and now and then Film.forced.en.srt
        return next((x for x in lang.split(".") if media.language(x)), lang.split(".")[0])
    subs = [{"id": f"f{i}", "name": lang, "lang": known(lang), "forced": "forced" in lang.lower().split("."), "deaf": bool({"sdh", "cc", "hi"} & set(lang.lower().split(".")[1:])),  "v": _when(f, n), "file": n, "ours": bool(bazarr.tag(f["path"], n))} for i, (n, lang) in enumerate(media.sidecars(f["path"]))]
    subs += [{"id": f"e{x['index']}", "lang": x["lang"], "forced": x["forced"] or "forced" in x["title"].lower(), "deaf": bool(re.search(r"\b(sdh|cc|hearing)\b", x["title"], re.I)),
              "name": " ".join(filter(None, [x["lang"], x["title"], "(forced)" if x["forced"] and "forced" not in x["title"].lower() else ""])) or "Subtitle"}
             for x in p0["subs"]]
    for x in subs:
        x["shift"] = _shift(f, x["id"])
    return subs


def _sub_help(request, f, subs):
    """0.69: what the player may offer for these subtitles, or None: not for kids' profiles, extras or recordings"""
    if f["id"] < 0 or f["kind"] == "trailer" or request.state.acct.get("maxage") is not None or not subfix.ready(f["root"]):
        return None
    with db.conn() as c:
        return subfix.offer(c, f, subs, request.state.acct["languages"]["sublang"])


@app.post("/api/play/{fid}")
def play(fid: int, request: Request, start: float = Body(0, ge=0), quality: str = Body("auto"), audio: int | None = Body(None),
         hevc: bool = Body(False), hevc10: bool = Body(False), hdr: bool | None = Body(None), dv: bool = Body(False), surround: bool = Body(False), replaces: str | None = Body(None), cast: bool = Body(False), airplay: bool = Body(False), burn: int | None = Body(None, ge=0, le=999), sound: str = Body("normal")):
    if why := screen.blocked(request.state.user):          # 0.52: screen time; 403, never 401, so nobody is signed out
        raise HTTPException(403, why)
    if not settings.get("audio")["surround"]:       # switched off in Settings > Audio: stereo everywhere
        surround = False
    never = bool(settings.get("encode")["never"])
    if never:                   # nothing may be converted: the original, and no subtitles drawn into it
        quality, burn = "best", None
    media.visitor.set(bool(request.state.outside))
    if cast and CAST_URL and not anywhere.on():         # it's sent to the outside address, even at home
        raise HTTPException(409, "Chromecast needs Anywhere Access, and it's switched off. The server's owner can switch it on in Settings.")
    if cast:                    # what every Chromecast can show: H.264 up to 1080p, no HDR, stereo
        hevc = hevc10 = dv = surround = False
        hdr = False
        request.state.cast = True
    with db.conn() as c:
        f = _file(c, fid, request)
    if not os.path.exists(f["path"]):
        raise HTTPException(404, "That file has moved. Rescan the library.")
    try:
        mine, p0 = f, media.probe(f)
        caps, lang = {"hevc": hevc, "hevc10": hevc10, "hdr": hdr is not False, "dv": dv, "surround": surround}, request.state.acct["languages"]["audio"]
        track = media.pick_audio(p0["audio"], audio, lang)
        media.chapters(mine, p0)                    # notes picture subtitles too, for files read before they were
        if burn is not None and burn not in {x["index"] for x in p0["pics"]}:
            burn = None
        if burn is None:
            f, p, quality, use = _best_copy(mine, p0, quality, caps, track, audio is not None, lang, request)
        else:                                       # the subtitle belongs to this file, so this file it is
            f, p, use = mine, p0, track["index"] if track else None
        s = media.start(request.state.user, f, p, quality, caps, use, start, replaces, request.state.acct["streams"], lang, highest(request), this_device(request), burn, sound)
        f = mine            # the place, the subtitles and the sound list all belong to the file that was asked for
        s.label = f["title"] + (f" S{f['season']} E{f['ep']}" if f["kind"] == "show" else "")
        g = dict(f)          # a recording has no title
        _played(request, s.label, g.get("title_id"), g.get("season"), g.get("ep"), False, s)
        if cast or airplay:         # AirPlay: the same video, at an address the Apple TV can fetch itself
            s.asked, s.cast = mine, secrets.token_urlsafe(24)
    except media.CantPlay as e:
        raise HTTPException(415, str(e))
    except media.Busy as e:
        raise HTTPException(503, str(e))
    subs = _text_subs(f, p0)
    want = request.state.acct["languages"]
    first = None if f["kind"] == "trailer" else media.pick_subs(subs, track["lang"] if track else "", want["subs"], want["sublang"])
    helped = _sub_help(request, f, subs)
    subs += [{"id": f"p{x['index']}", "lang": x["lang"], "forced": x["forced"], "deaf": False, "pic": True,
              "name": " ".join(filter(None, [x["lang"], x["title"], "(forced)" if x["forced"] else "", "(burned in)"]))} for x in p0.get("pics", []) if not never]
    if s.burn is not None:
        first = f"p{s.burn}"
    v = p["video"]
    sheets, intro, credits = previews.known(mine)
    parts = previews.film_parts(mine, p0["duration"], p0.get("chapters"))        # 0.75.6: Skip credits for films
    credits = credits or previews.last_part(parts, p0["duration"]) or previews.guess(mine, p0["duration"], p0.get("chapters"))        # 0.75.5: so the next episode is offered in time
    # a device that says whether it shows HDR gets the front page that names the kind of picture
    front = hdr is not None and s.mode == "copy" and v["codec"] == "hevc"
    kind = ("dv" if s.dv else {"pq": "hdr10", "hlg": "hlg"}.get(v.get("range"))) if s.mode == "copy" else None
    return {"sid": s.id, "url": f"/hls/{s.id}/{'master' if front else 'index'}.m3u8", "range": kind, "fps": v.get("fps") or 0, "width": v["w"] if s.mode == "copy" else 0, "offset": s.start, "sub": first,
            "size": media.size_of(v) if s.mode == "copy" else min(s.height, media.size_of(v)), "need": media.pace(mine, p0),
            "best": min(media.size_of(p0["video"]), highest(request) or 9999), "sound": media.sound_name(s.audio, s.surround, s.tone), "tone": s.tone,
            "previews": sheets, "intro": intro, "credits": credits, "credit_parts": parts, "chapters": media.chapters(mine, p0) if fid > 0 else [],
            "duration": p["duration"], "mode": s.mode,
            "engine": s.engine, "height": s.height, "audio": track["index"] if track else None, "subs": subs, "subhelp": helped,
            "audios": [{"index": a["index"], "name": " ".join(filter(None, [a["lang"], a["title"], f"{a['ch']} ch"]))} for a in p0["audio"]],
            "cast": cast_links(s, request) if cast else None, "airplay": airplay_link(s, request) if airplay else None}


def airplay_link(s, request):
    if CAST_URL and not anywhere.on():          # the Apple TV would be sent to an address that's switched off
        return None
    hevc = not s.live and s.mode == "copy" and s.p["video"]["codec"] == "hevc"
    return f"{cast_links(s, request)['url'][:-len('index.m3u8')]}{'master' if hevc or s.live and s.range else 'index'}.m3u8"


def cast_links(s, request):
    """Where the Chromecast finds this video. Only this one session: it stops working when the video stops."""
    base = f"{CAST_URL or str(request.base_url).rstrip('/')}/cast/{s.id}/{s.cast}"
    return {"url": f"{base}/index.m3u8", "subs": f"{base}/subs/", "poster": f"{base}/poster.jpg" if _cast_poster(s) else None}


def _cast_poster(s):
    with db.conn() as c:
        t = c.execute("SELECT key FROM titles WHERE id=?", (s.asked.get("title_id") or 0,)).fetchone()
    if not t:
        return None
    own = _own_poster(t["key"])
    p = own if os.path.exists(own) else os.path.join(db.DATA, "art", library.art_name(t["key"], "poster"))
    return p if os.path.exists(p) else None


def _cast_session(sid, key):
    s = media.sessions.get(sid)
    if not s or not getattr(s, "cast", None) or not secrets.compare_digest(s.cast, key):
        raise HTTPException(404)
    s.remote = True                 # a TV has it now: when it's paused, nothing asks for more for a while
    return s


@app.get("/api/play/{fid}/sheet/{n}")
def preview_sheet(fid: int, n: int, request: Request):
    with db.conn() as c:
        f = _file(c, fid, request)
    path = os.path.join(previews.folder(previews.name(f)), f"{n}.jpg") if fid > 0 else ""
    if not os.path.isfile(path):
        raise HTTPException(404, "There's no picture for that.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400, stale-while-revalidate=1209600"})


@app.get("/hls/{sid}/{name}")
def hls(sid: str, name: str, request: Request):
    return _hls(media.get(sid, request.state.user), name, request.state.acct["tv"])


@app.get("/cast/{sid}/{key}/{name}")
def cast_hls(sid: str, key: str, name: str):
    s = _cast_session(sid, key)
    if name == "poster.jpg":
        if not (p := _cast_poster(s)):
            raise HTTPException(404)
        return FileResponse(p, media_type="image/jpeg")
    return _hls(s, name, True)


@app.get("/cast/{sid}/{key}/subs/{sub}.vtt")
def cast_subs(sid: str, key: str, sub: str, offset: float = 0, shift: float | None = None):
    s = _cast_session(sid, key)
    s.touched = time.time()
    return _subs(s.asked, sub, offset, shift)


def _hls(s, name, steady):
    """steady: a TV or Chromecast, which wants the longest piece of a copied picture to stay the same"""
    m = re.fullmatch(r"(?:index|master)\.m3u8|init\.mp4|s(\d{5})\.m4s", name)
    if not s or not m:
        raise HTTPException(404)
    s.touched = time.time()
    path = os.path.join(s.dir, name)
    if m[1]:
        s.want = int(m[1])
        s.fed = time.time()             # 0.52: being watched, for screen time
    try:
        if name == "master.m3u8":
            if s.live and getattr(s, "range", ""):
                return Response(live.master(s), media_type="application/vnd.apple.mpegurl", headers={"Cache-Control": "no-store"})
            if s.live or s.mode != "copy" or s.p["video"]["codec"] != "hevc":
                raise HTTPException(404)
            return Response(media.master(s), media_type="application/vnd.apple.mpegurl", headers={"Cache-Control": "no-store"})
        if name == "index.m3u8":
            def read():
                with open(path) as f:
                    return f.read()
            text = read()
            if steady and s.mode == "copy":
                # Apple TV wants one longest-piece value that never changes, but in a copied picture it can grow. Say 20
                # from the start, with plenty listed the first time, because it also sets how often the list is read again.
                end = time.time() + 5
                while text.count("#EXTINF") < 12 and "ENDLIST" not in text and time.time() < end:
                    time.sleep(0.1)
                    text = read()
                text = re.sub(r"(TARGETDURATION:)(\d+)", lambda m: m[1] + str(max(20, int(m[2]))), text)
            if steady and not s.live and not s.remote and "ENDLIST" not in text:
                # 0.75.8: the server converts well ahead and then rests. An Apple TV that reads the same list for about 40 seconds
                # stops asking for pieces and freezes, so it's shown a few past the last one it fetched: the list grows as it watches.
                s.shown = max(s.shown, s.want + 7, 12)          # never shorter than before
                parts = text.split("#EXTINF")
                text = "#EXTINF".join(parts[:s.shown + 1])
            if not s.live:              # films start at the beginning, not at the newest part
                text = text.replace("#EXTM3U\n", "#EXTM3U\n#EXT-X-START:TIME-OFFSET=0,PRECISE=YES\n", 1)
            return Response(text, media_type="application/vnd.apple.mpegurl", headers={"Cache-Control": "no-store"})
        with open(path, "rb") as f:
            return Response(f.read(), media_type="video/mp4", headers={"Cache-Control": "no-store"})
    except FileNotFoundError:
        raise HTTPException(404)


def live_allowed(request):
    if not request.state.acct["live"]:
        raise HTTPException(403, "Your account doesn't include Live TV.")


@app.get("/api/live")
def live_list(request: Request, list: int | None = None):
    live_allowed(request)
    return live.channels(request.state.user, list)


# ---------- 0.77: Check my connection ----------
@app.get("/api/speed")
async def speed_piece(mb: int = Query(1, ge=1, le=speed.MOST)):
    """A piece to time, for this device's own test"""
    if speed._busy["n"] >= 3:
        raise HTTPException(429, "Other devices are testing. Try again in a few seconds.")

    async def send():
        speed._busy["n"] += 1
        try:
            async for b in speed.piece(mb):
                yield b
        finally:
            speed._busy["n"] -= 1
    return StreamingResponse(send(), media_type="application/octet-stream", headers={"Content-Length": str(mb << 20), "Cache-Control": "no-store, no-transform"})


def _may_test(request):
    """An admin, on their Apple TV as well: it only looks, and changes nothing"""
    live_allowed(request)
    if request.state.role != "admin" or request.state.acct.get("maxage") is not None:
        raise HTTPException(403, "Only an admin can do this.")


@app.get("/api/speed/live")
def speed_live(request: Request):
    _may_test(request)
    return speed.now()


@app.post("/api/speed/live")
def speed_live_start(request: Request, channel: int = Body(embed=True)):
    _may_test(request)
    return _try(speed.start, channel)


@app.get("/api/live/search")
def live_search(request: Request, q: str = ""):
    """0.56: search every IPTV channel (guide + channel names) from the Sports page. Admins see switched-off channels too."""
    live_allowed(request)
    if chansearch.too_soon(request.state.user):
        raise HTTPException(429, "One search a second, please.")
    try:
        return chansearch.search(q, request.state.user, request.state.role == "admin")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/live/sport")
def live_sport(request: Request):
    """0.51: live sport from the guide, for the Sports page and the home page's Live sport today row"""
    live_allowed(request)
    mine = _my_sports(request.state.user)
    d = live.sport(request.state.user, request.state.role == "admin", follows=mine)
    sportart.stock(d["events"])
    return d | {"banner": sportart.slides(mine, d["events"]), "following": mine, "leagues": bool(mysports.leagues()),
                                                                                                             "off": _sports_off(request.state.user), "kinds": SPORT_KINDS,
                                                                                                             "folder": recorder.sport_use(request.state.user) if request.state.acct["record"] else None}


# ---------- 0.57: My sports ----------
SPORT_KINDS = sorted(k for k, _ in live.KINDS) + ["Sport"]          # "Sport": the guide doesn't say which


def _menu_part(user, key):
    with db.conn() as c:
        r = c.execute("SELECT value FROM menus WHERE username=?", (user,)).fetchone()
    try:
        m = json.loads(r["value"]) if r else {}
    except ValueError:
        m = {}
    return m.get(key) if isinstance(m, dict) else None


def _my_sports(user):
    return mysports.clean(_menu_part(user, "sports"))


def _sports_off(user):
    off = _menu_part(user, "sports_off")
    return [k for k in SPORT_KINDS if k in off] if isinstance(off, list) else []


@app.post("/api/sports/off")
def sport_off(request: Request, off: list[str] = Body(embed=True, max_length=40)):
    """The sports this person doesn't want to see on the Sports page and in the home page's row"""
    live_allowed(request)
    if any(k not in SPORT_KINDS for k in off):
        raise HTTPException(400, "Unknown sport.")
    _menu_save(request.state.user, sports_off=sorted(set(off)))
    return {"off": _sports_off(request.state.user)}


@app.get("/api/sports/leagues")
def sport_leagues(request: Request, q: str = "", sport: str = ""):
    live_allowed(request)
    return mysports.search(q[:80], sport[:40])


@app.get("/api/sports/leagues/{lid}/teams")
def sport_teams(lid: str, request: Request):
    live_allowed(request)
    if not any(x["id"] == lid for x in mysports.leagues()):
        raise HTTPException(404, "That league isn't in the list any more.")
    t = mysports.teams(lid)
    more = bool(t) and any(not x["badge"] for x in t)
    if more:
        crests.opened(lid)
    return {"ready": t is not None, "teams": t or []} | ({"logos": True} if more and crests.filling(lid) else {})          # logos: more of them are on their way


@app.get("/api/sports/logo/{name}")
def sport_logo(name: str, request: Request):
    """0.76: a league's or team's logo, the small copy made here"""
    live_allowed(request)
    p = os.path.join(crests.folder(), name)
    if not crests.on() or not crests.FILE.fullmatch(name) or not os.path.exists(p):
        raise HTTPException(404, "No logo.")
    return FileResponse(p, media_type="image/png", headers={"Cache-Control": "private, max-age=86400, stale-while-revalidate=1209600"})


@app.post("/api/sports/mine")
def sport_follow(request: Request, id: str = Body(max_length=20), teams: list[str] = Body(default=[], max_length=60), remove: bool = Body(default=False), rec: bool | None = Body(default=None), remind: bool | None = Body(default=None)):
    """Follow a league (no teams = all of it), change its teams, or stop following it. Nothing is downloaded, and nothing recorded unless rec says so (0.76)."""
    live_allowed(request)
    if rec:
        may_record(request)
    mine = _my_sports(request.state.user)
    try:
        mine = [x for x in mine if x["id"] != id] if remove else mysports.follow(mine, id, teams, rec, remind)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _menu_save(request.state.user, sports=mine)
    sportart.poke()
    sportauto.poke()
    return {"following": mine}


@app.get("/api/sports/calendar")
def sport_calendar(request: Request):
    """0.61: the coming games of what this person follows. Channels only on the ones in the TV guide."""
    live_allowed(request)
    if not live.playlist_url():
        return {"games": [], "following": [], "looking": []}
    mine = _my_sports(request.state.user)
    d = live.sport(request.state.user, request.state.role == "admin", follows=mine)
    return {"games": fixtures.games(mine, d["events"]) if mine else [], "following": mine, "looking": fixtures.looking(mine) if (key := sportart.status()["key"]) else [], "nokey": not key and not sportarr.status()["key"]}


@app.get("/api/sports/where")
def sport_where(request: Request, name: str = "", at: int = 0, timed: bool = True, league: str = "", fight: bool = False):
    """0.61: the channels showing one game"""
    live_allowed(request)
    if not 3 <= len(name) <= 160 or len(league) > 120 or not time.time() - 86400 < at < time.time() + 120 * 86400:
        raise HTTPException(400, "Which game?")
    if chansearch.too_soon(request.state.user):
        raise HTTPException(429, "One search a second, please.")
    return chansearch.where(name, at, timed, league, fight, request.state.user, request.state.role == "admin")


@app.post("/api/live/{cid}/check")
def live_check(cid: int, request: Request):
    """0.61: is a picture coming from this channel? One at a time, and never with the last free connection."""
    live_allowed(request)
    with db.conn() as c:
        allowed = chansearch._allowed(c, request.state.user, request.state.role == "admin")
        listed = c.execute("SELECT 1 FROM live_channels WHERE id=?", (cid,)).fetchone()
    if allowed is not None and cid not in allowed or not live.playlist_url() or not listed and not chansearch.addon_channel(cid):
        raise HTTPException(404, "That channel is no longer in the list.")
    if not listed:
        chansearch.grant(cid)
    return chancheck.check(cid)


@app.get("/api/live/pic/{pid}")
def live_pic(pid: str, request: Request):
    """0.54: a live sport card's picture, the small copy made here (the browser never fetches the guide's address)"""
    live_allowed(request)
    if not livepics.ID.fullmatch(pid) or not os.path.exists(livepics.path(pid)):
        raise HTTPException(404, "No picture.")
    return FileResponse(livepics.path(pid), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400, stale-while-revalidate=1209600"})


@app.get("/api/live/guide")
def live_grid(request: Request, start: int = 0, list: int | None = None):
    live_allowed(request)
    return live.grid(start, request.state.user, list)


@app.get("/api/live/{cid}/guide")
def live_guide(cid: int, request: Request):
    live_allowed(request)
    d = recorder.schedule(cid, request.state.user)
    if not d:
        raise HTTPException(404, "That channel is no longer in the list.")
    return d


def may_record(request):
    if not request.state.acct["record"]:
        raise HTTPException(403, "Your account can't record. Ask an admin.")


@app.get("/api/recordings")
def recordings(request: Request):
    may_record(request)
    return recorder.listing(request.state.user, request.state.role == "admin")


@app.post("/api/recordings")
def record(request: Request, channel: int = Body(), start: int = Body(), series: bool = Body(False)):
    may_record(request)
    if not recorder.enabled():
        raise HTTPException(503, "Recording isn't set up on this server.")
    return {"ok": True, "shared": _try(recorder.book, request.state.user, channel, start, series, request.state.role == "admin")}       # 0.59: whose recording it joined


def _own(c, table, rid, request):
    r = c.execute(f"SELECT id, username FROM {table} WHERE id=?", (rid,)).fetchone()
    if not r or not (request.state.role == "admin" or (recorder.on_it(c, r, request.state.user) if table == "recordings" else r["username"].lower() == request.state.user.lower())):
        raise HTTPException(404, "That isn't there any more.")


@app.post("/api/recordings/{rid}/remove")
def recording_remove(rid: int, request: Request):
    may_record(request)
    with db.conn() as c:
        _own(c, "recordings", rid, request)
    return {"ok": True, "still": recorder.remove(rid, request.state.user)}


@app.post("/api/recordings/{rid}/keep")
def recording_keep(rid: int, request: Request, keep: bool = Body(embed=True)):
    """0.55: the person who booked it (or an admin) keeps a sport recording past its time"""
    may_record(request)
    with db.conn() as c:
        _own(c, "recordings", rid, request)
    recorder.keep(rid, keep, request.state.user)
    return {"ok": True, "kept": keep}


@app.post("/api/recordings/{rid}/picture")
def recording_picture_save(rid: int, request: Request, picture: str = Body(embed=True, max_length=1_400_000)):
    """0.76: a picture of their own for a recording, or "" to take it off"""
    may_record(request)
    with db.conn() as c:
        _own(c, "recordings", rid, request)
    recorder.set_picture(rid, _jpeg(picture) if picture else b"")
    return {"ok": True}


@app.get("/api/recordings/{rid}/picture")
def recording_picture(rid: int, request: Request):
    with db.conn() as c:
        r = c.execute("SELECT * FROM recordings WHERE id=? AND pic>0 AND status IN ('scheduled','recording','done')", (rid,)).fetchone()
        ok = r and (request.state.role == "admin" or recorder.on_it(c, r, request.state.user))
    if not ok or not os.path.exists(recorder.picture_path(rid)):
        raise HTTPException(404, "No picture.")
    return FileResponse(recorder.picture_path(rid), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@app.post("/api/rules/{rid}/remove")
def rule_remove(rid: int, request: Request):
    may_record(request)
    with db.conn() as c:
        _own(c, "rec_rules", rid, request)
        r = c.execute("SELECT channel, title, username u FROM rec_rules WHERE id=?", (rid,)).fetchone()
        c.execute("DELETE FROM rec_rules WHERE id=?", (rid,))
        ids = [x["id"] for x in c.execute(f"SELECT id FROM recordings WHERE status='scheduled' AND channel=:channel AND title=:title AND {recorder.MINE}", dict(r))]
    for i in ids:
        recorder.remove(i, r["u"])
    return {"ok": True}


@app.post("/api/live/{cid}/play")
def live_play(cid: int, request: Request, quality: str = Body("auto"), replaces: str | None = Body(None),
              audio: int | None = Body(None), surround: bool = Body(False), hdr: bool = Body(False), airplay: bool = Body(False)):
    live_allowed(request)
    if why := screen.blocked(request.state.user):
        raise HTTPException(403, why)
    surround = surround and settings.get("audio")["surround"]
    media.visitor.set(bool(request.state.outside))
    try:
        s = live.start(request.state.user, cid, quality, replaces, request.state.acct["streams"], audio, surround, request.state.acct["languages"]["audio"], this_device(request), hdr,
                       request.state.role == "admin")
        _played(request, getattr(s, "label", "") or "Live TV", None, None, cid, True, s)
        if airplay:
            s.asked, s.cast = {}, secrets.token_urlsafe(24)
    except media.CantPlay as e:
        raise HTTPException(415, str(e))
    except media.Busy as e:
        raise HTTPException(503, str(e))
    v = live.known_video(cid) or {}
    return {"sid": s.id, "url": f"/hls/{s.id}/{'master' if s.range else 'index'}.m3u8", "height": s.height, "engine": s.engine,
            "range": {"pq": "hdr10", "hlg": "hlg"}.get(s.range), "fps": v.get("fps") or 0, "width": v.get("w") or 0,
            "airplay": airplay_link(s, request) if airplay else None} | s.sounds()


@app.get("/api/live/{sid}/sound")
def live_sound(sid: str, request: Request):
    """The sound tracks of the channel being watched, once they're known. Asked for just after it starts."""
    s = media.get(sid, request.state.user)
    if not s or not s.live:
        raise HTTPException(404, "That channel has stopped.")
    s.heard.wait(22)
    return s.sounds()


@app.post("/api/live/{cid}/fav")
def live_fav(cid: int, request: Request, on: bool = Body(embed=True)):
    live_allowed(request)
    with db.conn() as c:
        if on:
            c.execute("INSERT OR IGNORE INTO live_fav SELECT ?, id FROM live_channels WHERE id=?", (request.state.user, cid))
        else:
            c.execute("DELETE FROM live_fav WHERE username=? AND channel=?", (request.state.user, cid))
    return {"ok": True}


@app.post("/api/beat/{sid}")
def beat(sid: str, request: Request):
    s = media.get(sid, request.state.user)
    if s:
        s.touched = time.time()
        if isinstance(s, live.LiveSession):
            try:
                live.seen(s)
            except Exception:
                logging.getLogger("tellynest").exception("recent channels")         # never stops anything playing
    st = screen.state(request.state.user)
    return {"alive": bool(s)} | ({"left": st["left"], "reason": st["reason"]} if st["limited"] else {})


@app.post("/api/stop/{sid}")
def stop(sid: str, request: Request):
    media.stop(sid, request.state.user)
    return {"ok": True}


@app.post("/api/progress/{fid}")
def progress(fid: int, request: Request, pos: float = Body(ge=0), dur: float = Body(gt=0), sid: str | None = Body(None)):
    """Also the heartbeat that keeps a paused video's session alive."""
    s = media.get(sid, request.state.user) if sid else None
    if s:
        s.touched, s.pos = time.time(), pos
    with db.conn() as c:
        f = _file(c, fid, request)
        if f["kind"] == "trailer":          # watching a trailer isn't watching the film
            return {"alive": bool(s)}
        done = pos >= dur * 0.93
        if pos >= 30 or done:
            for ep in range(f["ep"] or 0, (f["ep_end"] or 0) + 1):      # a double episode counts for both
                c.execute("INSERT OR REPLACE INTO progress VALUES(?,?,?,?,?,?,?,?)",
                          (request.state.user, f["key"], f["season"] or 0, ep, 0 if done else pos, dur, done, int(time.time())))
            if done and f["kind"] == "film":
                _seen(c, request, f["key"])
    return {"alive": bool(s)}


def _seen(c, request, key):
    """A film that's been watched is done with, so it leaves the watchlist. A show stays until it's taken off."""
    c.execute("DELETE FROM watchlist WHERE username=? AND key=?", (request.state.user, key))
    downloads.unwant(c, request.state.user, key)


def _lists(c, request):
    """This person's lists, each with the titles in it they can still see"""
    roots = request.state.acct["libs"]
    ids = {r["key"]: r["id"] for r in c.execute("SELECT key, id FROM titles WHERE EXISTS(SELECT 1 FROM files WHERE title_id=titles.id AND root IN (SELECT value FROM json_each(?)))", (json.dumps(roots),))}
    return [{"id": r["id"], "name": r["name"], "items": [ids[k] for k in json.loads(r["keys"]) if k in ids]}
            for r in c.execute("SELECT * FROM lists WHERE username=? ORDER BY created", (request.state.user,))]


def _list(c, request, lid):
    r = c.execute("SELECT * FROM lists WHERE id=? AND username=?", (lid, request.state.user)).fetchone()
    if not r:
        raise HTTPException(404, "That list has gone.")
    return r


@app.get("/api/lists")
def lists_read(request: Request):
    with db.conn() as c:
        return _lists(c, request)


@app.post("/api/lists")
def list_make(request: Request, name: str = Body(embed=True, min_length=1, max_length=60), add: int | None = Body(None, embed=True)):
    name = " ".join(name.split())
    with db.conn() as c:
        if not name:
            raise HTTPException(400, "Give the list a name.")
        same = c.execute("SELECT id FROM lists WHERE username=? AND name=? COLLATE NOCASE", (request.state.user, name)).fetchone()
        if same:                # the same name again: it's that list
            if add is not None:
                list_change(same["id"], request, None, add, None, None, False)
            return {"id": same["id"], "lists": _lists(c, request)}
        if c.execute("SELECT COUNT(*) FROM lists WHERE username=?", (request.state.user,)).fetchone()[0] >= 50:
            raise HTTPException(400, "That's 50 lists already. Remove one first.")
        keys = []
        if add is not None:
            t = _title(c, add, request)
            keys = [t["key"]] if t else []
        lid = c.execute("INSERT INTO lists(username, name, keys, created) VALUES(?,?,?,?)", (request.state.user, name, json.dumps(keys), time.time_ns() // 1000)).lastrowid
        return {"id": lid, "lists": _lists(c, request)}


@app.post("/api/lists/{lid}")
def list_change(lid: int, request: Request, name: str | None = Body(None, max_length=60), add: int | None = Body(None), drop: int | None = Body(None),
                order: list[int] | None = Body(None, max_length=2000), remove: bool = Body(False)):
    with db.conn() as c:
        r = _list(c, request, lid)
        if remove:
            c.execute("DELETE FROM lists WHERE id=?", (lid,))
            return {"lists": _lists(c, request)}
        keys = json.loads(r["keys"])
        if name is not None and " ".join(name.split()):
            c.execute("UPDATE lists SET name=? WHERE id=?", (" ".join(name.split()), lid))
        for tid, on in ((add, True), (drop, False)):
            if tid is None:
                continue
            k = c.execute("SELECT key FROM titles WHERE id=?", (tid,)).fetchone()
            if on and (t := _title(c, tid, request)) and t["key"] not in keys:
                keys.insert(0, t["key"])
            if not on and k and k["key"] in keys:
                keys.remove(k["key"])
        if order is not None:           # the titles shown, in their new order; ones that can't be seen keep their place at the end
            want = [r2["key"] for tid in order if (r2 := c.execute("SELECT key FROM titles WHERE id=?", (tid,)).fetchone()) and r2["key"] in keys]
            keys = list(dict.fromkeys(want + keys))
        if len(keys) > 2000:
            raise HTTPException(400, "A list can hold 2,000 titles.")
        c.execute("UPDATE lists SET keys=? WHERE id=?", (json.dumps(keys), lid))
        return {"lists": _lists(c, request)}


@app.post("/api/watchlist/{tid}")
def watchlist(tid: int, request: Request, on: bool = Body(embed=True)):
    with db.conn() as c:
        t = _title(c, tid, request, soon=True)
        if not t:
            raise HTTPException(404, "That's no longer in the library.")
        if on:
            c.execute("INSERT OR IGNORE INTO watchlist VALUES(?,?,?)", (request.state.user, t["key"], int(time.time())))
            downloads.want(c, request.state.user, t["key"])
        else:
            _seen(c, request, t["key"])
    return {"ok": True}


@app.post("/api/languages")
def languages(request: Request, audio: str = Body(), subs: str = Body(), sublang: str = Body()):
    """Each person's own choice, so it isn't only for admins"""
    _try(auth.set_languages, request.state.user, audio, subs, sublang)
    return {"ok": True}


@app.get("/api/discover")
def discover_page(request: Request):
    """The latest films and series. Each card says whether it's in this person's library, on their watchlist, or requested."""
    grown_up(request)
    found = discover.data()
    inrows = {i["key"] for r in found["rows"] for i in r["items"]}
    extra = list({i["key"]: i for i in found.get("calendar", []) if i["key"] not in inrows}.values())      # films and series only on the Calendar
    one = _discover_card(request)
    return {"rows": [{"name": "Latest releases" if r["name"] == "New to stream or buy" else r["name"], "items": [one(i) for i in r["items"]]} for r in found["rows"]], "more": [one(i) for i in extra],
            "made": found.get("made", 0), "may_request": _can_ask(request, "film") or _can_ask(request, "show"), "wait": _ask_level(request) == "ask", "own": not arrs.host_jobs(),
            "search": discfill.on(), "filling": discfill.state["running"], "note": discfill.state["note"] if request.state.role == "admin" else ""}


def _discover_card(request):
    """Makes a card into this person's: whether it's in their library or on their watchlist, how a request is getting on, and what they can ask for"""
    may, kinds = _may_request(request), {k for k in ("film", "show") if _can_ask(request, k)}
    with db.conn() as c:
        find = asks.here(c, request.state.acct["libs"])
        saved = {r["key"] for r in c.execute("SELECT key FROM watchlist WHERE username=?", (request.state.user,))}
        asked = {r["key"]: dict(r) for r in c.execute("SELECT key, state, note FROM requests")} if may else {}
        mine = petitions.mine(c, request.state.user) if may and request.state.role != "admin" else {}
    def one(i):
        t, r = find(i["key"], i["kind"], i.get("tmdb")), asked.get(i["key"])
        tid = t["id"] if t else None
        say = asks.shown(i["key"], i["kind"], r) if may else None          # once it's here, "it'll be in the library shortly" is old news
        if (p := mine.get(i["key"])) and not (tid and i["kind"] == "film"):                   # 0.76: their own, waiting for a yes or turned down
            return discover.card(i) | {"id": tid, "saved": i["key"] in saved or bool(t and t["key"] in saved), "request": {k: p[k] for k in ("state", "said", "note")}, "ask": ""}
        return discover.card(i) | {"id": tid, "saved": i["key"] in saved or bool(t and t["key"] in saved), "request": say if say and not (tid and say["state"] == "available" and not arrs.host_jobs()) else None,
                                   "ask": asks.ask_state(i["key"], i["kind"], r, tid) if i["kind"] in kinds else ""}
    return one


# ---------- 0.76: Discover's search, and requests straight to Radarr and Sonarr ----------
def _tmdb(fn, *a):
    if not discfill.on():
        raise HTTPException(409, "Search needs the free TMDB key, in Settings > Connections.")
    try:
        return fn(*a)
    except filmography.Fail as e:
        raise HTTPException(503, f"{e} Try again in a minute.") from None


@app.get("/api/discover/search")
def discover_search(request: Request, q: str = Query(max_length=100)):
    grown_up(request)
    found = _tmdb(discfill.search, q)
    with db.conn() as c:
        find = asks.here(c, request.state.acct["libs"])
        tvdb = {r["tmdb"]: r["tvdb"] for r in c.execute("SELECT tmdb, tvdb FROM tvids WHERE tvdb>0")}
        asked = {(r["kind"], r["tmdb"]): r["state"] for r in c.execute("SELECT kind, tmdb, state FROM requests WHERE state<>'failed'")} if _may_request(request) else {}
        if _may_request(request) and request.state.role != "admin":
            asked |= {(p["kind"], p["tmdb"]): p["state"] for p in petitions.mine(c, request.state.user).values()}
    out = []
    for i in found:
        key = f"film:tmdb:{i['tmdb']}" if i["kind"] == "film" else f"show:tvdb:{tvdb.get(i['tmdb'], 0)}"
        t = find(key, i["kind"], i["tmdb"])
        out.append({k: i[k] for k in ("ref", "kind", "title", "year", "poster")} | {"id": t["id"] if t else None, "state": asked.get((i["kind"], i["tmdb"]), "")})
    return {"items": out}


@app.get("/api/discover/title/{ref}")
def discover_title(ref: str, request: Request):
    grown_up(request)
    if not discfill.REF.fullmatch(ref):
        raise HTTPException(404, "That isn't in Discover.")
    i = _tmdb(discfill.open_title, ref)
    if not i:
        raise HTTPException(404, "TMDB doesn't have that one any more.")
    return _discover_card(request)(i) | {"may_request": _can_ask(request, i["kind"]), "wait": _ask_level(request) == "ask", "own": not arrs.host_jobs()}


@app.get("/api/discover/more")
def discover_more(request: Request, key: str = Query(max_length=40)):
    """0.76: a Discover page's whole cast, scores and reviews"""
    grown_up(request)
    i = _wanted(key)
    if not peoplepages.key() or not i.get("tmdb"):
        return {"cast": [], "scores": {}, "latest": []}
    try:
        d = discmore.more(i)
    except filmography.Fail as e:
        raise HTTPException(503, f"{e} Try again in a minute.") from None
    with db.conn() as c:
        ids = {r["pid"] for r in c.execute("SELECT DISTINCT pid FROM credits WHERE pid IN (SELECT value FROM json_each(?))", (json.dumps([p["pid"] for p in d["cast"]]),))}
    return d | {"cast": [p | {"known": p["pid"] in ids} for p in d["cast"]]}


def _wanted(key):
    i = discover.items().get(key)
    if not i:
        raise HTTPException(404, "That's no longer in Discover.")
    return i


@app.get("/api/discover/choices")
def discover_choices(request: Request, key: str = Query(max_length=40)):
    """What can be picked for a request: the qualities, and the seasons of a series"""
    if arrs.host_jobs():
        admin(request)
        raise HTTPException(409, "This server's own jobs look after requests here.")
    grown_up(request)
    may_ask(request)
    i = _wanted(key)
    return _choices(i, request)


def may_ask(request):
    if not _may_request(request):
        raise HTTPException(403, "Ask an admin if you'd like to request films and series.")


def _choices(i, request):
    """An admin picks the quality; anyone else gets the usual one, in a library they can open"""
    all_ = request.state.role == "admin"
    try:
        d = asks.choices(i, None if all_ else petitions.libs(i["kind"], request.state.acct, request.state.role))
        if all_:
            return d
        with db.conn() as c:
            left = petitions.left(c, request.state.acct)
        lib = d["pick"].split(":")[0]
        return {"options": [], "pick": lib, "seasons": {k: v for k, v in d["seasons"].items() if k == lib}, "ended": d["ended"], "wait": _ask_level(request) == "ask", "left": left, "usual": d["pick"]}
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except arrs.Fail as e:
        raise HTTPException(503, str(e)) from None


@app.post("/api/title/{tid}/review")
def own_review(tid: int, request: Request, stars: int = Body(ge=0, le=5), text: str = Body("", max_length=2000)):
    """Your own review: 1 to 5 stars and a few words. 0 stars takes it away."""
    with db.conn() as c:
        t = _title(c, tid, request)
        if not t:
            raise HTTPException(404, "Not in your library.")
        if stars:
            c.execute("INSERT OR REPLACE INTO own_reviews VALUES(?,?,?,?,?)", (t["key"], request.state.user, stars, text.strip(), int(time.time())))
        else:
            c.execute("DELETE FROM own_reviews WHERE key=? AND username=?", (t["key"], request.state.user))
    return {"ok": True}


@app.get("/api/calendar")
def calendar(request: Request):
    """What's coming: new episodes of shows in this person's library (from Sonarr), and films and new series from Discover."""
    grown_up(request)
    libs = json.dumps(request.state.acct["libs"])
    with db.conn() as c:
        have = {r["key"]: dict(r) for r in c.execute("""SELECT id, key, title FROM titles t WHERE EXISTS(
                SELECT 1 FROM files WHERE title_id=t.id AND root IN (SELECT value FROM json_each(?)))""", (libs,))}
    since = time.strftime("%Y-%m-01 00:00:00")              # from the 1st of this month
    out = [{"when": u[4].replace(" ", "T").rstrip("Z") + "Z", "kind": "episode", "id": have[u[0]]["id"], "title": have[u[0]]["title"],
            "sub": f"S{u[1]} E{u[2]}" + (f"  ·  {u[3]}" if u[3] and u[3] != "TBA" else ""), "first": u[2] == 1,
            "poster": f"/api/art/{have[u[0]]['id']}/poster", "pick": None}
           for u in discover.upcoming() if u[0] in have and u[4] >= since]
    first = since[:10]
    seen = set()
    names = {"cinema": "In cinemas", "home": "To stream or buy", "series": "New series"}
    found = [(i, i["what"], i["when"]) for i in discover.data().get("calendar", [])]
    for r in discover.data()["rows"]:                   # before the nightly job makes the calendar list
        if r.get("slug") in ("soon-films", "soon-series"):
            found += [(i, "cinema" if i["kind"] == "film" else "series", i.get("cinema") if i["kind"] == "film" else i.get("started")) for i in r["items"]]
    for i, what, when in found:
        if not when or when[:10] < first or (i["key"], what) in seen:
            continue
        seen.add((i["key"], what))
        card = discover.card(i) | {"id": have.get(i["key"], {}).get("id")}
        out.append({"when": when[:10], "kind": i["kind"], "id": card["id"], "title": i["title"], "sub": names.get(what, ""), "what": what,
                    "first": i["kind"] == "show", "poster": card["poster"], "pick": card})
    return {"items": sorted(out, key=lambda x: x["when"])}


@app.get("/api/downloads")
def downloads_now(request: Request):
    """What's downloading for the titles this person can see (0.49). by_id for titles here or coming soon, by_key also for
    things only in Discover, and those only for grown-ups. Empty when the NAS job isn't running (or on a fresh install)."""
    libs = request.state.acct["libs"]
    roots = json.dumps(libs)
    with db.conn() as c:
        rows = c.execute("""SELECT t.id, t.key, MAX(f.root IN (SELECT value FROM json_each(?))) here FROM titles t JOIN files f ON f.title_id=t.id
                            AND (f.root IN (SELECT value FROM json_each(?)) OR f.root IN (SELECT 'soon:' || value FROM json_each(?))) GROUP BY t.id""",
                         (roots, roots, roots)).fetchall()
        hide = _hidden(c, request)
    seen = {r["key"]: r for r in rows if r["id"] not in hide}
    found = downloads.badges(libs, {k for k, r in seen.items() if r["here"]})
    grown = request.state.acct.get("maxage") is None
    names = downloads.data().get("names") or {}          # 0.76: Discover goes by number, the library by folder name
    found |= {names[k]: b for k, b in found.items() if k in names and names[k] not in found and (k in seen or grown)}
    return {"by_id": {seen[k]["id"]: b for k, b in found.items() if k in seen},
            "by_key": {k: b for k, b in found.items() if k in seen or grown}, "made": downloads.data()["made"]}


@app.get("/api/notices")
def notices(request: Request):
    with db.conn() as c:
        return downloads.notices(c, request.state.user)


@app.post("/api/notices/seen")
def notices_seen(request: Request):
    with db.conn() as c:
        downloads.seen(c, request.state.user)
    return {"ok": True}


# ---------- 0.50: "Something's wrong" ----------
@app.post("/api/report")
def report_problem(request: Request, file: int = Body(), reason: str = Body(max_length=20), note: str = Body("", max_length=600)):
    """Anyone, anywhere, kids profiles and TV keys too"""
    with db.conn() as c:
        f = _file(c, file, request) if file > 0 else None
        if not f or f.get("kind") == "trailer" or ":" in f["root"]:
            raise HTTPException(400, "Only films and episodes in the library can be reported.")
        u = c.execute("SELECT display FROM users WHERE username=?", (request.state.user,)).fetchone()
        who = (u and u["display"]) or request.state.user
        try:
            rid, first = reports.make(c, request.state.user, who, f, reason, note)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
        if first and reason == "noplay":
            reports.queue_check(c, f["path"])           # "won't play": check the file straight away, for the admin
    if first:
        threading.Thread(target=reports.tell_admin, args=(reports.name_of(f["title"], f["season"], f["ep"]), who, reason, note.strip()[:300]), daemon=True).start()
    return {"ok": True, "id": rid}


@app.get("/api/reports/mine/{tid}")
def my_reports(tid: int, request: Request):
    with db.conn() as c:
        t = _title(c, tid, request)
        return {"items": [r | {"reason": reports.REASONS.get(r["reason"], r["reason"])} for r in reports.mine(c, request.state.user, t["key"])] if t else []}


@app.get("/api/settings/reports")
def reports_list(request: Request):
    admin(request)
    with db.conn() as c:
        return reports.listing(c)


@app.post("/api/reports/{rid}/check")
def reports_check(rid: int, request: Request):
    admin(request)
    with db.conn() as c:
        r = c.execute("SELECT path FROM reports WHERE id=? AND state IN ('open','fixing')", (rid,)).fetchone()
        if not r:
            raise HTTPException(404, "That report has already been dealt with.")
        if not os.path.exists(r["path"]):
            raise HTTPException(400, "That file isn't there any more.")
        reports.queue_check(c, r["path"])
    return {"ok": True}


@app.post("/api/reports/{rid}/act")
def reports_act(rid: int, request: Request, what: str = Body(max_length=10), reply: str = Body("", max_length=600)):
    admin(request)
    with db.conn() as c:
        try:
            reports.act(c, rid, what, reply)
        except LookupError:
            raise HTTPException(404, "That report isn't there any more.") from None
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
    return {"ok": True}


@app.get("/api/discover/art/{name}")
def discover_art(name: str, request: Request):
    grown_up(request)
    p = discover.art_path(name)
    if not p or not os.path.isfile(p):
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400, stale-while-revalidate=1209600"})


@app.post("/api/discover/watchlist")
def discover_watchlist(request: Request, key: str = Body(max_length=40), on: bool = Body()):
    grown_up(request)
    i = _wanted(key)
    with db.conn() as c:
        t = asks.here(c, request.state.acct["libs"])(key, i["kind"], i.get("tmdb"))
        if t and t["key"] != key:                       # it's here under its folder's name: the same entry as on its own page
            c.execute("DELETE FROM watchlist WHERE username=? AND key=?", (request.state.user, key))
            key = t["key"]
        if on:
            c.execute("INSERT OR IGNORE INTO watchlist VALUES(?,?,?)", (request.state.user, key, int(time.time())))
            downloads.want(c, request.state.user, key, i["title"])
        else:
            c.execute("DELETE FROM watchlist WHERE username=? AND key=?", (request.state.user, key))
            downloads.unwant(c, request.state.user, key)
    return {"ok": True}


@app.post("/api/discover/request")
def discover_request(request: Request, key: str = Body(embed=True, max_length=40), pick: str = Body("", embed=True, max_length=20), seasons: list[int] = Body([], embed=True, max_length=200),
                     more: bool = Body(False, embed=True)):
    """An admin's goes straight through. Anyone else's is written down first (petitions.py), and waits for a yes unless theirs needn't."""
    if arrs.host_jobs():
        admin(request)
    grown_up(request)
    may_ask(request)
    i = _wanted(key)
    if request.state.role != "admin":
        return _petition(request, i, seasons, more)
    if not arrs.host_jobs():
        if not asks.can(i["kind"]):
            raise HTTPException(409, f"Connect {asks.app_name(i['kind'])} first, in Settings > Connections.")
        with db.conn() as c:
            _try(asks.ask, c, request.state.user, i, pick, seasons, more)
            downloads.want(c, request.state.user, i["key"], i["title"])
        r = asks.send_now(i["key"])
        return asks.shown(i["key"], i["kind"], r) if r else {"state": "failed", "said": "", "note": ""}
    with db.conn() as c:
        r = discover.request(c, request.state.user, i)
        downloads.want(c, request.state.user, i["key"], i["title"])
    return {"state": r["state"], "said": discover.STATES[r["state"]]}


def _petition(request, i, seasons, more):
    acct, user, how = request.state.acct, request.state.user, _ask_level(request)
    where = petitions.libs(i["kind"], acct, request.state.role)
    if not where:
        raise HTTPException(409, "You can't ask for " + ("films" if i["kind"] == "film" else "series") + " here.")
    usual = _choices(i, request)["usual"] if how == "yes" else where[0] + ":0"
    if not _try(petitions.add, user, acct, i, usual.split(":")[0], seasons, more, "approved" if how == "yes" else "waiting") or how == "ask":
        return {"state": "waiting", "said": petitions.SAYS["waiting"], "note": ""}
    with db.conn() as c:
        _try(asks.ask, c, user, i, usual, seasons, more)
        downloads.want(c, user, i["key"], i["title"])
    r = asks.send_now(i["key"])
    return asks.shown(i["key"], i["kind"], r) if r else {"state": "failed", "said": "", "note": ""}


# ---------- 0.76: Settings > Requests, and someone's own list ----------
def _own_requests():
    if arrs.host_jobs():
        raise HTTPException(409, "This server's own jobs look after requests here.")


@app.get("/api/requests")
def requests_page(request: Request):
    admin(request)
    _own_requests()
    return petitions.page()


@app.get("/api/requests/mine")
def requests_mine(request: Request):
    grown_up(request)
    if request.state.role == "admin" or not _may_request(request):
        return {"items": [], "left": None, "most": 0}
    with db.conn() as c:
        return {"items": petitions.own(c, request.state.user), "left": petitions.left(c, request.state.acct), "most": request.state.acct["ask_most"]}


@app.post("/api/requests/cancel")
def requests_cancel(request: Request, key: str = Body(embed=True, max_length=40)):
    if not petitions.cancel(request.state.user, key):
        raise HTTPException(409, "That one has been answered already.")
    return {"ok": True}


def _waiting(key):
    i = petitions.item(key)
    if not i:
        raise HTTPException(409, "That one has been answered already.")
    return i


@app.get("/api/requests/choices")
def requests_choices(request: Request, key: str = Query(max_length=40)):
    admin(request)
    _own_requests()
    return _choices(_waiting(key), request)


@app.post("/api/requests/approve")
def requests_approve(request: Request, key: str = Body(max_length=40), pick: str = Body(max_length=20), seasons: list[int] = Body([], max_length=200), more: bool = Body(False)):
    admin(request)
    _own_requests()
    i = _waiting(key)
    try:
        _try(petitions.approve, key, pick, seasons, more)
    except LookupError:
        raise HTTPException(409, "That one has been answered already.") from None
    r = asks.send_now(key)
    return asks.shown(key, i["kind"], r) if r else {"state": "failed", "said": "", "note": ""}


@app.post("/api/requests/decline")
def requests_decline(request: Request, key: str = Body(max_length=40), note: str = Body("", max_length=300)):
    admin(request)
    _own_requests()
    try:
        petitions.decline(key, note)
    except LookupError:
        raise HTTPException(409, "That one has been answered already.") from None
    return {"ok": True}


@app.post("/api/people/{name}/requests")
def person_requests(name: str, request: Request, how: str = Body(max_length=5), most: int = Body()):
    admin(request)
    _try(petitions.allow, name, how, most)
    return {"ok": True}


@app.post("/api/continue/{tid}/remove")
def continue_remove(tid: int, request: Request):
    """Out of Continue watching until it's played again. Where they'd got to is kept."""
    with db.conn() as c:
        t = _title(c, tid, request)
        if not t:
            raise HTTPException(404, "That's no longer in the library.")
        c.execute("INSERT OR REPLACE INTO cont_off VALUES(?,?,?)", (request.state.user, t["key"], int(time.time())))
    return {"ok": True}


def _whole_show(c, request, tid, key, done, keep):
    """Every episode this person can see. The last one counts as the latest, so the show leaves Continue watching until a new one arrives."""
    me, now = request.state.user, int(time.time())
    eps = sorted({(r["season"], n) for r in c.execute("SELECT season, ep, ep_end FROM files WHERE title_id=? AND season IS NOT NULL AND root IN (SELECT value FROM json_each(?))",
                                                       (tid, json.dumps(request.state.acct["libs"]))) for n in range(r["ep"], max(r["ep"], r["ep_end"] or 0) + 1)})
    if done:
        c.executemany("INSERT OR REPLACE INTO progress VALUES(?,?,?,?,0,1,1,?)", [(me, key, s, e, now if (s, e) == eps[-1] else now - 1) for s, e in eps])
        return
    last = c.execute("SELECT MAX(updated) FROM progress WHERE username=? AND key=?", (me, key)).fetchone()[0]
    c.execute("DELETE FROM progress WHERE username=? AND key=?", (me, key))
    if keep and last and eps:                   # back to the first episode, in the same place in the row
        s, e = next((x for x in eps if x[0]), eps[0])
        c.execute("INSERT INTO progress VALUES(?,?,?,?,0,0,0,?)", (me, key, s, e, last))


@app.post("/api/watched/{tid}")
def watched(tid: int, request: Request, season: int = Body(0), ep: int = Body(0), done: bool = Body(), keep: bool = Body(False), whole: bool = Body(False)):
    """keep: back to unwatched, but it stays in Continue watching, ready to start from the beginning. whole: every episode of a show"""
    with db.conn() as c:
        t = _title(c, tid, request)
        if not t:
            raise HTTPException(404)
        if whole and t["key"].startswith("show:"):
            _whole_show(c, request, tid, t["key"], done, keep)
        elif done:
            c.execute("INSERT OR REPLACE INTO progress VALUES(?,?,?,?,0,1,1,?)", (request.state.user, t["key"], season, ep, int(time.time())))
            if t["key"].startswith("film:"):
                _seen(c, request, t["key"])
        elif keep:
            f = c.execute("SELECT ep, ep_end FROM files WHERE title_id=? AND season=? AND ? BETWEEN ep AND ep_end LIMIT 1", (tid, season, ep)).fetchone()      # a double episode is two rows
            c.execute("UPDATE progress SET pos=0, dur=0, done=0 WHERE username=? AND key=? AND season=? AND ep BETWEEN ? AND ?",
                      (request.state.user, t["key"], season, f["ep"] if f else ep, f["ep_end"] if f else ep))
        else:
            c.execute("DELETE FROM progress WHERE username=? AND key=? AND season=? AND ep=?", (request.state.user, t["key"], season, ep))
    return {"ok": True}


@app.post("/api/subs/{fid}/help")
def subs_help(fid: int, request: Request, what: str = Body(max_length=10), sub: str = Body("", max_length=10)):
    """0.69: find subtitles, try different ones, fix their timing or put the old ones back; Bazarr does it"""
    with db.conn() as c:
        f = _file(c, fid, request)
    if what not in subfix.WHAT:
        raise HTTPException(400, "That isn't something it can do.")
    if _sub_help(request, f, []) is None:
        raise HTTPException(403, "That isn't available for this one.")
    m, found = re.fullmatch(r"f(\d{1,4})", sub), media.sidecars(f["path"])
    name = found[int(m[1])][0] if m and int(m[1]) < len(found) else ""
    lang = next((k for k, v in media.CODES.items() if len(k) == 2 and v == request.state.acct["languages"]["sublang"]), "en")
    with db.conn() as c:
        u = c.execute("SELECT display FROM users WHERE username=?", (request.state.user,)).fetchone()
        try:
            jid = subfix.ask(c, request.state.user, request.state.role == "admin", (u and u["display"]) or request.state.user, f, what, name, lang)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
    subfix.poke()
    return {"job": jid}


@app.get("/api/subs/{fid}/help/{jid}")
def subs_helped(fid: int, jid: int, request: Request):
    with db.conn() as c:
        f = _file(c, fid, request)
        r = subfix.answer(c, jid, request.state.user)
    if not r or r["path"] != f["path"]:
        raise HTTPException(404)
    if r["state"] in ("queued", "claimed"):
        return {"wait": True}
    subs = _text_subs(f, media.probe(f))
    return {"wait": False, "ok": r["state"] == "done", "note": r["note"], "changed": bool(r["changed"]), "subs": subs,
            "sub": next((s["id"] for s in subs if r["name"] and s.get("file") == r["name"]), None), "subhelp": _sub_help(request, f, subs)}


@app.get("/api/subs/{fid}/{sub}")
def subs(fid: int, sub: str, request: Request, offset: float = 0, shift: float | None = None):
    m = re.fullmatch(r"([fe])(\d{1,4})", sub)
    if not m:
        raise HTTPException(404)
    with db.conn() as c:
        f = _file(c, fid, request)
    return _subs(f, sub, offset, shift)


def _sub_key(f, sub):
    """(name, stamp) of a subtitle that stay right when another one is added next to it, or None. The stamp changes when it's replaced,
    and then the old timing no longer counts."""
    m = re.fullmatch(r"([fe])(\d{1,4})", sub)
    if not m:
        return None
    try:
        if m[1] == "e":
            return sub, int(os.stat(f["path"]).st_mtime)
        found = media.sidecars(f["path"])
        name = found[int(m[2])][0]
        return "f:" + name, int(os.stat(os.path.join(os.path.dirname(f["path"]), name)).st_mtime)
    except (OSError, IndexError):
        return None


def _shift(f, sub):
    if not (k := _sub_key(f, sub)):
        return 0
    with db.conn() as c:
        r = c.execute("SELECT shift FROM sub_shift WHERE path=? AND sub=? AND stamp=?", (f["path"], *k)).fetchone()
    return r["shift"] if r else 0


@app.post("/api/subs/{fid}/{sub}/shift")
def subs_shift(fid: int, sub: str, request: Request, shift: float = Body(embed=True, ge=-120, le=120)):
    """0.66: move one file's subtitles earlier (less) or later (more), for everybody who watches it"""
    with db.conn() as c:
        f = dict(_file(c, fid, request))
    if not (k := _sub_key(f, sub)):
        raise HTTPException(404, "Those subtitles have gone.")
    with db.conn() as c:
        if shift:
            c.execute("INSERT OR REPLACE INTO sub_shift VALUES(?,?,?,?)", (f["path"], *k, round(shift, 2)))
        else:
            c.execute("DELETE FROM sub_shift WHERE path=? AND sub=?", (f["path"], k[0]))
    return {"shift": round(shift, 2)}


def _subs(f, sub, offset, shift=None):
    """shift: the timing to use now; left out, the one that was saved"""
    m = re.fullmatch(r"([fe])(\d{1,4})", sub)
    if not m:
        raise HTTPException(404)
    n = int(m[2])
    if m[1] == "f":
        found = media.sidecars(f["path"])
        if n >= len(found):
            raise HTTPException(404)
        text = media.read_text(os.path.join(os.path.dirname(f["path"]), found[n][0]))
    else:
        p = media.probe(f)
        if not any(x["index"] == n for x in p["subs"]):
            raise HTTPException(404)
        try:
            text = media.embedded(f, p, n)
        except media.Busy as e:
            raise HTTPException(503, str(e))
        if text is None:
            return JSONResponse({"wait": True}, status_code=202)
    return Response(media.to_vtt(text, offset - (_shift(f, sub) if shift is None else shift)), media_type="text/vtt")


# ---- My profile: your watch history, your reviews and some totals ----
@app.get("/api/me")
def my_profile(request: Request):
    me, roots = request.state.user, json.dumps(request.state.acct["libs"])
    with db.conn() as c:
        hide = _hidden(c, request)
        mine = {r["key"]: dict(r) for r in c.execute("""SELECT t.id, t.key, t.kind, t.title, t.year, t.genres, t.runtime FROM titles t WHERE EXISTS(
                SELECT 1 FROM files f WHERE f.title_id=t.id AND f.root IN (SELECT value FROM json_each(?)))""", (roots,)) if r["id"] not in hide}
        rows = c.execute("""SELECT p.*, e.title ep_title FROM progress p LEFT JOIN episodes e ON e.key=p.key AND e.season=p.season AND e.ep=p.ep
                            WHERE p.username=? AND (p.done OR p.pos>=30) ORDER BY p.updated DESC""", (me,)).fetchall()
        reviews = c.execute("SELECT * FROM own_reviews WHERE username=? ORDER BY at DESC", (me,)).fetchall()
        since = (c.execute("SELECT created FROM users WHERE username=?", (me,)).fetchone() or {"created": 0})["created"]
    history, films, eps, secs, genres = [], set(), 0, 0.0, {}
    for r in rows:
        t = mine.get(r["key"])
        if not t:
            continue                    # recordings, and anything not in this person's libraries any more
        history.append({"id": t["id"], "kind": t["kind"], "title": t["title"], "year": t["year"], "season": r["season"], "ep": r["ep"],
                        "ep_title": r["ep_title"] or "", "pos": r["pos"], "dur": r["dur"], "done": bool(r["done"]), "at": r["updated"]})
        secs += r["dur"] if r["done"] else r["pos"]
        if r["done"]:
            if t["kind"] == "film":
                films.add(t["key"])
            else:
                eps += 1
            if t["key"] not in genres.get("_seen", set()):
                genres.setdefault("_seen", set()).add(t["key"])
                for g in json.loads(t["genres"]):
                    genres[g] = genres.get(g, 0) + 1
    genres.pop("_seen", None)
    return {"since": since, "history": history,
            "reviews": [{"id": mine[r["key"]]["id"], "title": mine[r["key"]]["title"], "year": mine[r["key"]]["year"], "kind": mine[r["key"]]["kind"],
                         "stars": r["stars"], "text": r["text"], "at": r["at"]} for r in reviews if r["key"] in mine],
            "stats": {"films": len(films), "episodes": eps, "hours": round(secs / 3600), "genres": [g for g, _ in sorted(genres.items(), key=lambda x: -x[1])[:3]]}}


# ---- your own account ----
def _plex_of(request):
    if request.state.acct["maxage"] is not None:
        raise HTTPException(403, "This isn't available on this profile.")
    with db.conn() as c:
        return c.execute("SELECT u.plex, u.plex_at, u.plex_off, u.plex_ask, COALESCE(p.role, u.role) role FROM users u LEFT JOIN users p ON p.username=u.parent WHERE u.username=?", (request.state.user,)).fetchone()


@app.get("/api/account/plex")
def account_plex(request: Request):
    """Account > Import from Plex. pick: an admin at home chooses for themselves; anyone else asks, so nobody can take someone else's history"""
    r = _plex_of(request)
    if not plex.available():
        return {"linked": None, "ready": False}
    out = {"linked": None, "ready": True, "asked": r["plex_ask"], "nightly": not r["plex_off"], "server": bool(settings.get("plex_sync")), "at": r["plex_at"], "owner": r["role"] == "admin"}
    try:
        everyone = plex.people() if r["plex"] is not None or request.state.role == "admin" else {}
    except ValueError:
        everyone = {}
    if r["plex"] is not None:
        out["linked"] = everyone.get(r["plex"], {}).get("name") or "your Plex user"
    if request.state.role == "admin":
        out |= {"me": request.state.user, "plex": r["plex"], "pick": [{"id": k, "name": v["name"]} for k, v in sorted(everyone.items(), key=lambda x: x[1]["name"].lower())]}
    return out


@app.post("/api/account/plex")
def account_plex_bring(request: Request, what: str = Body("bring", embed=True), on: bool = Body(True, embed=True)):
    """Only ever the Plex user an admin linked: nobody can pick someone else's history"""
    r = _plex_of(request)
    if what == "ask":
        if r["plex"] is not None or r["role"] == "admin" or not plex.available():
            raise HTTPException(400, "There's nothing to ask for.")
        plex.ask(request.state.user, on)
        return {"ok": True}
    if r["plex"] is None:
        raise HTTPException(400, "Your account isn't linked to Plex. Ask an admin.")
    if what == "nightly":
        plex.nightly(request.state.user, on)
        return {"ok": True}
    if what != "bring":
        raise HTTPException(400, "Choose something from the page.")
    return {"added": _try(plex.bring, request.state.user, r["plex"], None, r["plex_at"])}


@app.get("/api/account/devices")
def account_devices(request: Request):
    main_profile(request)
    return auth.own_devices(request.state.acct["home"], request.state.token)


@app.post("/api/account/devices/{rid}/remove")
def account_device_remove(rid: int, request: Request):
    main_profile(request)
    _try(auth.own_device_remove, request.state.acct["home"], rid, request.state.token)
    return {"ok": True}


# ---- profiles ----
@app.get("/api/profiles")
def profile_list(request: Request):
    a = request.state.acct
    ps = auth.profiles(a["home"])
    for p in ps:
        if not p["main"] and (st := screen.state(p["name"]))["limited"]:
            p["today"] = {"used": st["used"], "left": st["left"]}
    return {"profiles": ps, "current": request.state.user, "main": request.state.user.lower() == a["home"].lower(), "ages": auth.AGES}


@app.post("/api/profiles/switch")
def profile_switch(request: Request, name: str = Body(max_length=80), pin: str = Body("", max_length=10)):
    who = _try(auth.switch, request.state.token, name, pin, request.client.host if request.client else "")
    return {"ok": True, "name": who}


@app.post("/api/profiles")
def profile_add(request: Request, display: str = Body(max_length=60), maxage: int | None = Body(None), unrated: bool = Body(False),
                live: bool = Body(False), pin: str = Body("", max_length=10)):
    main_profile(request)
    if request.state.acct["tv"]:
        raise HTTPException(403, "Do this on your phone or computer.")
    return {"name": _try(auth.add_profile, request.state.acct["home"], display, maxage, unrated, live, pin)}


@app.post("/api/profiles/{name}")
def profile_change(name: str, request: Request, display: str | None = Body(None, max_length=60), maxage: int | None = Body(None), nolimit: bool = Body(False),
                   unrated: bool | None = Body(None), live: bool | None = Body(None), pin: str | None = Body(None, max_length=10)):
    main_profile(request)
    if request.state.acct["tv"]:
        raise HTTPException(403, "Do this on your phone or computer.")
    _try(auth.change_profile, request.state.acct["home"], name, display, maxage, unrated, live, pin, nolimit)
    return {"ok": True}


# ---- 0.52: Movie night ----
@app.get("/api/nights")
def nights_list(request: Request):
    with db.conn() as c:
        genres = sorted({g for r in c.execute("SELECT genres FROM titles WHERE kind='film'") for g in json.loads(r["genres"] or "[]")})
        return {"mine": nights.mine(c, request.state.user), "genres": genres,
                "choices": nights.choices(c, request.state.acct.get("home") or request.state.user, request.state.role == "admin")}


@app.post("/api/nights")
def nights_make(request: Request, people: list[str] = Body(max_length=30), genre: str = Body("", max_length=40), most: int = Body(0, ge=0, le=600)):
    with db.conn() as c:
        try:
            return {"id": nights.make(c, request.state.user, request.state.acct.get("home") or request.state.user, request.state.role == "admin", people, genre, most)}
        except ValueError as e:
            raise HTTPException(400, str(e)) from None


@app.get("/api/nights/{nid}")
def nights_show(nid: str, request: Request):
    with db.conn() as c:
        try:
            return nights.show(c, nid, request.state.user)
        except LookupError:
            raise HTTPException(404, "That movie night has finished, or it isn't yours.") from None


@app.post("/api/nights/{nid}/vote")
def nights_vote(nid: str, request: Request, title: int = Body(), yes: bool = Body()):
    with db.conn() as c:
        try:
            nights.vote(c, nid, request.state.user, title, yes)
        except LookupError:
            raise HTTPException(404, "That movie night has finished, or it isn't yours.") from None
    return {"ok": True}


# ---- 0.52: screen time ----
@app.get("/api/screen")
def screen_now(request: Request):
    return screen.state(request.state.user) | {"pin": bool(_home_has_pin(request.state.acct.get("home") or request.state.user))}


def _home_has_pin(home):
    with db.conn() as c:
        r = c.execute("SELECT pin FROM users WHERE username=? AND parent IS NULL", (home,)).fetchone()
    return bool(r and r["pin"])


@app.post("/api/screen/more")
def screen_more_pin(request: Request, pin: str = Body(max_length=10, embed=True)):
    """On the child's own screen: a grown-up types the account's PIN for 30 more minutes"""
    if request.state.acct["tv"]:
        raise HTTPException(403, "Do this on your phone or computer.")
    home = request.state.acct.get("home") or request.state.user
    if request.state.user.lower() == home.lower():
        raise HTTPException(400, "This profile has no screen time limit.")
    _try(auth.home_pin_ok, home, pin)
    screen.more(request.state.user)
    return screen.state(request.state.user)


@app.post("/api/profiles/{name}/screen")
def profile_screen(name: str, request: Request, weekday: int | None = Body(None), weekend: int | None = Body(None),
                   bed_from: str = Body("", max_length=5), bed_to: str = Body("", max_length=5)):
    main_profile(request)
    if request.state.acct["tv"]:
        raise HTTPException(403, "Do this on your phone or computer.")
    home = request.state.acct["home"]
    with db.conn() as c:
        r = c.execute("SELECT parent FROM users WHERE username=? AND parent=?", (name, home)).fetchone()
        if not r:
            raise HTTPException(400, "Screen time is for the profiles inside your account, not the account itself.")
        if (weekday is not None or weekend is not None or bed_from) and not _home_has_pin(home):
            raise HTTPException(400, "Give your own profile a PIN first (Who's watching), or this profile could switch to yours when its time is up.")
        try:
            screen.set_limits(c, name, weekday, weekend, bed_from, bed_to)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
    return {"ok": True}


@app.post("/api/profiles/{name}/more")
def profile_more(name: str, request: Request):
    """The parent, signed in on their own profile: 30 more minutes today, no PIN needed"""
    main_profile(request)
    if request.state.acct["tv"]:
        raise HTTPException(403, "Do this on your phone or computer.")
    with db.conn() as c:
        if not c.execute("SELECT 1 FROM users WHERE username=? AND parent=?", (name, request.state.acct["home"])).fetchone():
            raise HTTPException(404, "That profile isn't there any more.")
    screen.more(name)
    return screen.state(name)


@app.post("/api/profiles/{name}/delete")
def profile_delete(name: str, request: Request):
    main_profile(request)
    if request.state.acct["tv"]:
        raise HTTPException(403, "Do this on your phone or computer.")
    _try(auth.remove_profile, request.state.acct["home"], name)
    return {"ok": True}


# ---- people ----
def _try(fn, *a, code=400):
    try:
        return fn(*a)
    except ValueError as e:
        raise HTTPException(code, str(e))


# ---------- 0.53: first-run setup (only while there are no accounts) and Radarr/Sonarr connections ----------
@app.get("/api/setup")
def setup_needed():
    return {"needed": setup.needed() and bool(setup.CODE)}


@app.post("/api/setup/admin")
def setup_admin(request: Request, code: str = Body(max_length=20), username: str = Body(max_length=40), password: str = Body(max_length=200)):
    try:
        token = setup.make_admin(code, username, password)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return signed_in(request, token)


@app.get("/api/setup/folders")
def setup_folders(request: Request):
    admin(request)
    return setup.folders()


@app.post("/api/setup/folders")
def setup_folders_save(request: Request, pick: dict = Body(embed=True)):
    admin(request)
    _try(setup.use_folders, pick)
    threading.Thread(target=library.scan, daemon=True).start()
    return {"ok": True}


@app.get("/api/settings/bazarr")
def bazarr_get(request: Request):
    admin(request)
    with db.conn() as c:
        return subfix.status(c)


@app.post("/api/settings/bazarr")
def bazarr_save(request: Request, change: dict = Body(embed=True)):
    admin(request)
    _sportarr(subfix.save, change)
    return {"ok": True}


@app.post("/api/settings/bazarr/test")
def bazarr_test(request: Request, kind: str = Body(max_length=10), url: str = Body(max_length=300), key: str = Body("", max_length=100)):
    admin(request)
    return _sportarr(subfix.test, kind, url, key)


@app.get("/api/settings/arrs")
def arrs_get(request: Request):
    admin(request)
    return arrs.status()


@app.post("/api/settings/arrs")
def arrs_save(request: Request, change: dict = Body(embed=True)):
    admin(request)
    try:
        return arrs.save(change)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/settings/arrs/test")
def arrs_test(request: Request, kind: str = Body(max_length=10), url: str = Body(max_length=300), key: str = Body("", max_length=100)):
    admin(request)
    try:
        return arrs.test(kind, url, key)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


def _sportarr(fn, *a):
    try:
        return fn(*a)
    except PermissionError as e:
        raise HTTPException(403, str(e))
    except (ValueError, arrs.Fail) as e:
        raise HTTPException(400, str(e))


@app.get("/api/settings/sportsdb")
def sportsdb_get(request: Request):
    admin(request)
    return sportart.status()


@app.post("/api/settings/sportsdb")
def sportsdb_save(request: Request, key: str = Body("", max_length=100), photos: bool = Body(False), forget: bool = Body(False)):
    admin(request)
    try:
        return sportart.save(key, photos, forget)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/settings/sportarr")
def sportarr_get(request: Request):
    admin(request)
    return sportarr.status()


@app.post("/api/settings/sportarr")
def sportarr_save(request: Request, url: str = Body("", max_length=300), key: str = Body("", max_length=100)):
    admin(request)
    return _sportarr(sportarr.save, url, key)


@app.post("/api/settings/sportarr/test")
def sportarr_test(request: Request, url: str = Body(max_length=300), key: str = Body("", max_length=100)):
    admin(request)
    return _sportarr(sportarr.test, url, key)


def _addon_on():
    if not tuner or not tuner.state["started"]:
        raise HTTPException(409, "The built-in tuner isn't running. The server's log says why.")


@app.get("/api/settings/sportarr/iptv")
def sportarr_iptv(request: Request):
    admin(request)
    _addon_on()
    return _sportarr(sportarr.iptv)


@app.post("/api/settings/sportarr/iptv")
def sportarr_iptv_add(request: Request, id: int = Body(embed=True)):
    admin(request)
    _addon_on()
    return _sportarr(sportarr.add_iptv, id)


@app.post("/api/invite/check")
def invite_check(token: str = Body(embed=True, max_length=100)):
    with db.conn() as c:
        return {"note": _try(auth.find_invite, c, token, code=410)["note"]}


@app.post("/api/invite/accept")
def invite_accept(request: Request, token: str = Body(max_length=100), username: str = Body(max_length=40), password: str = Body(max_length=200)):
    with db.conn() as c:
        who = _try(auth.find_invite, c, token)["plex"]
    r = signed_in(request, _try(auth.accept, token, username, password, auth.device(request.headers.get("user-agent", ""))))
    if who is not None:
        plex.bring_later(username, who)
    return r


@app.get("/api/forgot")
def forgot_on():
    return {"on": mail.on()}


@app.post("/api/forgot")
def forgot(request: Request, email: str = Body(embed=True, max_length=200)):
    """The answer is the same whether or not an account has that address"""
    _try(mail.forgot, email, request.client.host if request.client else "")
    return {"ok": True}


@app.post("/api/reset/check")
def reset_check(token: str = Body(embed=True, max_length=100)):
    return {"username": _try(auth.find_reset, token, code=410)}


@app.post("/api/reset")
def reset(request: Request, token: str = Body(max_length=100), password: str = Body(max_length=200)):
    name = _try(auth.use_reset, token, password, request.client.host if request.client else "")
    mail.changed(name, "reset")
    media.stop_user(name)
    return {"username": name}


@app.post("/api/account/username")
def own_username(request: Request, current: str = Body(max_length=200), new: str = Body(max_length=40)):
    main_profile(request)
    _try(auth.verify, request.state.user, current, request.client.host if request.client else "", request.state.outside)
    old, name = _try(auth.rename, request.state.user, new)
    for s in [s for s in list(media.sessions.values()) if s.user.lower().split("~")[0] == old.lower()]:          # what's playing was started under the old name
        media.stop(s.id, s.user)
    recorder.renamed(old)
    return {"username": name}


@app.get("/api/account/email")
def own_email(request: Request):
    main_profile(request)
    return {"email": auth.email(request.state.user), "on": mail.on()}


@app.post("/api/account/email")
def own_email_change(request: Request, current: str = Body(max_length=200), email: str = Body(max_length=200)):
    """Whoever gets this email can change the password, so it takes the password to change it"""
    main_profile(request)
    a = _try(mail.address, email)
    _try(auth.verify, request.state.user, current, request.client.host if request.client else "", request.state.outside)
    _try(auth.set_email, request.state.user, a)
    return {"email": a}


@app.post("/api/people/{name}/email")
def person_email(name: str, request: Request, email: str = Body(embed=True, max_length=200)):
    admin(request)
    if name.lower() == request.state.user.lower():
        raise HTTPException(400, "Change your own in your account, under Password.")
    a = _try(mail.address, email)
    _try(auth.set_email, name, a)
    return {"email": a}


@app.get("/api/settings/mail")
def settings_mail(request: Request):
    admin(request)
    ppl = auth.people()
    return mail.public() | {"usual": settings.get("network")["url"] or URL, "people": [{"username": p["username"], "email": p["email"]} for p in ppl]}


@app.post("/api/settings/mail")
def settings_mail_save(request: Request, kind: str = Body(max_length=20), user: str = Body("", max_length=200), password: str = Body("", max_length=200), host: str = Body("", max_length=200),
                       port: int = Body(465), sender: str = Body("", max_length=200), link: str = Body("", max_length=200)):
    admin(request)
    _try(mail.save, kind, host, port, user, password, sender, link)
    return {"on": True}


@app.post("/api/settings/mail/test")
def settings_mail_test(request: Request, to: str = Body(embed=True, max_length=200)):
    admin(request)
    if not _try(mail.address, to):
        raise HTTPException(400, "Type the address to send it to.")
    _try(mail.send, to, "A test from Tellynest", "Hello,\n\nThis is a test. Email is working, so people can get a link when they've forgotten their username or password.\n")
    return {"ok": True}


@app.post("/api/settings/mail/off")
def settings_mail_off(request: Request):
    admin(request)
    mail.forget()
    return {"on": False}


@app.post("/api/account/password")
def own_password(request: Request, current: str = Body(max_length=200), new: str = Body(max_length=200)):
    main_profile(request)
    _try(auth.verify, request.state.user, current, request.client.host if request.client else "", request.state.outside)
    _try(auth.set_password, request.state.user, new, request.cookies.get(auth.COOKIE))
    mail.changed(request.state.user, "own")
    return {"ok": True}


@app.get("/api/account/twostep")
def own_twostep(request: Request):
    main_profile(request)
    return auth.twostep_state(request.state.user) | {"away": CAST_URL}


@app.post("/api/account/twostep")
def own_twostep_change(request: Request, current: str = Body(max_length=200), on: bool = Body(), secret: str | None = Body(None, max_length=64), code: str | None = Body(None, max_length=20)):
    """Turning it on needs the password and a code from the app, so a mistyped key can't lock anyone out. Turning it off needs the password."""
    main_profile(request)
    _try(auth.verify, request.state.user, current, request.client.host if request.client else "", request.state.outside)
    if not on:
        auth.twostep_off(request.state.user)
        return auth.twostep_state(request.state.user)
    if not secret:
        s = auth.twostep_start()
        link = f"otpauth://totp/Tellynest:{quote(request.state.user)}?secret={s}&issuer=Tellynest"
        return {"secret": s, "link": link, "qr": qr.qr_svg(link, scale=5)}
    codes = _try(auth.twostep_on, request.state.user, secret, code or "")
    return auth.twostep_state(request.state.user) | {"codes": codes}


@app.post("/api/people/{name}/twostep-off")
def person_twostep_off(name: str, request: Request):
    """For someone who's lost their phone and their backup codes"""
    admin(request)
    auth.twostep_off(name)
    return {"ok": True}


@app.get("/api/account/picture")
def own_picture(request: Request):
    data = auth.picture(request.state.user)
    if not data:
        raise HTTPException(404, "There's no picture yet.")
    return Response(base64.b64decode(data), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400, stale-while-revalidate=1209600"})


MENU = ("home", "discover", "calendar", "watchlist", "films", "shows", "sports", "live", "recordings", "night")
UNDER_MORE = ["night"]          # 0.76: starts under More, until someone arranges their own menu


def _menu(user):
    """This person's side menu: the order and what's hidden. Home can be moved but not hidden."""
    with db.conn() as c:
        r = c.execute("SELECT value FROM menus WHERE username=?", (user,)).fetchone()
    try:
        m = json.loads(r["value"]) if r else {}
    except ValueError:
        m = {}
    order = [x for x in m.get("order", []) if x in MENU]
    rows = m.get("rows") if isinstance(m.get("rows"), dict) else {}
    rorder = [x for x in rows.get("order", []) if x in ROWS]
    if rorder and "season" not in rorder:        # added in 0.48: for people who had already moved their rows, after Continue watching
        rorder.insert(rorder.index("continue") + 1 if "continue" in rorder else 0, "season")
    if rorder and "night" not in rorder:         # added in 0.52: after the seasonal row
        rorder.insert(rorder.index("season") + 1, "night")
    if rorder and "sport" not in rorder:         # added in 0.51: after On now
        rorder.insert(rorder.index("onnow") + 1 if "onnow" in rorder else len(rorder), "sport")
    if rorder and "recent" not in rorder:        # added in 0.76: after Continue watching
        rorder.insert(rorder.index("continue") + 1 if "continue" in rorder else 0, "recent")
    hidden = m.get("hidden") or ([] if order else UNDER_MORE)
    return {"order": order + [x for x in MENU if x not in order], "hidden": [x for x in hidden if x in MENU and x != "home"],
            "rows": {"order": rorder + [x for x in ROWS if x not in rorder], "hidden": [x for x in rows.get("hidden", []) if x in ROWS]},
            "look": _look(m.get("look")), "sound": m.get("sound") if m.get("sound") in media.TONES else "normal",
            "trailers": m["trailers"] if m.get("trailers") in (0, 1, 2) and type(m["trailers"]) is int else 0, "advanced": m.get("advanced") is True}


# how Tellynest looks for each person: the first choice of each is the usual one
LOOK = {"theme": ("dark", "light", "black"), "accent": ("#f0a63a", "#a594ff", "#3fd0b6", "#ff8a7a", "#6cb4ff", "#ff8fc8"),
        "posters": ("medium", "small", "large"), "text": ("normal", "large", "xlarge"), "subs": ("box", "shadow", "plain"),
        "calm": (False, True), "icons": (True, False), "ratings": (True, False)}


def _look(x):
    x = x if isinstance(x, dict) else {}
    return {k: x[k] if x.get(k) in v and type(x.get(k)) is type(v[0]) else v[0] for k, v in LOOK.items()}


# the rows on the home page, in their usual order; each person can move and hide them
ROWS = ("banner", "continue", "recent", "season", "night", "because", "watchlist", "onnow", "sport", "newfilms", "newtv", "soon", "rated", "genres")


def _menu_save(user, **part):
    with db.conn() as c:
        r = c.execute("SELECT value FROM menus WHERE username=?", (user,)).fetchone()
        try:
            m = json.loads(r["value"]) if r else {}
        except ValueError:
            m = {}
        c.execute("INSERT OR REPLACE INTO menus VALUES(?,?)", (user, json.dumps((m if isinstance(m, dict) else {}) | part)))


@app.post("/api/account/home")
def own_home_rows(request: Request, order: list[str] = Body(max_length=20), hidden: list[str] = Body(max_length=20)):
    if any(x not in ROWS for x in order + hidden):
        raise HTTPException(400, "Unknown row.")
    _menu_save(request.state.user, rows={"order": list(dict.fromkeys(order)), "hidden": sorted(set(hidden))})
    return _menu(request.state.user)


@app.post("/api/account/look")
def own_look(request: Request, look: dict = Body(embed=True)):
    if len(look) > 20 or any(k not in LOOK or look[k] not in LOOK[k] or type(look[k]) is not type(LOOK[k][0]) for k in look):
        raise HTTPException(400, "Unknown choice.")
    _menu_save(request.state.user, look=_look(look))
    return _menu(request.state.user)


@app.post("/api/account/sound")
def own_sound(request: Request, sound: str = Body(embed=True)):
    """How this person likes the sound. The website asks for it with each film: an Apple TV that doesn't ask keeps its Dolby."""
    if sound not in media.TONES:
        raise HTTPException(400, "Unknown choice.")
    _menu_save(request.state.user, sound=sound)
    return {"sound": sound}


@app.post("/api/account/trailers")
def own_trailers(request: Request, trailers: int = Body(embed=True, ge=0, le=2)):
    """0.70: how many coming-soon trailers this person gets before a film. Nobody gets any until they choose to."""
    _menu_save(request.state.user, trailers=trailers)
    return {"trailers": trailers}


@app.post("/api/account/advanced")
def own_advanced(request: Request, on: bool = Body(embed=True)):
    """0.71: whether this admin sees the technical settings"""
    admin(request)
    _menu_save(request.state.user, advanced=on)
    return {"on": on}


def checklist(c):
    """0.71: what a new install could still do, or None: when it's all done or put away, and on servers from before this"""
    x = settings.get("checklist", c)
    if not x["on"]:
        return None
    done = {"folders": bool(c.execute("SELECT 1 FROM titles LIMIT 1").fetchone()), "live": bool(live.playlist_url()),
            "family": c.execute("SELECT COUNT(*) FROM users WHERE parent IS NULL").fetchone()[0] > 1 or bool(c.execute("SELECT 1 FROM invites LIMIT 1").fetchone()),
            "away": bool(CAST_URL), "info": arrs.host_jobs() or bool(peoplepages.key()) or any(a["key"] for a in arrs.status()["arrs"].values()), "apps": arrs.host_jobs() or any(a["key"] for a in arrs.status()["arrs"].values())}
    left = [{"id": k, "done": v} for k, v in done.items() if k not in x["skip"]]
    return left if any(not i["done"] for i in left) else None


@app.post("/api/setup/checklist")
def checklist_skip(request: Request, skip: str = Body(embed=True, max_length=20)):
    admin(request)
    x = settings.get("checklist")
    _try(settings.save, {"checklist": x | ({"on": 0} if skip == "all" else {"skip": sorted({*x["skip"], skip})})})
    return {"ok": True}


@app.get("/api/title/{tid}/before")
def before_film(tid: int, request: Request):
    """The trailers to show before this film: films that aren't out yet, of the same kind. None at all is fine: nothing else is shown instead."""
    n, child = _menu(request.state.user)["trailers"], request.state.acct.get("maxage") is not None
    with db.conn() as c:
        t = _title(c, tid, request)
        if not t or not n or not t["key"].startswith("film:"):
            return {"trailers": []}
        kinds = set(json.loads(c.execute("SELECT genres FROM titles WHERE id=?", (tid,)).fetchone()["genres"]))
        roots = json.dumps(request.state.acct["libs"])
        soon = c.execute("""SELECT t.id, t.title, t.genres, t.cert, f.id file FROM titles t JOIN files f ON f.title_id=t.id AND f.size>50000 AND f.root IN (SELECT 'soon:' || value FROM json_each(?))
                WHERE t.kind='film' AND t.id<>? AND NOT EXISTS(SELECT 1 FROM files x WHERE x.title_id=t.id AND x.root NOT LIKE '%:%') GROUP BY t.id""", (roots, tid)).fetchall()
    fit = [(len(kinds & set(json.loads(r["genres"]))), secrets.randbelow(1000), r) for r in soon if _age_ok(request, r["cert"]) and (r["cert"] or not child)]        # not rated yet: not for children
    fit = sorted((x for x in fit if x[0]), key=lambda x: x[:2], reverse=True)[:max(n * 2, 3)]              # the closest few, a different one each time
    secrets.SystemRandom().shuffle(fit)
    return {"trailers": [{"id": r["file"], "title": r["title"]} for _, _, r in fit[:n]]}


@app.get("/api/home/season")
def season_rows(request: Request, day: str | None = None):
    """The seasonal rows, when it's the season. An admin can look at another day to check what a season will show."""
    on = None
    if day and request.state.role == "admin":
        try:
            on = datetime.date.fromisoformat(day)
        except ValueError:
            raise HTTPException(400, "A date like 2027-04-01, please.")
    s = seasonal.now(on)
    if not s:
        return {"season": None}
    roots = json.dumps(request.state.acct["libs"])
    with db.conn() as c:
        hide = _hidden(c, request)
        see = {r["id"] for r in c.execute("SELECT id FROM titles t WHERE EXISTS(SELECT 1 FROM files f WHERE f.title_id=t.id AND f.root IN (SELECT value FROM json_each(?)))", (roots,))} - hide
        films, eps = seasonal.films(c, s, see), seasonal.episodes(c, s, see)
    name, epname = seasonal.ROWS[s]
    return {"season": s, "name": name, "films": films, "episodes_name": epname, "episodes": eps}


@app.post("/api/title/{tid}/season")
def season_pick(tid: int, request: Request, season: str = Body(), on: bool | None = Body(None)):
    """An admin puts a title in a season or takes it out; on=None goes back to the rules"""
    admin(request)
    main_profile(request)
    if season not in seasonal.ORDER:
        raise HTTPException(400, "Unknown season.")
    with db.conn() as c:
        t = c.execute("SELECT * FROM titles WHERE id=?", (tid,)).fetchone()
        if not t:
            raise HTTPException(404, "Not in the library.")
        if on is None:
            c.execute("DELETE FROM season_picks WHERE key=? AND season=?", (t["key"], season))
        else:
            c.execute("INSERT OR REPLACE INTO season_picks VALUES(?,?,?)", (t["key"], season, int(on)))
        return {"seasons": seasonal.of_title(c, t)}


@app.get("/api/home/because")
def because_you_watched(request: Request):
    """Up to two rows of titles like the last things this person finished, that they haven't seen"""
    me, roots = request.state.user, json.dumps(request.state.acct["libs"])
    with db.conn() as c:
        hide = _hidden(c, request)
        have = {r["key"]: (r["id"], r["title"]) for r in c.execute("""SELECT id, key, title FROM titles t WHERE EXISTS(
                SELECT 1 FROM files f WHERE f.title_id=t.id AND f.root IN (SELECT value FROM json_each(?)))""", (roots,)) if r["id"] not in hide}
        seen = {r["key"] for r in c.execute("SELECT DISTINCT key FROM progress WHERE username=? AND (done OR pos>=30)", (me,))}
        out = []
        for r in c.execute("SELECT key, MAX(updated) at FROM progress WHERE username=? AND done=1 GROUP BY key ORDER BY at DESC LIMIT 15", (me,)):
            d = c.execute("SELECT similar FROM details WHERE key=?", (r["key"],)).fetchone()
            if r["key"] not in have or not d:
                continue
            like = [have[k][0] for k in dict.fromkeys(json.loads(d["similar"])) if k in have and k != r["key"] and k not in seen]
            if len(like) >= 4:
                out.append({"id": have[r["key"]][0], "title": have[r["key"]][1], "items": like[:20]})
            if len(out) == 2:
                break
    return out


@app.post("/api/account/menu")
def own_menu(request: Request, order: list[str] = Body(max_length=20), hidden: list[str] = Body(max_length=20)):
    if any(x not in MENU for x in order + hidden):
        raise HTTPException(400, "Unknown menu item.")
    _menu_save(request.state.user, order=list(dict.fromkeys(order)), hidden=sorted(set(hidden) - {"home"}))
    return _menu(request.state.user)


@app.post("/api/account/picture")
def own_picture_save(request: Request, picture: str = Body(embed=True, max_length=61_000)):
    return {"picture": _try(auth.set_picture, request.state.user, picture)}


# ---- TVs ----
@app.post("/api/tv/start")
def tv_start(request: Request, name: str = Body("", embed=True, max_length=200)):
    code, secret = _try(auth.pair_start, name, request.client.host if request.client else "", code=503)
    return {"code": code, "secret": secret, "expires": auth.PAIR_SECONDS, "every": 3, "url": f"{URL}/#/tv/{code}" if URL else ""}


@app.post("/api/tv/collect")
def tv_collect(secret: str = Body(embed=True, max_length=100)):
    got = _try(auth.pair_collect, secret, code=410)
    return {"ready": True, "key": got[0], "user": got[1]} if got else {"ready": False}


@app.post("/api/tv/find")
def tv_find(request: Request, code: str = Body(embed=True, max_length=20)):
    return {"name": _try(auth.pair_find, code, request.state.user)}


@app.post("/api/tv/approve")
def tv_approve(request: Request, code: str = Body(embed=True, max_length=20)):
    return {"name": _try(auth.pair_find, code, request.state.user, True)}


@app.get("/api/tvs")
def tv_list(request: Request):
    return auth.tvs(request.state.user)


@app.post("/api/tvs/{rid}/remove")
def tv_remove(rid: int, request: Request):
    _try(auth.tv_remove, request.state.user, rid, code=404)
    return {"ok": True}


@app.get("/api/people")
def people(request: Request):
    admin(request)
    ppl = [p | {"sport": {k: v for k, v in recorder.sport_use(p["username"]).items() if k in ("used", "booked", "limit")}} for p in auth.people()]
    return {"people": ppl, "invites": auth.invites(), "watching": watching_now()}


@app.post("/api/people/{name}")
def person(name: str, request: Request, role: str = Body(), libs: list[str] = Body(), live: bool = Body(), streams: int = Body(),
           record: bool = Body(False)):
    admin(request)
    had = lambda: next(({*p["libs"], *(["live"] if p["live"] else [])} for p in auth.people() if p["username"].lower() == name.lower()), set())
    was = had()
    _try(auth.update, name, role, libs, live, streams, record)
    if was - had():                 # something was taken away: it stops playing now. Any other change leaves them watching (0.76)
        media.stop_user(name)
    return {"ok": True}


@app.post("/api/people/{name}/sport-folder")
def person_sport_folder(name: str, request: Request, gb: int = Body(embed=True, ge=0, le=10_000)):
    """0.58: the size of someone's sports folder, 0 = no limit. Nothing is deleted when it's made smaller."""
    admin(request)
    with db.conn() as c:
        if not c.execute("UPDATE users SET sport_gb=? WHERE username=? AND parent IS NULL", (gb, name)).rowcount:
            raise HTTPException(404, "That account no longer exists.")
    return {"ok": True}


@app.post("/api/people/{name}/password")
def person_password(name: str, request: Request, password: str = Body(embed=True, max_length=200)):
    admin(request)
    _try(auth.set_password, name, password, request.cookies.get(auth.COOKIE))
    mail.changed(name, "own" if name.lower() == request.state.user.lower() else "admin")
    if name.lower() != request.state.user.lower():
        media.stop_user(name)
    return {"ok": True}


@app.post("/api/people/{name}/delete")
def person_delete(name: str, request: Request):
    admin(request)
    if name.lower() == request.state.user.lower():
        raise HTTPException(400, "You can't delete the account you're using.")
    _try(auth.delete, name)
    media.stop_user(name)
    return {"ok": True}


@app.post("/api/invites")
def invite_new(request: Request, note: str = Body("", max_length=60), libs: list[str] = Body(), live: bool = Body(), streams: int = Body(),
               record: bool = Body(False), plex_user: int | None = Body(None)):
    admin(request)
    return {"token": _try(auth.invite, note, libs, live, streams, record, plex_user), "days": auth.INVITE_DAYS}


@app.post("/api/invites/{iid}/delete")
def invite_delete(iid: int, request: Request):
    admin(request)
    with db.conn() as c:
        c.execute("DELETE FROM invites WHERE id=?", (iid,))
    return {"ok": True}


# ---- settings ----
def _played(request, what, tid, season, ep, live_, s):
    """Remember a sitting for Activity. Seeking or changing the sound starts a new stream, so the same thing within 3 hours is the same sitting."""
    try:
        now = int(time.time())
        auth.device_watched(request.state.token, what)
        with db.conn() as c:
            r = c.execute("""SELECT rowid FROM plays WHERE username=? AND what=? AND last>? ORDER BY last DESC LIMIT 1""", (request.state.user, what, now - 3 * 3600)).fetchone()
            if r:
                c.execute("UPDATE plays SET last=?, mode=?, height=? WHERE rowid=?", (now, s.mode or "", s.height or 0, r["rowid"]))
            else:
                c.execute("INSERT INTO plays VALUES(?,?,?,?,?,?,?,?,?,?,?)", (now, now, request.state.user, what, tid, season, ep, int(live_), auth.device_label(request.state.token), s.mode or "", s.height or 0))
                c.execute("DELETE FROM plays WHERE at<?", (now - 90 * 86400,))
    except Exception:
        logging.getLogger("tellynest").exception("activity")         # never stops anything playing


@app.get("/api/settings/activity")
def settings_activity(request: Request):
    admin(request)
    with db.conn() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM plays ORDER BY last DESC, rowid DESC LIMIT 300")]
        since = int(time.time()) - 30 * 86400
        people = [dict(r) for r in c.execute("""SELECT username, COUNT(*) plays, SUM(last-at) secs, SUM(live) live, SUM(mode='copy') direct FROM plays WHERE at>? GROUP BY username ORDER BY plays DESC""", (since,))]
        names = {r["username"].lower(): (f"{r['parent']} › {r['display']}" if r["parent"] else r["username"]) for r in c.execute("SELECT username, parent, display FROM users")}
        gone = [dict(r) for r in c.execute("SELECT * FROM rec_deleted ORDER BY at DESC LIMIT 200")]       # 0.55
    for r in rows + people:
        r["who"] = names.get(r["username"].lower(), r["username"])
    for r in gone:
        r["who"] = names.get(r["username"].lower(), r["username"])
    return {"now": watching_now(), "plays": rows, "people": people, "deleted": gone}


@app.get("/api/settings/health")
def settings_health(request: Request):
    """Gaps in seasons, the same thing more than once, and titles without a picture"""
    admin(request)
    gaps, dupes, nopic = [], [], []
    with db.conn() as c:
        titles = {r["id"]: dict(r) for r in c.execute("SELECT id, key, kind, title, year FROM titles")}
        eps, copies = {}, {}
        for f in c.execute("SELECT title_id, root, season, ep, ep_end, path, size, label FROM files WHERE root NOT LIKE '%:%'"):
            t = titles.get(f["title_id"])
            if not t:
                continue
            if t["kind"] == "show" and f["root"] != "sports" and f["season"] and f["ep"]:          # a league's events aren't numbered without gaps
                eps.setdefault((t["id"], f["season"]), set()).update(range(f["ep"], max(f["ep"], f["ep_end"] or 0) + 1))
            copies.setdefault((t["id"], f["root"], f["season"] or 0, f["ep"] or 0), []).append({"path": f["path"].rsplit("/", 1)[-1], "size": f["size"], "label": f["label"]})
    for (tid, season), have in sorted(eps.items(), key=lambda x: (titles[x[0][0]]["title"].lower(), x[0][1])):
        missing = sorted(set(range(min(have), max(have) + 1)) - have)          # only between ones that are here: early episodes may never have been kept
        if missing:
            gaps.append({"id": tid, "title": titles[tid]["title"], "season": season, "missing": missing[:40], "count": len(missing)})
    for (tid, root, season, ep), l in copies.items():
        if len(l) > 1:
            dupes.append({"id": tid, "title": titles[tid]["title"], "season": season or None, "ep": ep or None, "files": l})
    art = set(os.listdir(os.path.join(db.DATA, "art"))) if os.path.isdir(os.path.join(db.DATA, "art")) else set()
    own = set(os.listdir(os.path.join(db.DATA, "art", "custom"))) if os.path.isdir(os.path.join(db.DATA, "art", "custom")) else set()
    for t in titles.values():
        n = library.art_name(t["key"], "poster")
        if n not in art and n not in own:
            nopic.append({"id": t["id"], "title": t["title"], "year": t["year"]})
    dupes.sort(key=lambda d: d["title"].lower())
    return {"gaps": gaps, "dupes": dupes, "nopic": sorted(nopic, key=lambda t: t["title"].lower())}


def watching_now():
    return [{"sid": s.id, "user": s.user, "what": s.label, "live": s.live, "mode": s.mode, "engine": s.engine, "height": s.height, "began": int(s.began)}
            for s in list(media.sessions.values())]


def watching_cards():
    """The same for the dashboard's cards: the picture, how far in, who, on what, and how much data it takes"""
    devs, now, out = {d["mark"]: d for d in auth.devices("")}, int(time.time()), []
    with db.conn() as c:
        people = {r["username"].lower(): r for r in c.execute("SELECT username, parent, display, picture FROM users")}
        for w in watching_now():
            s = media.sessions.get(w["sid"])
            if not s:
                continue
            u, d, f, v = people.get(s.user.lower()), devs.get(s.device) or {}, s.file or {}, (s.p or {}).get("video") or {}
            w |= {"who": (f"{u['parent']} › {u['display']}" if u["parent"] else u["username"]) if u else s.user, "face": u["picture"] if u else "", "device": d.get("name") or "A browser",
                  "kind": "tv" if d.get("tv") else d.get("kind") or "", "outside": bool(s.outside), "title_id": None, "ep": None, "logo": None, "prog": None, "pos": None, "dur": None}
            if s.live:
                ch = getattr(s, "channel", {})
                p = c.execute("SELECT title, start, stop FROM live_prog WHERE channel=? AND start<=? AND stop>? ORDER BY start DESC LIMIT 1", (ch.get("id"), now, now)).fetchone()
                w |= {"logo": ch.get("logo") or None, "prog": dict(p) if p else None, "rate": round(s.kbps / 1000, 1), "size": s.height, "hdr": bool(getattr(s, "range", ""))}
            else:
                dur = (s.p or {}).get("duration") or 0
                w |= {"title_id": f.get("title_id"), "ep": [f["season"], f["ep"]] if f.get("season") is not None and f.get("ep") else None, "pos": round(s.start if s.pos is None else s.pos), "dur": round(dur),
                      "size": media.size_of(v) if s.mode == "copy" and v else s.height, "hdr": bool(s.mode == "copy" and (v.get("range") or v.get("dv"))),
                      "rate": round((f.get("size") or 0) * 8 / dur / 1e6, 1) if s.mode == "copy" and dur else round((s.kbps or 0) / 1000, 1)}
            out.append(w)
    return out


_gpu = {"at": 0, "is": None}


def graphics():
    """What the graphics card is doing, or None without one. Asked at most every 4 seconds."""
    if time.time() - _gpu["at"] > 4:
        _gpu["at"] = time.time()
        try:
            v = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,utilization.encoder,memory.used,memory.total,temperature.gpu", "--format=csv,noheader,nounits"],
                               capture_output=True, text=True, timeout=4, check=True).stdout.strip().splitlines()[0].split(", ")
            _gpu["is"] = {"name": v[0]} | {k: int(x) if x.isdigit() else None for k, x in zip(("use", "encoder", "used", "total", "temp"), v[1:])}
        except (OSError, subprocess.SubprocessError, IndexError):
            _gpu["is"] = None
    return _gpu["is"]


def lib_rows(c):
    have = {r["root"]: r for r in c.execute("SELECT root, COUNT(*) files, COUNT(DISTINCT title_id) titles, SUM(size) size FROM files WHERE root NOT LIKE '%:%' GROUP BY root")}
    cfg, kinds = settings.get("libs", c), dict(library.ROOTS)
    return [{"id": k, "kind": kinds[k], "name": v["name"], "on": v["on"]} | {x: have[k][x] if k in have else 0 for x in ("files", "titles", "size")} for k, v in cfg.items()]


def _newest(c, root):
    """The last few titles added to one library, for its picture strip in Settings"""
    return [r["title_id"] for r in c.execute("SELECT title_id FROM files WHERE root=? GROUP BY title_id ORDER BY MAX(mtime) DESC, title_id DESC LIMIT 5", (root,))]


@app.get("/api/dashboard")
def dashboard(request: Request):
    admin(request)
    now = int(time.time())
    with db.conn() as c:
        libs = lib_rows(c)
        people = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        off = set(settings.get("hidden", c))
        channels = sum(r["id"] not in off for r in c.execute(f"SELECT id FROM live_channels WHERE id {live.MAIN}"))
        rec = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) n FROM recordings GROUP BY status")}
        todo = checklist(c)
        soon = c.execute("SELECT title, chname, start FROM recordings WHERE status='scheduled' AND stop>? ORDER BY start LIMIT 1", (now,)).fetchone()
    errors = [x for x in (library.state["error"], live.state["error"] if live.playlist_url() else None, backup.state["error"]) if x]
    made, disk = backup.listing(), shutil.disk_usage(library.MEDIA)
    return {"todo": todo, "watching": watching_cards(), "gpu": graphics(), "libs": libs, "people": people, "free": disk.free, "disk": disk.total, "scan": library.state,
            "live": {"channels": channels, "last": live.state["last"]} if live.playlist_url() else None, "recordings": rec, "next": dict(soon) if soon else None,
            "errors": errors, "problems": [p for p in list(problems)[::-1] if "use this setup code" not in p["what"]][:10], "backup": made[0] if made else None, "version": VERSION, "started": STARTED,
            "load": round(os.getloadavg()[0] / (os.cpu_count() or 1) * 100), "ldoctor": ldoctor.summary(), "requests": 0 if arrs.host_jobs() else petitions.waiting()}


@app.get("/api/settings/ldoctor")
def settings_ldoctor(request: Request):
    admin(request)
    s = ldoctor.saved()
    return {"paired": bool(s.get("token")), "url": s.get("url"), "server": s.get("server"), "summary": ldoctor.summary(fresh=True)}


@app.post("/api/settings/ldoctor")
def settings_ldoctor_pair(request: Request, url: str = Body(max_length=300), code: str = Body(max_length=40)):
    admin(request)
    return _try(ldoctor.pair, url, code)


@app.get("/api/settings/ldkey")
def settings_ldkey(request: Request):
    admin(request)
    return ldread.status()


@app.post("/api/settings/ldkey")
def settings_ldkey_make(request: Request):
    admin(request)
    return {"key": ldread.make()}


@app.post("/api/settings/ldkey/remove")
def settings_ldkey_remove(request: Request):
    admin(request)
    ldread.remove()
    return {"ok": True}


# ---------- what Library Doctor reads (its key is checked in guard) ----------
def _has_own(key):
    return os.path.exists(_own_poster(key))


@app.get("/api/ld/info")
def ld_info():
    return ldread.info(VERSION)


@app.get("/api/ld/libraries")
def ld_libraries():
    return {"libraries": ldread.libraries()}


@app.get("/api/ld/items")
def ld_items(library: str, kind: str, start: int = 0, size: int = 1000, show: str = ""):
    if start < 0 or size < 0:
        raise HTTPException(400, "There's no such page.")
    return _try(ldread.items, library, kind, start, size, show or None, None, _has_own)


@app.get("/api/ld/item")
def ld_item(id: str):
    got = _try(ldread.item, id, _has_own)
    if not got:
        raise HTTPException(404)
    return got


@app.post("/api/ld/rescan")
def ld_rescan(id: str = Body("", embed=True, max_length=600)):
    ldread.rescan(id)
    return {"ok": True}


@app.get("/api/settings/alerts")
def settings_alerts(request: Request):
    admin(request)
    s = alerts.saved()
    return {"url": s.get("url"), "on": bool(s.get("token"))}


@app.post("/api/settings/alerts")
def settings_alerts_save(request: Request, url: str = Body(""), token: str = Body("", max_length=200), test: bool = Body(False), off: bool = Body(False)):
    admin(request)
    if off:
        alerts.forget()
        return {"on": False}
    if url:
        _try(alerts.save, url, token)
    if test:
        _try(alerts.send, "Tellynest", "This is a test. Problems with recordings, backups, scans and live TV will show up here.", 5)
    return {"on": True}


@app.post("/api/settings/ldoctor/unlink")
def settings_ldoctor_unlink(request: Request):
    admin(request)
    ldoctor.unlink()
    return {"ok": True}


@app.get("/api/settings")
def settings_read(request: Request):
    admin(request)
    with db.conn() as c:
        _, done, all_ = previews.work()
        return {"previews": {"on": settings.get("previews", c), "done": done, "all": all_, "doing": previews.state["doing"]}, "libs": [x | {"there": os.path.isdir(os.path.join(library.MEDIA, x["id"])), "newest": _newest(c, x["id"])} for x in lib_rows(c)], "scan_hours": settings.get("scan_hours", c), "backup": settings.get("backup", c), "scan": library.state, "backups": backup.listing(),
                "pack": settings.get("pack", c), "convert": settings.get("convert", c), "encode": settings.get("encode", c), "reach": settings.get("reach", c), "encode_usual": settings.DEFAULTS["encode"], "gpu": (graphics() or {}).get("name"), "audio": settings.get("audio", c), "plex_sync": settings.get("plex_sync", c),
                "language_choices": [[k, v[0]] for k, v in auth.LANGS.items()]}


@app.get("/api/settings/plex")
def settings_plex(request: Request):
    admin(request)
    if not plex.available():
        return {"people": None, "accounts": []}
    with db.conn() as c:
        links = [{"username": r["username"], "label": f"{r['parent']} › {r['display']}" if r["parent"] else r["username"], "plex": r["plex"], "at": r["plex_at"], "off": bool(r["plex_off"]), "asked": bool(r["plex_ask"])}
                 for r in c.execute("SELECT username, parent, display, plex, plex_at, plex_off, plex_ask FROM users ORDER BY COALESCE(parent, username) COLLATE NOCASE, parent IS NOT NULL, display")]
    return _try(plex.listing) | {"accounts": [p["username"] for p in auth.people()], "links": links, "sync": settings.get("plex_sync"),
                                 "invited": [i["plex"] for i in auth.invites() if i["plex"] is not None]}


@app.post("/api/settings/plex/link")
def settings_plex_link(request: Request, username: str = Body(max_length=80), plex_user: int | None = Body(None)):
    """Which Plex user an account or profile follows. Linking brings their history over straight away."""
    admin(request)
    _try(plex.link, username, plex_user)
    if plex_user is None:
        return {"added": 0}
    backup.make()
    return {"added": _try(plex.bring, username, plex_user)}


@app.post("/api/settings/plex/sync")
def settings_plex_sync(request: Request):
    admin(request)
    done = _try(plex.sync_all)
    return {"people": len(done), "changed": sum(done.values())}


@app.post("/api/settings/plex")
def settings_plex_bring(request: Request, username: str = Body(max_length=40), plex_user: int = Body()):
    admin(request)
    backup.make()
    return {"added": _try(plex.bring, username, plex_user)}


# Every settings address starts with /api/settings, which a TV's key can't open (TV_MAY).
@app.get("/api/settings/live")
def settings_live(request: Request):
    admin(request)
    url = live.playlist_url()
    return {"address": live.clean(url) if url else None, "last": live.state["last"], "error": live.state["error"], "channels": live.every_channel() if url else [],
            "dvr": settings.get("dvr"), "sport_keep": settings.get("sport_keep"), "streams": settings.get("streams"), "records": recorder.enabled(), "builtin": live.builtin(), "addon": tuner is not None}


@app.post("/api/settings/tunerkit")
def settings_tunerkit(request: Request, address: str = Body(embed=True, max_length=500)):
    admin(request)
    _try(live.set_playlist, address)
    return {"ok": True}


@app.post("/api/settings/guide")
def settings_guide(request: Request):
    admin(request)
    live.refresh()
    if live.state["error"]:
        raise HTTPException(502, live.state["error"])
    return {"ok": True}


with open(os.path.join(HERE, "news.json"), encoding="utf-8") as _f:          # 0.63: What's new on the About page. The first one is this version
    NEWS = json.load(_f)


@app.get("/api/news")
def news(request: Request):
    boss = request.state.role == "admin"
    return [{"version": n["version"], "when": n["when"], "all": n["all"], "admin": n["admin"] if boss else []} for n in NEWS]


@app.get("/api/settings/anywhere")
def anywhere_read(request: Request):
    admin(request)
    return anywhere.overview(CAST_URL)


@app.post("/api/settings/anywhere")
def anywhere_save(request: Request, changes: dict = Body()):
    admin(request)
    _try(anywhere.save, changes)
    return {"ok": True}


@app.post("/api/people/{name}/away")
def person_away(name: str, request: Request, on: bool = Body(embed=True)):
    admin(request)
    _try(anywhere.allow, name, on)
    return {"ok": True}


@app.get("/api/settings/network")
def settings_network(request: Request):
    admin(request)
    return {"url": settings.get("network")["url"], "usual": URL, "you": request.client.host if request.client else "", "away": CAST_URL}


@app.post("/api/settings/test")
def settings_test(request: Request):
    """What the player itself can reach. The page tests its own way to the player."""
    admin(request)

    def reach(url):
        try:
            urllib.request.urlopen(url, timeout=8).close()
        except urllib.error.HTTPError as e:
            return e.code < 500
        except (OSError, ValueError, http.client.HTTPException):
            return False
        return True
    out = [{"name": "Film and TV details (TMDB)", "ok": reach("https://api.themoviedb.org/3/configuration")}]
    if live.playlist_url():
        try:
            with urllib.request.urlopen(live.playlist_url(), timeout=8) as r:
                ok = r.read(7) == b"#EXTM3U"
        except (OSError, ValueError, http.client.HTTPException):
            ok = False
        out.append({"name": "Live TV" if live.builtin() else "Live TV (Tunerkit)", "ok": ok})
    return out


@app.post("/api/settings")
def settings_save(request: Request, changes: dict = Body()):
    admin(request)
    before = set(settings.libs_on())
    if "anywhere" in changes:                       # this one also has to tell the server's job
        _try(anywhere.save, changes.pop("anywhere"))
    _try(settings.save, changes)
    on = set(settings.libs_on())
    for s in list(media.sessions.values()):
        if not s.live and str(s.file.get("root", "")).split(":")[-1] in before - on:
            media.stop(s.id, s.user)
    if on - before:
        threading.Thread(target=library.scan, daemon=True).start()
    return {"ok": True}


@app.get("/api/settings/converting")
def converting_now(request: Request):
    admin(request)
    with db.conn() as c:
        packs = {"used": pack.used(c), "files": c.execute("SELECT count(*) FROM packed WHERE state='ready'").fetchone()[0], "waiting": c.execute("SELECT count(*) FROM packed WHERE state IN ('queued','working')").fetchone()[0], "why": pack.why_not()}
    return {"rows": converting.rows(), "packs": packs, "gpu": graphics(), "load": round(os.getloadavg()[0] / (os.cpu_count() or 1) * 100), "space": converting.space()}


@app.post("/api/settings/converting/test")
def converting_test(request: Request):
    admin(request)
    return _try(converting.test)


@app.post("/api/settings/looks")
def converting_looks(request: Request, another: bool = Body(False, embed=True)):
    admin(request)
    return {"looks": _try(converting.looks, another)}


@app.get("/api/settings/looks/{sample}/{look}.jpg")
def converting_look(sample: str, look: str, request: Request):
    admin(request)
    f = converting.picture(sample, look)
    if not f:
        raise HTTPException(404, "There's no such picture.")
    return FileResponse(f, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400, stale-while-revalidate=1209600"})


@app.get("/api/devices")
def device_list(request: Request):
    """Settings > Connected Devices: everything signed in, and what it's playing now"""
    admin(request)
    now = {s.device: s.label for s in list(media.sessions.values()) if s.device}
    return [d | {"playing": now.get(d.pop("mark"))} for d in auth.devices(request.state.token)]


@app.post("/api/devices/{rid}/name")
def device_name(rid: int, request: Request, name: str = Body(..., embed=True)):
    admin(request)
    _try(auth.device_rename, rid, name)
    return {"ok": True}


@app.post("/api/devices/{rid}/remove")
def device_remove(rid: int, request: Request):
    admin(request)
    _try(auth.device_remove, rid, request.state.token, code=404)
    return {"ok": True}


@app.post("/api/backups")
def backup_make(request: Request):
    admin(request)
    return {"name": backup.make()}


def put_back(data, me):
    for name in _try(backup.restore, data, me):
        media.stop_user(name)
    on = settings.libs_on()
    for s in list(media.sessions.values()):
        if not s.live and s.file.get("root") and s.file["root"].split(":")[-1] not in on:
            media.stop(s.id, s.user)
    threading.Thread(target=library.scan, daemon=True).start()
    return {"ok": True}


@app.post("/api/backups/upload")
async def backup_upload(request: Request):
    admin(request)
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > backup.MAX_FILE:
            raise HTTPException(413, "That file is too big to be a Tellynest backup.")
    return await asyncio.to_thread(put_back, bytes(data), request.state.user)


@app.get("/api/backups/{name}")
def backup_download(name: str, request: Request):
    admin(request)
    return FileResponse(_try(backup.path, name, code=404), media_type="application/gzip", filename="tellynest-" + name)


@app.post("/api/backups/{name}/restore")
def backup_restore(name: str, request: Request):
    admin(request)
    with open(_try(backup.path, name, code=404), "rb") as f:
        return put_back(f.read(), request.state.user)


@app.post("/api/backups/{name}/delete")
def backup_delete(name: str, request: Request):
    admin(request)
    _try(backup.delete, name, code=404)
    return {"ok": True}


@app.post("/api/watching/{sid}/stop")
def watching_stop(sid: str, request: Request):
    admin(request)
    s = media.sessions.get(sid)
    if s:
        media.stop(sid, s.user)
    return {"ok": True}
