"""The Live TV add-on inside Tellynest: starting, its addresses, keeping logins secret, sharing a provider connection."""
import asyncio
import logging
import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tnlive import addon, config, db
from tnlive.proxy import NoStream, manager


@pytest.fixture()
def keyed(data):
    addon.state.update(why="", started=False)
    return data


def test_starts_on_every_install(keyed, monkeypatch):
    """No key needed. With no source set up there's no live TV, and nothing is opened"""
    from tellynest import db as mdb, live
    monkeypatch.setattr(mdb, "DATA", str(keyed))
    monkeypatch.setattr(manager, "start", _nothing); monkeypatch.setattr(addon, "_worker", _nothing); monkeypatch.setattr(addon, "_scheduler", _nothing)

    async def go():
        assert await addon.start() is True
        await asyncio.sleep(0)
    asyncio.run(go())
    assert addon.state["started"] and not addon.has_sources() and live.playlist_url() is None
    addon.state.update(started=False, loop=None)


async def _nothing(*a):
    pass


def test_a_broken_tuner_file_says_so(keyed, monkeypatch):
    def bad(): raise OSError("disk")
    monkeypatch.setattr(db, "init", bad)
    assert asyncio.run(addon.start()) is False and not addon.state["started"] and "tuner.db" in addon.state["why"]


def _app():
    a = FastAPI()
    a.include_router(addon.router)
    return a


def _channel(c, name="BBC One", url="http://upstream.test/1.ts", source=None, number=1):  # noqa
    sid = source or c.execute("INSERT INTO sources(name, kind, url, max_streams) VALUES('P','m3u','x',1)").lastrowid
    st = c.execute("INSERT INTO streams(source_id, ext_id, name, url) VALUES(?,?,?,?)", (sid, name, name, url)).lastrowid
    ch = c.execute("INSERT INTO channels(name, match_key, enabled, number, created) VALUES(?,?,1,?,0)", (name, name.lower(), number)).lastrowid
    c.execute("INSERT INTO channel_streams VALUES(?,?,0)", (ch, st))
    return sid, ch


def test_addresses_answer_this_machine_only(keyed, monkeypatch):
    addon.state["started"] = True
    with db.conn() as c:
        _channel(c)
        addon.profile_id(c)
    path = f"/o/{addon.KEY}/playlist.m3u"
    assert TestClient(_app()).get(path).status_code == 404                                  # another machine
    here = TestClient(_app(), client=("127.0.0.1", 5000))
    assert here.get(path).status_code == 200 and "BBC One" in here.get(path).text
    assert here.get("/o/wrong-key/playlist.m3u").status_code == 404
    assert here.get(path, headers={"x-tellynest-outside": "1"}).status_code == 404           # came in from the internet
    assert here.get(f"/o/{addon.KEY}/epg.xml.gz").status_code == 200
    for p in (f"/o/{addon.KEY}/epg.xml.gz", f"/s/{addon.KEY}/1.ts"):                          # the guide and the streams too, now that every install has them
        assert TestClient(_app()).get(p).status_code == 404
        assert here.get(p.replace(addon.KEY, "wrong")).status_code == 404
        assert here.get(p, headers={"x-tellynest-outside": "1"}).status_code == 404
    addon.state["started"] = False
    assert here.get(path).status_code == 404                                                # not running: nothing answers


def test_logins_never_shown(keyed):
    with db.conn() as c:
        c.execute("INSERT INTO sources(name, kind, url, username, password) VALUES('P','xtream','http://prov.test','bob99','s3cretpw')")
    text = addon.scrub("failed http://prov.test/live/bob99/s3cretpw/1.ts?token=abc: login bob99 / s3cretpw refused")
    assert "bob99" not in text and "s3cretpw" not in text and "abc" not in text
    from tellynest import main                                   # and the dashboard's warnings list scrubs them too
    main.problems.clear()
    logging.getLogger("tellynest.tnlive.test").warning("source P: bob99 s3cretpw failed")
    assert main.problems and "s3cretpw" not in main.problems[-1]["what"] and "bob99" not in main.problems[-1]["what"]


def test_viewers_share_one_connection(keyed, monkeypatch):
    hits = []

    async def handler(request):
        hits.append(str(request.url))

        async def body():
            for _ in range(200):
                yield b"\x47" * 188 * 10
                await asyncio.sleep(0.01)
        return httpx.Response(200, headers={"content-type": "video/mp2t"}, content=body())

    with db.conn() as c:
        sid, a = _channel(c, "One", "http://upstream.test/1.ts")
        _, b = _channel(c, "Two", "http://upstream.test/2.ts", source=sid, number=2)
    monkeypatch.setattr(config, "LINGER", 0.1)

    async def run():
        manager.transport = httpx.MockTransport(handler)
        await manager.start()
        try:
            s1, q1 = await manager.join(a, "first")
            s2, q2 = await manager.join(a, "second")
            assert s1 is s2 and len(hits) == 1                       # two viewers, one provider connection
            assert (await q1.get())[:1] == b"\x47" and (await q2.get())[:1] == b"\x47"
            with pytest.raises(NoStream, match="all 1 connections in use"):
                await manager.join(b, "third")                       # the account allows one at a time
            manager.leave(s1, q1); manager.leave(s2, q2)
            await asyncio.sleep(0.5)
            s3, q3 = await manager.join(b, "third")                  # free again once nobody watches
            assert len(hits) == 2
            manager.leave(s3, q3)
        finally:
            await manager.stop()
            manager.sessions.clear()
            manager.transport = None
    asyncio.run(run())


def test_settings_api(keyed, monkeypatch):
    from fastapi import HTTPException as E
    from tnlive import admin as tadmin
    from tellynest import live, settings
    who = {"admin": True}

    def gate(request):
        if not who["admin"]:
            raise E(403, "admins only")
    a = FastAPI(); a.include_router(tadmin.make_router(gate)); cl = TestClient(a)
    monkeypatch.setattr(live, "builtin", lambda: False)
    from tellynest import db as mdb; monkeypatch.setattr(mdb, "DATA", str(keyed))
    saved = {"hidden": [3]}
    monkeypatch.setattr(settings, "get", lambda k, c=None: list(saved[k]))
    monkeypatch.setattr(settings, "save", lambda d: saved.update(d))
    monkeypatch.setattr(addon, "enqueue", lambda *a: None)
    assert cl.get("/api/tuner").json()["running"] is False
    assert cl.post("/api/tuner/sources", json={"name": "P", "url": "http://x"}).status_code == 503     # not running: nothing to set up
    addon.state.update(started=True)
    r = cl.post("/api/tuner/sources", json={"name": "Prov", "kind": "xtream", "url": "http://prov.test:8080", "username": "bob99", "password": "s3cretpw", "max_streams": 2})
    sid = r.json()["id"]
    page = cl.get("/api/tuner").text
    assert "bob99" not in page and "s3cretpw" not in page and "http://prov.test:8080" in page
    cl.post("/api/tuner/sources", json={"id": sid, "name": "Prov 2", "kind": "xtream", "max_streams": 2})       # blank login and address keep the saved ones
    with db.conn() as c:
        s = c.execute("SELECT * FROM sources WHERE id=?", (sid,)).fetchone()
        assert (s["name"], s["url"], s["username"], s["password"]) == ("Prov 2", "http://prov.test:8080", "bob99", "s3cretpw")
        _, one = _channel(c, "One", source=sid)
        _, two = _channel(c, "Two", source=sid, number=2)
        _, three = _channel(c, "Three", source=sid, number=3)
        pid = addon.profile_id(c)
        c.execute("INSERT INTO profile_hidden VALUES(?,?)", (pid, two))
    names = lambda show: [x["name"] for x in cl.get(f"/api/tuner/channels?show={show}").json()["rows"]]
    assert names("on") == ["One", "Three"] and names("off") == ["Two"]                # hidden in Tellynest's line-up counts as off
    assert cl.get("/api/tuner").json()["channels"] == {"total": 3, "on": 2, "guided": 0}
    cl.post(f"/api/tuner/channels/{two}", json={"enabled": True})
    cl.post(f"/api/tuner/channels/{one}", json={"enabled": False})
    assert names("on") == ["Two", "Three"] and names("off") == ["One"]
    cl.post(f"/api/tuner/channels/{three}", json={"enabled": True})
    assert saved["hidden"] == []                                                    # Tellynest's old hidden list let it go too
    cl.post(f"/api/tuner/channels/{three}", json={"number": 7.5}); assert names("on") == ["Two", "Three"]
    who["admin"] = False
    assert cl.get("/api/tuner").status_code == 403 and cl.get("/api/tuner/channels").status_code == 403


def test_stopped_tuner_leaves_tellynest_alone(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path); monkeypatch.setattr(config, "DB_PATH", tmp_path / "tuner.db")
    addon.state.update(why="", started=False)
    from tellynest import main
    main.problems.clear()
    logging.getLogger("tellynest.library").warning("scan of http://x/y?k=1 failed")
    assert main.problems and main.problems[-1]["what"] == "scan of (address) failed"
    assert not (tmp_path / "tuner.db").exists()


def test_groups(keyed, monkeypatch):
    from tnlive import admin as tadmin
    from tellynest import live, settings
    a = FastAPI(); a.include_router(tadmin.make_router(lambda r: None)); cl = TestClient(a)
    monkeypatch.setattr(live, "builtin", lambda: False)
    saved = {"hidden": []}
    monkeypatch.setattr(settings, "get", lambda k, c=None: list(saved[k])); monkeypatch.setattr(settings, "save", lambda d: saved.update(d))
    addon.state.update(started=True)
    with db.conn() as c:
        sid, x = _channel(c, "Sky Sports 1", number=None)
        _, y = _channel(c, "Sky Sports 2", source=sid, number=None)
        _, z = _channel(c, "BBC One", source=sid, number=1)
        c.execute("UPDATE channels SET group_title='Sports' WHERE id IN (?,?)", (x, y))
        c.execute("UPDATE channels SET enabled=0 WHERE id IN (?,?)", (x, y))
        c.execute("INSERT INTO profile_hidden VALUES(?,?)", (addon.profile_id(c), y))
    g = {r["group"]: r for r in cl.get("/api/tuner/groups").json()}
    assert g["Sports"]["on"] == 0 and g["Sports"]["total"] == 2 and g[""]["on"] == 1
    assert "2 channels" in cl.post("/api/tuner/groups", json={"group": "Sports", "action": "on"}).json()["msg"]
    assert {r["group"]: r["on"] for r in cl.get("/api/tuner/groups").json()}["Sports"] == 2          # hidden one came back too
    cl.post("/api/tuner/groups", json={"group": "Sports", "action": "number", "start": 501})
    assert [(r["name"], r["number"]) for r in cl.get("/api/tuner/channels?show=all&group=Sports").json()["rows"]] == [("Sky Sports 1", 501), ("Sky Sports 2", 502)]
    cl.post("/api/tuner/groups", json={"group": "Sports", "action": "off"})
    assert [r["name"] for r in cl.get("/api/tuner/channels?show=on").json()["rows"]] == ["BBC One"]
    assert cl.post("/api/tuner/groups", json={"group": "Nope", "action": "on"}).status_code == 404


def test_guide_survives_changing_threads(data):
    """The web server steps through the guide on whichever worker is free: it must not stop halfway"""
    import threading
    from tnlive import addon, db, outputs
    with db.conn() as c:
        pid = addon.profile_id(c)
    gen, out, errs = outputs.xmltv(pid), [], []          # each piece on a new thread, as the web server may do

    end, alive = threading.Event(), []

    def step(stepped):
        try:
            out.append(next(gen, None))
        except Exception as e:
            errs.append(e); out.append(None)
        stepped.set(); end.wait()             # stays alive, so the next step gets a different thread
    for _ in range(50):
        stepped = threading.Event(); t = threading.Thread(target=step, args=(stepped,)); t.start(); alive.append(t); stepped.wait()
        if out[-1] is None:
            break
    end.set(); [t.join() for t in alive]
    assert errs == []
    text = "".join(x for x in out if x)
    assert text.startswith("<?xml") and text.rstrip().endswith("</tv>")


def test_first_source_by_hand_turns_live_tv_on(keyed, monkeypatch):
    """Typed in Settings: live TV comes on, an Xtream provider's guide comes along, and deleting the last source turns it off again"""
    from tnlive import admin as tadmin
    from tellynest import db as mdb, live
    monkeypatch.setattr(mdb, "DATA", str(keyed)); monkeypatch.setattr(live, "refresh", lambda: None); monkeypatch.setattr(addon, "enqueue", lambda *a: None)
    addon.state.update(started=True, loop=None)
    a = FastAPI(); a.include_router(tadmin.make_router(lambda r: None)); cl = TestClient(a); new = "/api/tuner/sources"
    assert live.playlist_url() is None
    x = cl.post(new, json={"name": "X", "kind": "xtream", "url": "http://prov.test:80", "username": "u r", "password": "p/w"}).json()
    assert x["on"] and x["guide"] and live.builtin()
    with db.conn() as c: assert [g["url"].split("?")[1] for g in c.execute("SELECT url FROM epg_sources")] == ["username=u%20r&password=p%2Fw"]
    m = cl.post(new, json={"name": "M", "kind": "m3u", "url": "http://prov.test/list.m3u"}).json(); assert not m["on"] and not m["guide"]
    assert "p/w" not in cl.get("/api/tuner").text and "p%2Fw" not in cl.get("/api/tuner").text
    cl.post(f"{new}/{x['id']}/delete"); assert live.builtin()
    cl.post(f"{new}/{m['id']}/delete"); assert not live.builtin() and live.playlist_url() is None
    live.use_builtin(False); (keyed / "livetv.json").write_text('{"playlist": "http://tk:8795/o/abc/playlist.m3u"}')
    assert not cl.post(new, json={"name": "Y", "kind": "m3u", "url": "http://prov.test/2.m3u"}).json()["on"] and not live.builtin()      # a Tunerkit address stays in charge
    addon.state.update(started=False)


def test_no_channels_on_yet_is_not_a_fault(keyed, monkeypatch, caplog):
    """IPTV just added, nothing switched on: say that, don't blame the tuner, and don't fill the log with warnings"""
    import io
    from tellynest import db as mdb, live
    monkeypatch.setattr(mdb, "DATA", str(keyed)); mdb.init()
    monkeypatch.setattr(live, "playlist_url", lambda: "http://127.0.0.1:1/o/k/playlist.m3u"); monkeypatch.setattr(live, "builtin", lambda: True)
    monkeypatch.setattr(live.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b"#EXTM3U\n"))
    monkeypatch.setitem(live.state, "error", None); live.refresh()
    assert "No channels are switched on yet" in live.state["error"] and not caplog.records
    monkeypatch.setattr(live, "builtin", lambda: False); live.refresh(); assert "Tunerkit" in live.state["error"]
    live.state["error"] = None


def test_free_guides_come_from_our_list_only(keyed, monkeypatch):
    from fastapi import HTTPException as E
    from tnlive import admin as tadmin, guides
    from tellynest import db as mdb, live
    who = {"admin": True}

    def gate(request):
        if not who["admin"]:
            raise E(403, "admins only")
    a = FastAPI(); a.include_router(tadmin.make_router(gate)); w = TestClient(a)
    monkeypatch.setattr(live, "builtin", lambda: False); monkeypatch.setattr(mdb, "DATA", str(keyed))
    addon.state.update(started=True, loop=None)
    try:
        free = w.get("/api/tuner").json()["free"]; uk = next(x for x in free if x["country"] == "United Kingdom")["guides"][0]
        assert len(free) == 32 and len(guides.KNOWN) == sum(len(x["guides"]) for x in free) and not uk["have"]
        assert w.post("/api/tuner/guides/free", json={"url": "http://192.168.0.1/secret.xml"}).status_code == 400
        r = w.post("/api/tuner/guides/free", json={"url": uk["url"]}); assert r.status_code == 200 and r.json()["name"] == "United Kingdom: EPGShare01"
        assert w.post("/api/tuner/guides/free", json={"url": uk["url"]}).status_code == 400            # not twice
        d = w.get("/api/tuner").json(); assert [g["name"] for g in d["guides"]] == ["United Kingdom: EPGShare01"]
        assert next(x for x in d["free"] if x["country"] == "United Kingdom")["guides"][0]["have"]
        who["admin"] = False; assert w.post("/api/tuner/guides/free", json={"url": uk["url"]}).status_code == 403
    finally:
        addon.state.update(started=False, loop=None)
