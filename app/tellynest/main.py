"""Tellynest: the web server and its JSON API. Everything except the login page needs an account."""
import base64
import hashlib
import asyncio
import json
import logging
import mimetypes
import os
import re
import shutil
import subprocess
import threading
import http.client
import urllib.error
import urllib.request
import time
from collections import deque
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from . import auth, backup, db, discover, library, live, media, plex, previews, recorder, settings

VERSION = "0.31.0"
URL = os.environ.get("TELLYNEST_URL", "").rstrip("/")          # the https address, for invite links and phones
mimetypes.add_type("application/manifest+json", ".webmanifest")
HERE = os.path.dirname(__file__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
_stop = threading.Event()
STARTED = int(time.time())
problems = deque(maxlen=30)


class Problems(logging.Handler):
    """Keeps the latest warnings for the dashboard, without addresses: those can hold passwords."""
    def emit(self, r):
        try:
            text = re.sub(r"\w+://\S+", "(address)", r.getMessage())
            problems.append({"at": int(r.created), "what": " ".join(text.split())[:300], "bad": r.levelno >= logging.ERROR})
        except Exception:
            pass


logging.getLogger("tellynest").addHandler(Problems(logging.WARNING))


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


@asynccontextmanager
async def lifespan(_):
    db.init()
    media.sweep()
    threading.Thread(target=media.tend_forever, args=(_stop,), daemon=True).start()
    threading.Thread(target=_scan_loop, daemon=True).start()
    threading.Thread(target=live.refresh_forever, args=(_stop,), daemon=True).start()
    threading.Thread(target=backup.run_forever, args=(_stop,), daemon=True).start()
    threading.Thread(target=recorder.run_forever, args=(_stop,), daemon=True).start()
    threading.Thread(target=previews.run_forever, args=(_stop,), daemon=True).start()
    if os.environ.get("CUDA_CACHE_PATH"):
        threading.Thread(target=media.warm, daemon=True).start()
    yield
    _stop.set()
    recorder.shutdown()
    media.stop_all()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
OPEN = {"/", "/health", "/api/login", "/api/invite/check", "/api/invite/accept", "/sw.js", "/api/tv/start", "/api/tv/collect"}
# What a TV's key is good for: browsing and playing. Never accounts, invites, passwords or approving another TV.
TV_MAY = re.compile(r"/hls/.+|/api/(library|person|logout|live|recordings|languages|discover|calendar)|/api/(title|watchlist|art|play|live|recordings|rules|beat|stop|progress|watched|subs|continue|discover)/.+")


OUTSIDE = "x-tellynest-outside"         # the entrance for visitors from the internet always adds this, so it can't be left off
HOME_ONLY = re.compile(r"/health|/api/tv/(start|collect)")


def highest(request):
    """The best quality this visitor may have: 0 is no limit. Away from home it's 1080p, so 4K doesn't fill the broadband."""
    q = settings.get("convert")["quality"]
    return min(q or 1080, 1080) if request.state.outside else q


def this_device(request):
    """The same for everything one phone, browser or TV plays. Not its key, only a mark made from it."""
    return hashlib.sha256((request.state.token or "").encode()).hexdigest()[:16]


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    if request.method not in ("GET", "HEAD"):
        origin = request.headers.get("origin")
        if origin and urlparse(origin).netloc != request.headers.get("host"):
            return PlainTextResponse("Cross-site request refused", status_code=403)
    request.state.user = None
    out = request.state.outside = OUTSIDE in request.headers
    if out and HOME_ONLY.fullmatch(path):
        return JSONResponse({"detail": "This only works at home."}, status_code=404)
    if path not in OPEN and not path.startswith("/static/"):
        kind, _, key = request.headers.get("authorization", "").partition(" ")
        token = request.state.token = key.strip() if kind.lower() == "bearer" else request.cookies.get(auth.COOKIE)
        acct = await asyncio.to_thread(auth.session_user, token)
        if not acct:
            return JSONResponse({"detail": "Please sign in."}, status_code=401)
        if acct["tv"] and not TV_MAY.fullmatch(path):
            return JSONResponse({"detail": "Do this on your phone or computer."}, status_code=403)
        if out:                         # nobody is an admin from outside, whatever their account says
            acct["role"] = "viewer"
        request.state.user, request.state.role, request.state.acct = acct["username"], acct["role"], acct
    r = await call_next(request)
    r.headers.setdefault("X-Content-Type-Options", "nosniff")
    r.headers.setdefault("Referrer-Policy", "same-origin")
    r.headers.setdefault("X-Frame-Options", "DENY")
    r.headers.setdefault("Content-Security-Policy", "default-src 'self'; img-src 'self' data: http: https:; media-src 'self' blob:; "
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
def login(request: Request, username: str = Body(max_length=40), password: str = Body(max_length=200)):
    try:
        token = auth.login(username, password, request.client.host if request.client else "", auth.device(request.headers.get("user-agent", "")), request.state.outside)
    except ValueError as e:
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
        found = discover.items()
        more = [discover.card(found[k]) for k in keys if k not in ids and k in found]      # saved from Discover, not in the library yet
    mine = _own_posters()
    for t in titles:
        k = t.pop("key")
        t["watched"] = k in done_films
        t["poster"] = f"/api/art/{t['id']}/poster" + (f"?v={mine[k]}" if k in mine else "")
    return {"titles": titles, "soon": soon, "continue": cont[:20], "watchlist": saved, "watchlist_more": more, "menu": _menu(request.state.user), "languages": request.state.acct["languages"], "language_choices": [[k, v[0]] for k, v in auth.LANGS.items()],
            "scan": library.state if request.state.role == "admin" else {"running": library.state["running"]}, "user": request.state.user, "picture": auth.picture_mark(auth.picture(request.state.user)),
            "names": {k: v["name"] for k, v in settings.get("libs").items()}, "role": request.state.role, "version": VERSION, "url": settings.get("network")["url"] or URL, "most": highest(request),
            "live": request.state.acct["live"] and bool(live.playlist_url()),
            "record": request.state.acct["record"] and recorder.enabled()}


def _file(c, fid, request):
    if fid < 0:                 # a recording
        r = recorder.as_file(c, -fid, request.state.user, request.state.role == "admin")
        if not r:
            raise HTTPException(404, "That recording is no longer there.")
        return r
    f = c.execute("SELECT f.*, t.key, t.title, t.kind FROM files f JOIN titles t ON t.id=f.title_id WHERE f.id=?", (fid,)).fetchone()
    if not f or f["root"].split(":")[-1] not in request.state.acct["libs"]:        # the same answer either way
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
        if not t or not files:
            raise HTTPException(404, "Not in the library.")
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
    more = {"cast": cast, "extras": [{"id": i, "name": n} for n, i in reversed(extras.items())], "similar": [have[k] for k in like if k in have][:16],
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
                         "fanart": f"/api/art/{tid}/fanart", "own_poster": bool(ver)}


@app.get("/api/person")
def person_page(name: str, request: Request):
    """Everything in this person's libraries with that actor."""
    with db.conn() as c:
        rows = [dict(r) for r in c.execute("""SELECT t.id, p.name, p.role, p.photo FROM people_in p JOIN titles t ON t.key=p.key WHERE p.name=? AND EXISTS(
                SELECT 1 FROM files WHERE title_id=t.id AND root IN (SELECT value FROM json_each(?))) GROUP BY t.id ORDER BY t.year DESC""",
                                            (name, json.dumps(request.state.acct["libs"])))]
    if not rows:
        raise HTTPException(404, "Nothing with that person in your library.")
    return {"name": rows[0]["name"], "photo": next((r["photo"] for r in rows if r["photo"]), ""), "titles": [{"id": r["id"], "role": r["role"]} for r in rows]}


def _title(c, tid, request, soon=False):
    roots = request.state.acct["libs"]
    return c.execute("SELECT key FROM titles WHERE id=? AND EXISTS(SELECT 1 FROM files WHERE title_id=titles.id AND root IN (SELECT value FROM json_each(?)))",
                     (tid, json.dumps(roots + ["soon:" + r for r in roots] if soon else roots))).fetchone()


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
    try:
        raw = base64.b64decode(picture, validate=True)
    except ValueError:
        raw = b""
    if not raw.startswith(b"\xff\xd8\xff") or len(raw) > 1_000_000:
        raise HTTPException(400, "That picture can't be used. Try another one.")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".part", "wb") as f:
        f.write(raw)
    os.replace(p + ".part", p)
    return {"ok": True}


@app.get("/api/art/{tid}/{what}")
def art(tid: int, what: str, request: Request):
    if what not in ("poster", "fanart", "wide") and not re.fullmatch(r"s\d{1,4}|e\d{1,4}x\d{1,4}", what):          # s1, s2: a season's own poster
        raise HTTPException(404)
    with db.conn() as c:
        t = _title(c, tid, request, soon=True)
    p = t and os.path.join(db.DATA, "art", library.art_name(t["key"], what))
    if t and what == "poster" and os.path.exists(own := _own_poster(t["key"])):
        p = own
    if not p or not os.path.exists(p):
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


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


@app.post("/api/play/{fid}")
def play(fid: int, request: Request, start: float = Body(0, ge=0), quality: str = Body("auto"), audio: int | None = Body(None),
         hevc: bool = Body(False), hevc10: bool = Body(False), hdr: bool | None = Body(None), dv: bool = Body(False), surround: bool = Body(False), replaces: str | None = Body(None)):
    with db.conn() as c:
        f = _file(c, fid, request)
    if not os.path.exists(f["path"]):
        raise HTTPException(404, "That file has moved. Rescan the library.")
    try:
        mine, p0 = f, media.probe(f)
        caps, lang = {"hevc": hevc, "hevc10": hevc10, "hdr": hdr is not False, "dv": dv, "surround": surround}, request.state.acct["languages"]["audio"]
        track = media.pick_audio(p0["audio"], audio, lang)
        f, p, quality, use = _best_copy(mine, p0, quality, caps, track, audio is not None, lang, request)
        s = media.start(request.state.user, f, p, quality, caps, use, start, replaces, request.state.acct["streams"], lang, highest(request), this_device(request))
        f = mine            # the place, the subtitles and the sound list all belong to the file that was asked for
        s.label = f["title"] + (f" S{f['season']} E{f['ep']}" if f["kind"] == "show" else "")
    except media.CantPlay as e:
        raise HTTPException(415, str(e))
    except media.Busy as e:
        raise HTTPException(503, str(e))
    def known(lang):                # Film.en.forced.srt, and now and then Film.forced.en.srt
        return next((x for x in lang.split(".") if media.language(x)), lang.split(".")[0])
    subs = [{"id": f"f{i}", "name": lang, "lang": known(lang), "forced": "forced" in lang.lower().split("."), "deaf": bool({"sdh", "cc", "hi"} & set(lang.lower().split(".")[1:]))} for i, (_, lang) in enumerate(media.sidecars(f["path"]))]
    subs += [{"id": f"e{x['index']}", "lang": x["lang"], "forced": x["forced"] or "forced" in x["title"].lower(), "deaf": bool(re.search(r"\b(sdh|cc|hearing)\b", x["title"], re.I)),
              "name": " ".join(filter(None, [x["lang"], x["title"], "(forced)" if x["forced"] and "forced" not in x["title"].lower() else ""])) or "Subtitle"}
             for x in p0["subs"]]
    want = request.state.acct["languages"]
    first = None if f["kind"] == "trailer" else media.pick_subs(subs, track["lang"] if track else "", want["subs"], want["sublang"])
    v = p["video"]
    sheets, intro, credits = previews.known(mine)
    # a device that says whether it shows HDR gets the front page that names the kind of picture
    front = hdr is not None and s.mode == "copy" and v["codec"] == "hevc"
    kind = ("dv" if s.dv else {"pq": "hdr10", "hlg": "hlg"}.get(v.get("range"))) if s.mode == "copy" else None
    return {"sid": s.id, "url": f"/hls/{s.id}/{'master' if front else 'index'}.m3u8", "range": kind, "fps": v.get("fps") or 0, "width": v["w"] if s.mode == "copy" else 0, "offset": s.start, "sub": first,
            "size": media.size_of(v) if s.mode == "copy" else min(s.height, media.size_of(v)), "need": media.pace(mine, p0),
            "best": min(media.size_of(p0["video"]), highest(request) or 9999), "sound": media.sound_name(s.audio, s.surround),
            "previews": sheets, "intro": intro, "credits": credits,
            "duration": p["duration"], "mode": s.mode,
            "engine": s.engine, "height": s.height, "audio": track["index"] if track else None, "subs": subs,
            "audios": [{"index": a["index"], "name": " ".join(filter(None, [a["lang"], a["title"], f"{a['ch']} ch"]))} for a in p0["audio"]]}


@app.get("/api/play/{fid}/sheet/{n}")
def preview_sheet(fid: int, n: int, request: Request):
    with db.conn() as c:
        f = _file(c, fid, request)
    path = os.path.join(previews.folder(previews.name(f)), f"{n}.jpg") if fid > 0 else ""
    if not os.path.isfile(path):
        raise HTTPException(404, "There's no picture for that.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@app.get("/hls/{sid}/{name}")
def hls(sid: str, name: str, request: Request):
    s = media.get(sid, request.state.user)
    m = re.fullmatch(r"(?:index|master)\.m3u8|init\.mp4|s(\d{5})\.m4s", name)
    if not s or not m:
        raise HTTPException(404)
    s.touched = time.time()
    path = os.path.join(s.dir, name)
    if m[1]:
        s.want = int(m[1])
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
            if request.state.acct["tv"] and s.mode == "copy":
                # Apple TV wants one longest-piece value that never changes, but in a copied picture it can grow. Say 20
                # from the start, with plenty listed the first time, because it also sets how often the list is read again.
                end = time.time() + 5
                while text.count("#EXTINF") < 12 and "ENDLIST" not in text and time.time() < end:
                    time.sleep(0.1)
                    text = read()
                text = re.sub(r"(TARGETDURATION:)(\d+)", lambda m: m[1] + str(max(20, int(m[2]))), text)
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
def live_list(request: Request):
    live_allowed(request)
    return live.channels(request.state.user)


@app.get("/api/live/guide")
def live_grid(request: Request, start: int = 0):
    live_allowed(request)
    return live.grid(start)


@app.get("/api/live/{cid}/guide")
def live_guide(cid: int, request: Request):
    live_allowed(request)
    d = recorder.schedule(cid)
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
    _try(recorder.book, request.state.user, channel, start, series)
    return {"ok": True}


def _own(c, table, rid, request):
    r = c.execute(f"SELECT username FROM {table} WHERE id=?", (rid,)).fetchone()
    if not r or not (request.state.role == "admin" or r["username"].lower() == request.state.user.lower()):
        raise HTTPException(404, "That isn't there any more.")


@app.post("/api/recordings/{rid}/remove")
def recording_remove(rid: int, request: Request):
    may_record(request)
    with db.conn() as c:
        _own(c, "recordings", rid, request)
    recorder.remove(rid)
    return {"ok": True}


@app.post("/api/rules/{rid}/remove")
def rule_remove(rid: int, request: Request):
    may_record(request)
    with db.conn() as c:
        _own(c, "rec_rules", rid, request)
        r = c.execute("SELECT channel, title FROM rec_rules WHERE id=?", (rid,)).fetchone()
        c.execute("DELETE FROM rec_rules WHERE id=?", (rid,))
        c.execute("UPDATE recordings SET status='cancelled' WHERE status='scheduled' AND channel=? AND title=?", tuple(r))
    return {"ok": True}


@app.post("/api/live/{cid}/play")
def live_play(cid: int, request: Request, quality: str = Body("auto"), replaces: str | None = Body(None),
              audio: int | None = Body(None), surround: bool = Body(False), hdr: bool = Body(False)):
    live_allowed(request)
    try:
        s = live.start(request.state.user, cid, quality, replaces, request.state.acct["streams"], audio, surround, request.state.acct["languages"]["audio"], this_device(request), hdr)
    except media.CantPlay as e:
        raise HTTPException(415, str(e))
    except media.Busy as e:
        raise HTTPException(503, str(e))
    v = live.known_video(cid) or {}
    return {"sid": s.id, "url": f"/hls/{s.id}/{'master' if s.range else 'index'}.m3u8", "height": s.height, "engine": s.engine,
            "range": {"pq": "hdr10", "hlg": "hlg"}.get(s.range), "fps": v.get("fps") or 0, "width": v.get("w") or 0} | s.sounds()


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
    return {"alive": bool(s)}


@app.post("/api/stop/{sid}")
def stop(sid: str, request: Request):
    media.stop(sid, request.state.user)
    return {"ok": True}


@app.post("/api/progress/{fid}")
def progress(fid: int, request: Request, pos: float = Body(ge=0), dur: float = Body(gt=0), sid: str | None = Body(None)):
    """Also the heartbeat that keeps a paused video's session alive."""
    s = media.get(sid, request.state.user) if sid else None
    if s:
        s.touched = time.time()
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


@app.post("/api/watchlist/{tid}")
def watchlist(tid: int, request: Request, on: bool = Body(embed=True)):
    with db.conn() as c:
        t = _title(c, tid, request, soon=True)
        if not t:
            raise HTTPException(404, "That's no longer in the library.")
        if on:
            c.execute("INSERT OR IGNORE INTO watchlist VALUES(?,?,?)", (request.state.user, t["key"], int(time.time())))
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
    found = discover.data()
    inrows = {i["key"] for r in found["rows"] for i in r["items"]}
    extra = list({i["key"]: i for i in found.get("calendar", []) if i["key"] not in inrows}.values())      # films and series only on the Calendar
    keys = list(inrows | {i["key"] for i in extra})
    with db.conn() as c:
        have = {r["key"]: r["id"] for r in c.execute("""SELECT id, key FROM titles t WHERE key IN (SELECT value FROM json_each(?))
                   AND EXISTS(SELECT 1 FROM files WHERE title_id=t.id AND root IN (SELECT value FROM json_each(?)))""", (json.dumps(keys), json.dumps(request.state.acct["libs"])))}
        saved = {r["key"] for r in c.execute("SELECT key FROM watchlist WHERE username=?", (request.state.user,))}
        asked = {r["key"]: dict(r) for r in c.execute("SELECT key, state, note FROM requests")}
    may = request.state.role == "admin" and not request.state.acct["tv"]
    def one(i):
        r = asked.get(i["key"]) if may else None
        return discover.card(i) | {"id": have.get(i["key"]), "saved": i["key"] in saved,
                                   "request": {"state": r["state"], "said": discover.STATES[r["state"]], "note": r["note"]} if r else None}
    return {"rows": [{"name": r["name"], "items": [one(i) for i in r["items"]]} for r in found["rows"]], "more": [one(i) for i in extra],
            "made": found.get("made", 0), "may_request": may}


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


@app.get("/api/discover/art/{name}")
def discover_art(name: str):
    p = discover.art_path(name)
    if not p or not os.path.isfile(p):
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


@app.post("/api/discover/watchlist")
def discover_watchlist(request: Request, key: str = Body(max_length=40), on: bool = Body()):
    if key not in discover.items():
        raise HTTPException(404, "That's no longer in Discover.")
    with db.conn() as c:
        if on:
            c.execute("INSERT OR IGNORE INTO watchlist VALUES(?,?,?)", (request.state.user, key, int(time.time())))
        else:
            c.execute("DELETE FROM watchlist WHERE username=? AND key=?", (request.state.user, key))
    return {"ok": True}


@app.post("/api/discover/request")
def discover_request(request: Request, key: str = Body(embed=True, max_length=40)):
    """Admins only, and only at home: outside, nobody is an admin."""
    admin(request)
    i = discover.items().get(key)
    if not i:
        raise HTTPException(404, "That's no longer in Discover.")
    with db.conn() as c:
        r = discover.request(c, request.state.user, i)
    return {"state": r["state"], "said": discover.STATES[r["state"]]}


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


@app.get("/api/subs/{fid}/{sub}")
def subs(fid: int, sub: str, request: Request, offset: float = 0):
    m = re.fullmatch(r"([fe])(\d{1,4})", sub)
    if not m:
        raise HTTPException(404)
    with db.conn() as c:
        f = _file(c, fid, request)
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
    return Response(media.to_vtt(text, offset), media_type="text/vtt")


# ---- people ----
def _try(fn, *a, code=400):
    try:
        return fn(*a)
    except ValueError as e:
        raise HTTPException(code, str(e))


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


@app.post("/api/account/password")
def own_password(request: Request, current: str = Body(max_length=200), new: str = Body(max_length=200)):
    _try(auth.verify, request.state.user, current, request.client.host if request.client else "", request.state.outside)
    _try(auth.set_password, request.state.user, new, request.cookies.get(auth.COOKIE))
    return {"ok": True}


@app.get("/api/account/picture")
def own_picture(request: Request):
    data = auth.picture(request.state.user)
    if not data:
        raise HTTPException(404, "There's no picture yet.")
    return Response(base64.b64decode(data), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


MENU = ("home", "discover", "calendar", "watchlist", "films", "shows", "sports", "live", "recordings")


def _menu(user):
    """This person's side menu: the order and what's hidden. Home can be moved but not hidden."""
    with db.conn() as c:
        r = c.execute("SELECT value FROM menus WHERE username=?", (user,)).fetchone()
    try:
        m = json.loads(r["value"]) if r else {}
    except ValueError:
        m = {}
    order = [x for x in m.get("order", []) if x in MENU]
    return {"order": order + [x for x in MENU if x not in order], "hidden": [x for x in m.get("hidden", []) if x in MENU and x != "home"]}


@app.post("/api/account/menu")
def own_menu(request: Request, order: list[str] = Body(max_length=20), hidden: list[str] = Body(max_length=20)):
    if any(x not in MENU for x in order + hidden):
        raise HTTPException(400, "Unknown menu item.")
    with db.conn() as c:
        c.execute("INSERT OR REPLACE INTO menus VALUES(?,?)", (request.state.user, json.dumps({"order": list(dict.fromkeys(order)), "hidden": sorted(set(hidden) - {"home"})})))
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
    return {"people": auth.people(), "invites": auth.invites(), "watching": watching_now()}


@app.post("/api/people/{name}")
def person(name: str, request: Request, role: str = Body(), libs: list[str] = Body(), live: bool = Body(), streams: int = Body(),
           record: bool = Body(False)):
    admin(request)
    _try(auth.update, name, role, libs, live, streams, record)
    media.stop_user(name)           # so a library that was taken away stops playing now
    return {"ok": True}


@app.post("/api/people/{name}/password")
def person_password(name: str, request: Request, password: str = Body(embed=True, max_length=200)):
    admin(request)
    _try(auth.set_password, name, password, request.cookies.get(auth.COOKIE))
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
def watching_now():
    return [{"sid": s.id, "user": s.user, "what": s.label, "live": s.live, "mode": s.mode, "engine": s.engine, "height": s.height, "began": int(s.began)}
            for s in list(media.sessions.values())]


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


@app.get("/api/dashboard")
def dashboard(request: Request):
    admin(request)
    now = int(time.time())
    with db.conn() as c:
        libs = lib_rows(c)
        people = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        off = set(settings.get("hidden", c))
        channels = sum(r["id"] not in off for r in c.execute("SELECT id FROM live_channels"))
        rec = {r["status"]: r["n"] for r in c.execute("SELECT status, COUNT(*) n FROM recordings GROUP BY status")}
        soon = c.execute("SELECT title, chname, start FROM recordings WHERE status='scheduled' AND stop>? ORDER BY start LIMIT 1", (now,)).fetchone()
    errors = [x for x in (library.state["error"], live.state["error"] if live.playlist_url() else None, backup.state["error"]) if x]
    made = backup.listing()
    return {"watching": watching_now(), "gpu": graphics(), "libs": libs, "people": people, "free": shutil.disk_usage(library.MEDIA).free, "scan": library.state,
            "live": {"channels": channels, "last": live.state["last"]} if live.playlist_url() else None, "recordings": rec, "next": dict(soon) if soon else None,
            "errors": errors, "problems": list(problems)[::-1][:10], "backup": made[0] if made else None, "version": VERSION, "started": STARTED,
            "load": round(os.getloadavg()[0] / (os.cpu_count() or 1) * 100)}


@app.get("/api/settings")
def settings_read(request: Request):
    admin(request)
    with db.conn() as c:
        _, done, all_ = previews.work()
        return {"previews": {"on": settings.get("previews", c), "done": done, "all": all_, "doing": previews.state["doing"]}, "libs": lib_rows(c), "scan_hours": settings.get("scan_hours", c), "backup": settings.get("backup", c), "scan": library.state, "backups": backup.listing(),
                "convert": settings.get("convert", c), "gpu": (graphics() or {}).get("name")}


@app.get("/api/settings/plex")
def settings_plex(request: Request):
    admin(request)
    if not plex.available():
        return {"people": None, "accounts": []}
    return _try(plex.listing) | {"accounts": [p["username"] for p in auth.people()], "invited": [i["plex"] for i in auth.invites() if i["plex"] is not None]}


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
            "dvr": settings.get("dvr"), "streams": settings.get("streams"), "records": recorder.enabled()}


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


@app.get("/api/settings/network")
def settings_network(request: Request):
    admin(request)
    return {"url": settings.get("network")["url"], "usual": URL, "you": request.client.host if request.client else ""}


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
        out.append({"name": "Live TV (Tunerkit)", "ok": ok})
    return out


@app.post("/api/settings")
def settings_save(request: Request, changes: dict = Body()):
    admin(request)
    before = set(settings.libs_on())
    _try(settings.save, changes)
    on = set(settings.libs_on())
    for s in list(media.sessions.values()):
        if not s.live and str(s.file.get("root", "")).split(":")[-1] in before - on:
            media.stop(s.id, s.user)
    if on - before:
        threading.Thread(target=library.scan, daemon=True).start()
    return {"ok": True}


@app.get("/api/devices")
def device_list(request: Request):
    admin(request)
    return auth.devices(request.state.token)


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
