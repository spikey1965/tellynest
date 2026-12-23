"""How Tellynest uses the Live TV add-on.

The add-on is the tuner: it reads the providers and guides, matches channels to the guide, and shares one provider
connection between everyone watching a channel. Tellynest's live TV reads it the way it read Tunerkit, over three
addresses on this machine only: the channel list, the guide and each channel's stream. They carry a key made at
start-up and never saved, and answer nothing from another machine.

It is part of every install (0.61.2): with no source set up it opens nothing, and Tellynest shows no live TV.
"""
import asyncio
import hmac
import logging
import os
import re
import secrets
import threading
import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import PlainTextResponse, Response, StreamingResponse

from . import catalog, config, db, outputs
from .proxy import NoStream, manager
from .redact import redact

log = logging.getLogger("tellynest.tnlive")
KEY = secrets.token_urlsafe(24)          # only Tellynest's own ffmpeg and live TV know it
PORT = int(os.environ.get("TELLYNEST_PORT", "8799"))
state = {"why": "", "started": False, "job": None, "log": []}
_jobs = None                             # asyncio queue of (kind, id), made on start


def scrub(text):
    """Provider logins out of anything shown or logged. With no database there are none, and it isn't opened (or made)."""
    if not state["started"] and not config.DB_PATH.exists():
        return text
    try:
        return redact(text)
    except Exception:
        return "(a live TV message was hidden: it may have held a login)"


# ---------------------------------------------------------------- the profile Tellynest reads

def profile_id(c):
    """Tellynest's line-up: the one saved as Tellynest's, else the first, else a new one with every channel."""
    r = c.execute("SELECT value FROM settings WHERE key='tellynest_profile'").fetchone()
    if r and c.execute("SELECT 1 FROM profiles WHERE id=?", (int(r["value"]),)).fetchone():
        return int(r["value"])
    r = c.execute("SELECT id FROM profiles ORDER BY id LIMIT 1").fetchone()
    pid = r["id"] if r else c.execute("""INSERT INTO profiles(name, kind, token, device_id, dummy_epg, audio_aac)
                                         VALUES('Tellynest','generic',?,?,1,1)""", (secrets.token_urlsafe(16), secrets.token_hex(4))).lastrowid
    c.execute("INSERT INTO settings(key,value) VALUES('tellynest_profile',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(pid),))
    return pid


def lineups(c, every=False):
    """0.65: the lists people can switch between, Tellynest's own first: [{id, name, main, on, channels}]. One that is empty, switched off
    or the same as an earlier one isn't offered; every=True (the settings page) leaves out only the empty ones."""
    main = profile_id(c)
    r = c.execute("SELECT value FROM settings WHERE key='lineups_off'").fetchone()
    off = {int(x) for x in re.findall(r"\d+", r["value"])} - {main} if r else set()
    out, seen = [], []
    for p in c.execute("SELECT * FROM profiles ORDER BY id=? DESC, id", (main,)).fetchall():
        ids = {x["id"] for x in outputs.channels_for(c, p)}
        if p["id"] != main and (not ids or not every and (p["id"] in off or ids in seen)):
            continue
        seen.append(ids)
        out.append({"id": p["id"], "name": p["name"], "main": p["id"] == main, "on": p["id"] not in off, "channels": len(ids)})
    return out


def other_lists():
    """[(id, name, channel list text, guide bytes)] for every list but the main one, for live.refresh()"""
    with db.conn() as c:
        got = [(x, dict(c.execute("SELECT * FROM profiles WHERE id=?", (x["id"],)).fetchone())) for x in lineups(c)]
        text = {x["id"]: outputs.m3u(p, outputs.channels_for(c, p), "http://127.0.0.1") for x, p in got if not x["main"]}
    return [(x["id"], x["name"], text.get(x["id"]), None if x["main"] else "".join(outputs.xmltv(x["id"])).encode()) for x, _ in got]


def has_sources():
    if not config.DB_PATH.exists():
        return False
    with db.conn() as c:
        return c.execute("SELECT 1 FROM sources WHERE enabled=1 LIMIT 1").fetchone() is not None


def playlist_url():
    """The address Tellynest's live TV reads, in the same shape as a Tunerkit output's"""
    return f"http://127.0.0.1:{PORT}/o/{KEY}/playlist.m3u"


# ---------------------------------------------------------------- refreshing sources and guides

def enqueue(kind, item_id):
    if _jobs is not None:
        _jobs.put_nowait((kind, item_id))


def add_source(name, kind, url, username="", password="", max_streams=0, hours=24, enabled=True, groups=""):
    """A new provider. Its channels arrive switched off. Used by the page, and by "Connect Sportarr" (0.61)."""
    with db.conn() as c:
        sid = c.execute("""INSERT INTO sources(name, kind, url, username, password, max_streams, refresh_hours, enabled, keep_groups)
                           VALUES(?,?,?,?,?,?,?,?,?)""", (name, kind, url, username, password, max_streams, hours, int(enabled), groups)).lastrowid
    loop = state.get("loop")
    if loop:
        loop.call_soon_threadsafe(enqueue, "source", sid)
    return sid


def add_guide(name, url, hours=24):
    """A new XMLTV guide, unless that address is there already"""
    with db.conn() as c:
        if c.execute("SELECT 1 FROM epg_sources WHERE url=?", (url,)).fetchone():
            return None
        gid = c.execute("INSERT INTO epg_sources(name, url, refresh_hours, enabled) VALUES(?,?,?,1)", (name, url, hours)).lastrowid
    if loop := state.get("loop"):
        loop.call_soon_threadsafe(enqueue, "epg", gid)
    return gid


async def _worker():
    while True:
        kind, item_id = await _jobs.get()
        state["job"] = (kind, item_id)
        try:
            fn = {"source": catalog.refresh_source, "epg": catalog.refresh_epg,
                  "automap": lambda _: f"{_automap()} channels matched to the guide"}[kind]
            msg = await asyncio.to_thread(fn, item_id)
            state["log"].insert(0, {"at": int(time.time()), "kind": kind, "id": item_id, "ok": True, "msg": msg})
        except Exception as e:
            state["log"].insert(0, {"at": int(time.time()), "kind": kind, "id": item_id, "ok": False, "msg": scrub(str(e))[:300]})
        finally:
            del state["log"][30:]
            state["job"] = None


def _automap():
    with db.conn() as c:
        return catalog.automap(c)


async def _scheduler():
    while True:
        try:
            if has_sources():
                for job in await asyncio.to_thread(catalog.due_jobs):
                    enqueue(*job)
        except Exception as e:
            log.warning("live TV refresh check: %s", scrub(str(e))[:200])
        await asyncio.sleep(300)


async def start():
    """At Tellynest's start. The schedule opens no provider while there are no sources."""
    global _jobs
    try:
        await asyncio.to_thread(db.init)
    except Exception as e:                       # films and shows must still work when only the tuner's file is broken
        state["why"] = "The tuner's file (tuner.db) couldn't be opened. The server's log says why."
        log.warning("live TV tuner didn't start: %s", str(e)[:200])
        return False
    state["why"] = ""
    from . import importer
    await asyncio.to_thread(importer.tidy, True)                # an upload left behind by a restart
    await asyncio.to_thread(db.load_config)
    with db.conn() as c:
        profile_id(c)
    await manager.start()
    _jobs = asyncio.Queue()
    for t in (_worker(), _scheduler()):
        asyncio.get_running_loop().create_task(t)
    state["loop"] = asyncio.get_running_loop()
    state["started"] = True
    return True


async def stop():
    if state["started"]:
        await manager.stop()


# ---------------------------------------------------------------- the three addresses, on this machine only

router = APIRouter()


def _ours(request, key):
    host = request.client.host if request.client else ""
    if not state["started"] or host not in ("127.0.0.1", "::1") or "x-tellynest-outside" in request.headers or not hmac.compare_digest(key, KEY):
        raise HTTPException(404)


def _profile():
    with db.conn() as c:
        return dict(c.execute("SELECT * FROM profiles WHERE id=?", (profile_id(c),)).fetchone())


@router.get("/o/{key}/playlist.m3u")
def out_m3u(request: Request, key: str):
    _ours(request, key)
    p = _profile()
    with db.conn() as c:
        chans = outputs.channels_for(c, p)
    return Response(outputs.m3u(p, chans, f"http://127.0.0.1:{PORT}"), media_type="audio/x-mpegurl")


@router.get("/o/{key}/epg.xml.gz")
def out_epg(request: Request, key: str):
    _ours(request, key)
    return StreamingResponse(outputs.gzip_chunks(outputs.xmltv(_profile()["id"], base=f"http://127.0.0.1:{PORT}")), media_type="application/gzip")


EXTRA = None          # set by Tellynest 0.56: cid -> True for a switched-off channel an admin opened from Sports search


def _visible(pid, cid):
    if EXTRA and EXTRA(cid):
        with db.conn() as c:
            if c.execute("SELECT 1 FROM channels ch WHERE ch.id=? AND EXISTS(SELECT 1 FROM channel_streams cs WHERE cs.channel_id=ch.id)", (cid,)).fetchone():
                return True
    with db.conn() as c:
        if _in(c, pid, cid):
            return True
        return any(_in(c, x["id"], cid) for x in lineups(c) if not x["main"])


def _in(c, pid, cid):
    p = c.execute("SELECT * FROM profiles WHERE id=?", (pid,)).fetchone()
    q = """SELECT 1 FROM channels ch WHERE ch.id=:c AND ch.enabled=1
           AND ch.id NOT IN (SELECT channel_id FROM profile_hidden WHERE profile_id=:p)"""
    if not p["all_groups"]:
        q += " AND ch.group_title IN (SELECT group_title FROM profile_groups WHERE profile_id=:p)"
    return c.execute(q, {"c": cid, "p": pid}).fetchone() is not None


class _Channel(StreamingResponse):
    """A viewer who goes while a piece is being sent leaves feed() paused, and its own clean-up then waits for the garbage collector.
    Leaving here gives the provider's connection back straight away (leaving twice does no harm)."""
    def __init__(self, s, q):
        super().__init__(manager.feed(s, q), media_type="video/mp2t", headers={"Cache-Control": "no-store"})
        self.viewer = (s, q)

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            manager.leave(*self.viewer)


@router.get("/s/{key}/{cid:int}.ts")
async def out_stream(request: Request, key: str, cid: int):
    _ours(request, key)
    p = await asyncio.to_thread(_profile)
    if not await asyncio.to_thread(_visible, p["id"], cid):
        raise HTTPException(404, "unknown channel")
    from . import transcode
    v = p["transcode"] if p["transcode"] in transcode.PRESETS else ("aac" if p["audio_aac"] else "")
    try:
        s, q = await manager.join(cid, "Tellynest", v, p["audio_lang"] if v else "")
    except NoStream as e:
        return PlainTextResponse(f"Channel unavailable: {scrub(str(e))}", status_code=503)
    return _Channel(s, q)
