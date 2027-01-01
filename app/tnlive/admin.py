"""Settings › Live TV & DVR for the built-in tuner: sources, guides and channels. Admins at home only.

Saved logins are never sent back: a source shows only its address's server, and whether a login is saved."""
import asyncio
import os
import threading
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from . import addon, catalog, db, guides as free_guides, importer, matching, skyq
from .proxy import manager

KINDS = ("m3u", "xtream")


def _host(url):
    try:
        u = urlsplit(url or "")
        return f"{u.scheme}://{u.hostname}" + (f":{u.port}" if u.port else "") if u.hostname else ("a file" if url else "")
    except ValueError:
        return ""


def _unhide_in_tellynest(cid):
    """Tellynest's own hidden list (from the Tunerkit days) mustn't keep a channel hidden that was just switched on"""
    from tellynest import settings
    off = settings.get("hidden")
    if cid in off:
        settings.save({"hidden": [x for x in off if x != cid]})


def _tell_tellynest():
    """Channel and guide changes reach Tellynest's own lists straight away when it's using the built-in tuner"""
    from tellynest import live
    if live.builtin():
        threading.Thread(target=live.refresh, daemon=True).start()


def _shown(c):
    """(SQL, args) for 'Tellynest shows this channel': switched on, not hidden in Tellynest's line-up, and in its groups if it picks some"""
    pid = addon.profile_id(c)
    p = c.execute("SELECT all_groups FROM profiles WHERE id=?", (pid,)).fetchone()
    sql = "(ch.enabled=1 AND ch.id NOT IN (SELECT channel_id FROM profile_hidden WHERE profile_id=:pid)"
    if not p["all_groups"]:
        sql += " AND ch.group_title IN (SELECT group_title FROM profile_groups WHERE profile_id=:pid)"
    return sql + ")", {"pid": pid}


def make_router(admin):
    """admin(request) is Tellynest's check: it refuses anyone but an admin at home."""
    r = APIRouter(prefix="/api/tuner")

    def need(request: Request):
        admin(request)

    def ready(request: Request):
        admin(request)
        if not addon.state["started"]:
            raise HTTPException(503, "The built-in tuner isn't running. The server's log says why.")

    @r.get("", dependencies=[Depends(need)])
    def read():
        from tellynest import live
        out = {"why": addon.state["why"], "running": addon.state["started"], "builtin": live.builtin()}
        if not addon.state["started"]:
            return out
        with db.conn() as c:
            src = [{"id": s["id"], "name": s["name"], "kind": s["kind"], "server": _host(s["url"]), "login": bool(s["username"]),
                    "enabled": bool(s["enabled"]), "max": s["max_streams"], "in_use": manager.in_use(s["id"]), "hours": s["refresh_hours"],
                    "last": s["last_refresh"], "error": addon.scrub(s["last_error"]) if s["last_error"] else None, "streams": s["stream_count"],
                    "expires": catalog.expiry(s["info"]), "groups": s["keep_groups"]}
                   for s in c.execute("SELECT * FROM sources WHERE kind!='manual' ORDER BY id")]
            have = {g["url"] for g in c.execute("SELECT url FROM epg_sources")}
            sky_undo = (skyq.undo_from(c) or {}).get("at")
            guides = [{"id": g["id"], "name": g["name"], "server": _host(g["url"]), "enabled": bool(g["enabled"]), "hours": g["refresh_hours"],
                       "last": g["last_refresh"], "error": addon.scrub(g["last_error"]) if g["last_error"] else None,
                       "channels": g["channel_count"], "programmes": g["programme_count"]}
                      for g in c.execute("SELECT * FROM epg_sources ORDER BY id")]
            lists = addon.lineups(c, every=True)
            on, a = _shown(c)
            n = c.execute(f"""SELECT COUNT(*) total, SUM({on}) shown, SUM({on} AND ch.epg_xml_id IS NOT NULL) guided FROM channels ch
                              WHERE EXISTS(SELECT 1 FROM channel_streams cs WHERE cs.channel_id=ch.id)""", a).fetchone()
        job = addon.state["job"]
        return out | {"sources": src, "guides": guides, "channels": {"total": n["total"] or 0, "on": n["shown"] or 0, "guided": n["guided"] or 0},
                      "undo": importer.undo_from(), "lists": lists, "sky_undo": sky_undo, "free": [{"country": k, "guides": [{"name": n, "url": u, "have": u in have} for n, u in l]} for k, l in free_guides.GUIDES], "busy": f"{job[0]} {job[1]}" if job else None, "log": addon.state["log"][:8]}

    @r.post("/use", dependencies=[Depends(ready)])
    def use(builtin: bool = Body(embed=True)):
        from tellynest import live
        try:
            live.use_builtin(builtin)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"builtin": live.builtin()}

    def said(fn, *a):
        try:
            return fn(*a)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @r.post("/lists/{lid}", dependencies=[Depends(ready)])
    def list_change(lid: int, name: str | None = Body(None, max_length=40), on: bool | None = Body(None), main: bool = Body(False)):
        """0.65: a country's list: its name, whether people can pick it, or make it the main one"""
        with db.conn() as c:
            known = {x["id"]: x for x in addon.lineups(c, every=True)}
            if lid not in known:
                raise HTTPException(404, "That list has gone.")
            if name is not None:
                if not name.strip():
                    raise HTTPException(400, "Give it a name.")
                c.execute("UPDATE profiles SET name=? WHERE id=?", (name.strip(), lid))
            if on is False and (main or known[lid]["main"]):
                raise HTTPException(400, "The main list is always shown.")
            off = {i for i, x in known.items() if not x["on"]}
            if on is not None:
                off = off - {lid} if on else off | {lid}
            if main:
                off -= {lid}
                c.execute("INSERT INTO settings(key, value) VALUES('tellynest_profile', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(lid),))
            c.execute("INSERT INTO settings(key, value) VALUES('lineups_off', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (",".join(map(str, sorted(off))),))
        _tell_tellynest()
        return {"ok": True}

    @r.post("/import/file", dependencies=[Depends(ready)])
    async def import_file(request: Request):
        """A Tunerkit backup, kept on the server until it's used. Says what's in it; nothing changes yet."""
        size = int(request.headers.get("content-length") or 0) if (request.headers.get("content-length") or "0").isdigit() else 0
        if size > importer.MAX_FILE:
            raise HTTPException(413, "That file is too big to be a Tunerkit backup.")
        said(importer.room_for, size)
        token, path = importer.new_file()
        got, ok = 0, False
        try:
            with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                async for part in request.stream():
                    if not got and not part.startswith(b"SQLite format 3"[:len(part)]):
                        raise HTTPException(400, "That isn't a Tunerkit backup. In Tunerkit, go to Settings, Backups, and download the .db file.")
                    got += len(part)
                    if got > importer.MAX_FILE:
                        raise HTTPException(413, "That file is too big to be a Tunerkit backup.")
                    await asyncio.to_thread(f.write, part)
            out = await asyncio.to_thread(said, importer.look, token)
            ok = True
            return out
        finally:
            if not ok:
                path.unlink(missing_ok=True)

    @r.post("/import", dependencies=[Depends(ready)])
    def import_go(token: str = Body(max_length=40), lineup: int = Body()):
        return said(importer.bring, token, lineup)

    @r.post("/import/undo", dependencies=[Depends(ready)])
    def import_undo():
        return said(importer.undo)

    @r.post("/sources", dependencies=[Depends(ready)])
    def source_save(id: int | None = Body(None), name: str = Body(max_length=60), kind: str = Body("m3u"), url: str = Body("", max_length=2000),
                    username: str = Body("", max_length=200), password: str = Body("", max_length=200), max_streams: int = Body(0, ge=0, le=50),
                    hours: int = Body(24, ge=1, le=168), enabled: bool = Body(True), groups: str = Body("", max_length=600)):
        if kind not in KINDS or not name.strip():
            raise HTTPException(400, "Give it a name, and choose M3U or Xtream.")
        new, guide, on = id is None, False, False
        with db.conn() as c:
            if new:
                if not url.strip():
                    raise HTTPException(400, "Add the playlist or server address.")
                id = c.execute("""INSERT INTO sources(name, kind, url, username, password, max_streams, refresh_hours, enabled, keep_groups)
                                  VALUES(?,?,?,?,?,?,?,?,?)""", (name.strip(), kind, url.strip(), username, password, max_streams, hours, int(enabled), groups)).lastrowid
            else:
                old = c.execute("SELECT * FROM sources WHERE id=?", (id,)).fetchone()
                if not old:
                    raise HTTPException(404, "That source has gone.")
                # a blank address or login keeps the saved one: they're never sent to the page
                c.execute("""UPDATE sources SET name=?, url=?, username=?, password=?, max_streams=?, refresh_hours=?, enabled=?, keep_groups=?
                             WHERE id=?""", (name.strip(), url.strip() or old["url"], username or old["username"], password or old["password"],
                                             max_streams, hours, int(enabled), groups, id))
        addon.enqueue("source", id)
        if new:
            from .parsers import xtream
            if kind == "xtream" and username:                     # an Xtream provider's guide goes with its login: no need to ask for it
                guide = bool(addon.add_guide(name.strip()[:54] + " guide", xtream.guide_url(url.strip(), username, password), hours))
            from tellynest import live
            if on := enabled and not live.playlist_url():         # no live TV yet: it comes from here now
                live.use_builtin(True)
        return {"id": id, "guide": guide, "on": on}

    @r.post("/sources/{sid}/refresh", dependencies=[Depends(ready)])
    def source_refresh(sid: int):
        addon.enqueue("source", sid)
        return {"ok": True}

    @r.post("/sources/{sid}/delete", dependencies=[Depends(ready)])
    def source_delete(sid: int):
        with db.conn() as c:
            c.execute("DELETE FROM sources WHERE id=?", (sid,))
            c.execute("DELETE FROM channels WHERE enabled=0 AND NOT EXISTS (SELECT 1 FROM channel_streams cs WHERE cs.channel_id=channels.id)")
            left = c.execute("SELECT 1 FROM sources WHERE kind!='manual' LIMIT 1").fetchone()
        from tellynest import live
        if not left and live.builtin():                            # the last one went: no live TV, rather than an empty page
            live.use_builtin(False)
        _tell_tellynest()
        return {"ok": True}

    @r.post("/guides", dependencies=[Depends(ready)])
    def guide_save(id: int | None = Body(None), name: str = Body(max_length=60), url: str = Body("", max_length=2000),
                   hours: int = Body(24, ge=1, le=168), enabled: bool = Body(True)):
        if not name.strip():
            raise HTTPException(400, "Give the guide a name.")
        with db.conn() as c:
            if id is None:
                if not url.strip():
                    raise HTTPException(400, "Add the guide's address.")
                id = c.execute("INSERT INTO epg_sources(name, url, refresh_hours, enabled) VALUES(?,?,?,?)", (name.strip(), url.strip(), hours, int(enabled))).lastrowid
            elif not c.execute("UPDATE epg_sources SET name=?, url=COALESCE(NULLIF(?, ''), url), refresh_hours=?, enabled=? WHERE id=?",
                               (name.strip(), url.strip(), hours, int(enabled), id)).rowcount:
                raise HTTPException(404, "That guide has gone.")
        addon.enqueue("epg", id)
        return {"id": id}

    @r.post("/guides/free", dependencies=[Depends(ready)])
    async def guide_free(url: str = Body(embed=True, max_length=300)):
        """0.76: one of the free guides on our own list, by its address. Channels without a guide are matched to it once it's been read"""
        if url not in free_guides.KNOWN:
            raise HTTPException(400, "That guide isn't on the list.")
        gid = addon.add_guide(free_guides.name_for(url), url)
        if gid is None:
            raise HTTPException(400, "You already have that guide.")
        return {"id": gid, "name": free_guides.name_for(url)}

    @r.post("/guides/{gid}/refresh", dependencies=[Depends(ready)])
    def guide_refresh(gid: int):
        addon.enqueue("epg", gid)
        return {"ok": True}

    @r.post("/guides/{gid}/delete", dependencies=[Depends(ready)])
    def guide_delete(gid: int):
        with db.conn() as c:
            c.execute("UPDATE channels SET epg_source_id=NULL, epg_xml_id=NULL, epg_manual=0 WHERE epg_source_id=?", (gid,))
            c.execute("DELETE FROM epg_sources WHERE id=?", (gid,))
        _tell_tellynest()
        return {"ok": True}

    @r.get("/groups", dependencies=[Depends(ready)])
    def groups():
        with db.conn() as c:
            on, a = _shown(c)
            rows = c.execute(f"""SELECT COALESCE(ch.group_title, '') g, COUNT(*) total, SUM({on}) shown FROM channels ch
                                 WHERE EXISTS(SELECT 1 FROM channel_streams cs WHERE cs.channel_id=ch.id)
                                 GROUP BY 1 ORDER BY SUM({on}) = 0, g COLLATE NOCASE""", a).fetchall()
        return [{"group": x["g"], "total": x["total"], "on": x["shown"] or 0} for x in rows]

    @r.post("/groups", dependencies=[Depends(ready)])
    def group_change(group: str = Body(max_length=300), action: str = Body(), start: int = Body(0, ge=0, le=10**6)):
        with db.conn() as c:
            on, a = _shown(c)
            ids = [x["id"] for x in c.execute("""SELECT id FROM channels WHERE COALESCE(group_title, '')=?
                                                 AND EXISTS(SELECT 1 FROM channel_streams cs WHERE cs.channel_id=channels.id)""", (group,))]
            if not ids:
                raise HTTPException(404, "That group has gone.")
            pid = addon.profile_id(c)
            if action in ("on", "off"):
                c.executemany("UPDATE channels SET enabled=? WHERE id=?", [(int(action == "on"), i) for i in ids])
                c.executemany("DELETE FROM profile_hidden WHERE profile_id=? AND channel_id=?", [(pid, i) for i in ids])
                if action == "on":
                    catalog.automap(c)
                msg = f"{len(ids)} channels in {group or 'no group'} switched {action}."
            elif action == "number":
                if not start:
                    raise HTTPException(400, "Give the first number.")
                a["g"] = group
                rows = c.execute(f"""SELECT ch.id FROM channels ch WHERE COALESCE(ch.group_title, '')=:g AND {on}
                                     ORDER BY ch.number IS NULL, ch.number, ch.name COLLATE NOCASE""", a).fetchall()
                c.executemany("UPDATE channels SET number=? WHERE id=?", [(start + n, x["id"]) for n, x in enumerate(rows)])
                msg = f"Numbered {len(rows)} channels from {start}."
            else:
                raise HTTPException(400, "Unknown change.")
        if action == "on":
            from tellynest import settings
            off = settings.get("hidden")
            if set(off) & set(ids):
                settings.save({"hidden": [x for x in off if x not in set(ids)]})
        _tell_tellynest()
        return {"msg": msg}

    @r.post("/skyq/check", dependencies=[Depends(ready)])
    def sky_check():
        """0.76: read Sky's own channel list and say which numbers would change. Nothing is changed here"""
        note = None
        try:
            skyq.fetch()
        except ValueError as e:
            note = str(e)
        with db.conn() as c:
            p = skyq.plan(c, _shown(c))
        if not p:
            raise HTTPException(502, f"{note} Try again later. Nothing has changed.")
        return p | {"note": note}

    @r.post("/skyq/apply", dependencies=[Depends(ready)])
    def sky_apply(sig: str = Body(embed=True, max_length=40)):
        with db.conn() as c:
            try:
                n = skyq.apply(c, _shown(c), sig)
            except ValueError as e:
                raise HTTPException(409, str(e)) from None
        _tell_tellynest()
        return {"changed": n}

    @r.post("/skyq/undo", dependencies=[Depends(ready)])
    def sky_undo():
        with db.conn() as c:
            try:
                n, left = skyq.undo(c)
            except ValueError as e:
                raise HTTPException(400, str(e)) from None
        _tell_tellynest()
        return {"changed": n, "left": left}

    @r.get("/channels", dependencies=[Depends(ready)])
    def channels(q: str = "", show: str = "on", start: int = 0, group: str | None = None):
        with db.conn() as c:
            on, args = _shown(c)
            where = ["EXISTS(SELECT 1 FROM channel_streams cs WHERE cs.channel_id=ch.id)"]
            if show == "on":
                where.append(on)
            elif show == "noguide":
                where.append(f"{on} AND ch.epg_xml_id IS NULL")
            elif show == "off":
                where.append(f"NOT {on}")
            if group is not None:
                where.append("COALESCE(ch.group_title, '')=:group")
                args["group"] = group
            if q.strip():
                where.append("(ch.name LIKE :q OR ch.group_title LIKE :q)")
                args["q"] = f"%{q.strip()[:60]}%"
            args["start"] = max(0, start)
            sql = f"""SELECT ch.id, ch.name, ch.number, ch.group_title, {on} enabled, ch.epg_manual, e.display_name guide, g.name guide_from
                      FROM channels ch LEFT JOIN epg_channels e ON e.source_id=ch.epg_source_id AND e.xml_id=ch.epg_xml_id
                      LEFT JOIN epg_sources g ON g.id=ch.epg_source_id WHERE {' AND '.join(where)}
                      ORDER BY ch.number IS NULL, ch.number, ch.name COLLATE NOCASE LIMIT 201 OFFSET :start"""
            rows = [dict(x) for x in c.execute(sql, args)]
        return {"rows": rows[:200], "more": len(rows) > 200}

    @r.post("/channels/{cid}", dependencies=[Depends(ready)])
    def channel_change(cid: int, enabled: bool | None = Body(None), number: float | None = Body(None, ge=0, le=99999), clear_number: bool = Body(False),
                       name: str | None = Body(None, max_length=80)):
        with db.conn() as c:
            if not c.execute("SELECT 1 FROM channels WHERE id=?", (cid,)).fetchone():
                raise HTTPException(404, "That channel has gone.")
            if enabled is not None:
                # one switch: on means Tellynest shows it, so it also comes out of the line-up's hidden list
                c.execute("UPDATE channels SET enabled=? WHERE id=?", (int(enabled), cid))
                c.execute("DELETE FROM profile_hidden WHERE profile_id=? AND channel_id=?", (addon.profile_id(c), cid))
                if enabled:
                    _unhide_in_tellynest(cid)
            if number is not None or clear_number:
                c.execute("UPDATE channels SET number=? WHERE id=?", (None if clear_number else number, cid))
            if name and name.strip():
                c.execute("UPDATE channels SET name=?, name_manual=1 WHERE id=?", (name.strip(), cid))
            if enabled:
                catalog.automap(c)          # a channel just switched on gets its guide if one matches
        _tell_tellynest()
        return {"ok": True}

    @r.get("/guide-search", dependencies=[Depends(ready)])
    def guide_search(q: str):
        k = matching.key(q or "")
        if not k:
            return []
        with db.conn() as c:
            rows = c.execute("""SELECT e.source_id, e.xml_id, e.display_name, g.name guide FROM epg_channels e JOIN epg_sources g ON g.id=e.source_id
                                WHERE g.enabled=1 AND (e.match_key LIKE ? OR e.display_name LIKE ?) ORDER BY length(e.display_name) LIMIT 40""",
                             (f"%{k}%", f"%{q.strip()[:60]}%")).fetchall()
            now = int(time.time())
            out = []
            for x in rows:
                p = c.execute("SELECT title FROM programmes WHERE source_id=? AND xml_id=? AND start<=? AND stop>? LIMIT 1", (x["source_id"], x["xml_id"], now, now)).fetchone()
                out.append(dict(x) | {"now": p["title"] if p else None})
        return out

    @r.post("/channels/{cid}/guide", dependencies=[Depends(ready)])
    def channel_guide(cid: int, source_id: int | None = Body(None), xml_id: str | None = Body(None, max_length=200), clear: bool = Body(False)):
        with db.conn() as c:
            if clear:
                c.execute("UPDATE channels SET epg_source_id=NULL, epg_xml_id=NULL, epg_manual=1 WHERE id=?", (cid,))     # left without: not re-matched
            else:
                if not c.execute("SELECT 1 FROM epg_channels WHERE source_id=? AND xml_id=?", (source_id, xml_id)).fetchone():
                    raise HTTPException(404, "That guide listing has gone.")
                c.execute("UPDATE channels SET epg_source_id=?, epg_xml_id=?, epg_manual=1 WHERE id=?", (source_id, xml_id, cid))
        _tell_tellynest()
        return {"ok": True}

    return r
