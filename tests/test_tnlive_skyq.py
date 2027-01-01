"""Sky Q's channel numbers: Sky's short names, sure matches only, shown first, and put back again."""
import httpx
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from tnlive import addon, admin as tadmin, db, skyq

SKY = [("101", "BBC One Lon HD"), ("102", "BBC Two HD"), ("103", "ITV1 HD"), ("106", "Sky One HD"), ("113", "Sky Comedy HD"), ("204", "Channel 4+1"), ("308", "Sky Comedy HD"),
       ("303", "SkyAnimationHD"), ("401", "SkySpMainEvHD"), ("404", "SkySp+ HD"), ("412", "SkySp NFL HD"), ("806", "Sky One"), ("965", "BBC One Wal HD"), ("0101", "BBC R1")]
FILL = [(str(2000 + n), f"Filler {n}") for n in range(160)]


def _sky(rows=None, code=200):
    return httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(code, json={"services": [{"c": n, "t": t} for n, t in (rows or SKY + FILL)]})))


@pytest.fixture()
def web(data, monkeypatch):
    from tellynest import db as mdb, live
    monkeypatch.setattr(live, "builtin", lambda: False); monkeypatch.setattr(mdb, "DATA", str(data))
    who = {"admin": True}; real = skyq.fetch; state = {"sky": _sky}

    def gate(request):
        if not who["admin"]:
            raise HTTPException(403, "admins only")
    monkeypatch.setattr(skyq, "fetch", lambda: real(state["sky"]()))
    a = FastAPI(); a.include_router(tadmin.make_router(gate)); w = TestClient(a); w.who = who; w.state = state
    addon.state.update(started=True, loop=None)
    yield w
    addon.state.update(started=False, loop=None)


def _add(*chans):
    ids = []
    with db.conn() as c:
        sid = c.execute("INSERT INTO sources(name, kind, url, max_streams) VALUES('P','m3u','x',1)").lastrowid
        for name, number, *stream in chans:
            st = stream[0] if stream else name
            s = c.execute("INSERT INTO streams(source_id, ext_id, name, url) VALUES(?,?,?,'http://x')", (sid, f"{name}{number}{st}", st)).lastrowid
            ids.append(c.execute("INSERT INTO channels(name, match_key, enabled, number, created) VALUES(?,?,1,?,0)", (name, name.lower(), number)).lastrowid)
            c.execute("INSERT INTO channel_streams VALUES(?,?,0)", (ids[-1], s))
    return ids


def _numbers():
    with db.conn() as c:
        return {r["name"]: r["number"] for r in c.execute("SELECT name, number FROM channels")}


@pytest.mark.parametrize("number,short,full", [("401", "SkySpMainEvHD", "Sky Sports Main Event"), ("404", "SkySp+ HD", "Sky Sports+"), ("308", "Sky Comedy HD", "Sky Cinema Comedy"),
    ("113", "Sky Comedy HD", "Sky Comedy"), ("315", "Christmas24+", "Christmas24+1"), ("267", "Disc.Sci+1", "Discovery Science+1"), ("410", "TNTSports1 HD", "TNT Sports 1"),
    ("311", "Sky ScFi/HorHD", "Sky Cinema Sci-Fi Horror")])
def test_short_names_written_out(number, short, full):
    assert skyq.full_name(number, short) == full


def test_names_that_must_not_be_mixed_up():
    k = skyq.key
    assert k("UK: BBC One FHD") == k("BBC One Lon".replace(" Lon", "")) == k("BBC 1") and k("Channel 5") == k("5 HD")
    assert k("BBC One Wales") != k("BBC One") and k("ITV1+1") != k("ITV1") and k("itv 1 +1") == k("ITV1+1") and k("Sky Sports+") != k("Sky Sports")
    assert k("TNT Sports 1") != k("TNT Sports 2") and k("TNT Sports 10") != k("TNT Sports 1") and k("Sky Comedy") != k("Sky Cinema Comedy") and k("UK+1 YESTERDAY+1") == k("U&Yesterday+1")


def test_shown_first_then_changed_then_put_back(web):
    _add(("BBC One", 101), ("BBC Two", 7), ("Sky Sports Main Event", None), ("Sky Cinema Comedy", 113), ("Sky Comedy", 55), ("My Local", 103), ("ITV1", 9), ("Sky Atlantic", 3), ("BBC One Wales", 12))
    before = _numbers(); p = web.post("/api/tuner/skyq/check").json()
    assert _numbers() == before and p["note"] is None and p["same"] == 1                               # looking changes nothing
    to = {x["name"]: x["new"] for x in p["changes"]}
    assert to == {"BBC Two": 102, "Sky Sports Main Event": 401, "Sky Cinema Comedy": 308, "Sky Comedy": 113, "ITV1": 103, "BBC One Wales": 965, "My Local": 1000}
    assert [x["name"] for x in p["left"]] == ["Sky Atlantic"] and not any(m["number"] == 806 for m in p["missing"])
    assert web.post("/api/tuner/skyq/apply", json={"sig": p["sig"]}).json() == {"changed": 7}
    now = _numbers(); assert now == before | to and len(set(now.values())) == len(now)                  # no two on one number
    assert web.get("/api/tuner").json()["sky_undo"] and web.post("/api/tuner/skyq/check").json()["changes"] == []
    with db.conn() as c:
        c.execute("UPDATE channels SET number=77 WHERE name='ITV1'")                                    # changed by hand since
    assert web.post("/api/tuner/skyq/undo").json() == {"changed": 6, "left": 1} and _numbers() == before | {"ITV1": 77}
    assert web.post("/api/tuner/skyq/undo").status_code == 400 and web.get("/api/tuner").json()["sky_undo"] is None


def test_an_old_preview_is_refused(web):
    _add(("BBC One", 5)); sig = web.post("/api/tuner/skyq/check").json()["sig"]; _add(("BBC Two", 6))
    assert web.post("/api/tuner/skyq/apply", json={"sig": sig}).status_code == 409 and _numbers() == {"BBC One": 5, "BBC Two": 6}


def test_another_countrys_channel_and_copies(web):
    a, b, _ = _add(("Sky One", 5, "DE: Sky One"), ("BBC One", 8), ("BBC One", 101))
    p = web.post("/api/tuner/skyq/check").json(); assert p["changes"] == [] and p["same"] == 1          # the copy on 101 keeps it, the other isn't doubled up
    with db.conn() as c:
        c.execute("UPDATE channels SET number=106 WHERE id=?", (a,))
    assert web.post("/api/tuner/skyq/check").json()["same"] == 2                                        # already where Sky has it: nothing to argue about


def test_sky_not_answering(web):
    _add(("BBC One", 5)); web.state["sky"] = lambda: _sky(code=503)
    r = web.post("/api/tuner/skyq/check"); assert r.status_code == 502 and "Nothing has changed" in r.json()["detail"]
    web.state["sky"] = _sky; web.post("/api/tuner/skyq/check")
    web.state["sky"] = lambda: _sky(rows=SKY)                                                          # half a list isn't trusted
    p = web.post("/api/tuner/skyq/check").json(); assert p["note"] and p["changes"][0]["new"] == 101     # the copy kept from before still works
    web.who["admin"] = False
    assert [web.post("/api/tuner/skyq/" + x, json={"sig": "x"}).status_code for x in ("check", "apply", "undo")] == [403] * 3
