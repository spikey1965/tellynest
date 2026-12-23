"""0.65: a list per country"""
import gzip
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tnlive import addon, admin, db, outputs


@pytest.fixture()
def world(data, monkeypatch):
    """A main UK list, a USA list, an empty one and one that is the same as the USA"""
    from tellynest import db as mdb, live
    monkeypatch.setattr(mdb, "DATA", str(data)); mdb.init()
    now = int(time.time()); ids = {}
    with db.conn() as c:
        sid = c.execute("INSERT INTO sources(name, kind, url) VALUES('P','m3u','x')").lastrowid
        g = c.execute("INSERT INTO epg_sources(name, url) VALUES('G','x')").lastrowid
        for n, (name, grp) in enumerate((("BBC One", "UK"), ("Sky Sports Main Event", "UK"), ("Sky Sports Test US", "US"), ("CBS", "US")), 1):
            st = c.execute("INSERT INTO streams(source_id, ext_id, name, url) VALUES(?,?,?,'http://x.test/1')", (sid, name, name)).lastrowid
            ids[name] = c.execute("INSERT INTO channels(name, group_title, enabled, number, created, epg_source_id, epg_xml_id) VALUES(?,?,1,?,0,?,?)", (name, grp, n, g, name)).lastrowid
            c.execute("INSERT INTO channel_streams VALUES(?,?,0)", (ids[name], st))
            c.execute("INSERT INTO programmes(source_id, xml_id, start, stop, title) VALUES(?,?,?,?,?)", (g, name, now - 60, now + 3600, f"Live: {name} A v B"))
        for name, groups in (("UK", ["UK"]), ("USA", ["US"]), ("Empty", ["none"]), ("USA again", ["US"])):
            p = c.execute("INSERT INTO profiles(name, token, device_id, all_groups) VALUES(?,?,?,0)", (name, "t" + name, name)).lastrowid
            c.executemany("INSERT INTO profile_groups VALUES(?,?)", [(p, x) for x in groups])
    monkeypatch.setattr(addon, "state", dict(addon.state, started=True, job=None, loop=None))
    monkeypatch.setattr(live, "_saved", lambda: {"builtin": True})

    class R:
        def __init__(self, b): self.b = b
        def __enter__(self): import io; return io.BytesIO(self.b)
        def __exit__(self, *a): pass

    def fetch(url, timeout=0):
        with db.conn() as c:
            p = dict(c.execute("SELECT * FROM profiles WHERE id=?", (addon.profile_id(c),)).fetchone())
            return R(outputs.m3u(p, outputs.channels_for(c, p), "http://127.0.0.1").encode() if url.endswith("m3u") else gzip.compress("".join(outputs.xmltv(p["id"])).encode()))
    monkeypatch.setattr(live.urllib.request, "urlopen", fetch)
    live.refresh(); assert live.state["error"] is None
    return ids


def names(d): return [x["name"] for x in d["channels"]]


def test_each_country_has_its_own_list_and_the_main_one_is_unchanged(world):
    from tellynest import chansearch, db as mdb, live
    d = live.channels("bob"); usa = d["lists"][1]["id"]
    assert names(d) == ["BBC One", "Sky Sports Main Event"] and [(x["name"], x["main"]) for x in d["lists"]] == [("UK", True), ("USA", False)] and d["list"] == d["lists"][0]["id"]
    u = live.channels("bob", usa); assert names(u) == ["Sky Sports Test US", "CBS"] and u["list"] == usa and u["channels"][1]["now"]["title"] == "Live: CBS A v B" and u["channels"][0]["num"] == "3"
    assert names(live.channels("bob", 999)) == names(live.channels("bob", d["list"])) == names(d)                          # a list that has gone: the main one
    assert set(live.grid(0, "bob")["rows"]) == {world["BBC One"], world["Sky Sports Main Event"]} and set(live.grid(0, "bob", usa)["rows"]) == {world["CBS"], world["Sky Sports Test US"]}
    assert "Test US" not in str(live.sport("bob")["events"]) and "Main Event" in str(live.sport("bob")["events"])           # the Sports page stays with the main list
    with mdb.conn() as c: assert world["CBS"] in chansearch._allowed(c, "bob", False)                                       # but anyone may watch the others
    with db.conn() as c: pid = addon.profile_id(c)
    assert addon._visible(pid, world["CBS"]) and addon._visible(pid, world["BBC One"]) and not addon._visible(pid, 999)


def test_lists_in_settings(world, monkeypatch):
    from tellynest import live
    monkeypatch.setattr(admin, "_tell_tellynest", live.refresh)
    a = FastAPI(); a.include_router(admin.make_router(lambda r: None)); c = TestClient(a)
    l = {x["name"]: x for x in c.get("/api/tuner").json()["lists"]}; assert list(l) == ["UK", "USA", "USA again"] and l["USA"]["channels"] == 2
    go = lambda n, **b: c.post(f"/api/tuner/lists/{l[n]['id']}", json=b).status_code
    assert go("UK", on=False) == 400 and go("USA", name="  ") == 400 and c.post("/api/tuner/lists/99", json={"on": True}).status_code == 404
    assert go("USA", name="America") == 200 and [x["name"] for x in live.channels("b")["lists"]] == ["UK", "America"]
    assert go("USA", on=False) == 200 and go("USA again", on=False) == 200 and live.channels("b")["lists"] == []             # only one left: nothing to pick
    with db.conn() as d: assert not addon._visible(addon.profile_id(d), world["CBS"])
    assert go("USA", main=True) == 200; d = live.channels("b")
    assert names(d) == ["Sky Sports Test US", "CBS"] and [(x["name"], x["main"]) for x in d["lists"]] == [("America", True), ("UK", False)]


def test_the_main_list_survives_a_problem_with_the_others(world, monkeypatch):
    from tellynest import live
    def bad(): raise OSError("x")
    monkeypatch.setattr(addon, "other_lists", bad); live.refresh()
    d = live.channels("bob"); assert len(names(d)) == 2 and d["lists"] == [] and live.state["error"] is None
