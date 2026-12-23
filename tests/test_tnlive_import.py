"""0.64: Import from Tunerkit"""
import sqlite3
import time

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from tnlive import addon, admin, config, db, importer
from tnlive.proxy import manager


def fill(names, group="Sport", first=1, login="kit-pass"):
    """A Tunerkit-shaped set-up in the current tuner file. Returns {name: channel id}"""
    now = int(time.time())
    with db.conn() as c:
        sid = c.execute("INSERT INTO sources(name, kind, url, username, password, max_streams) VALUES('Prov','xtream','http://prov.test','kit-user',?,2)", (login,)).lastrowid
        g = c.execute("INSERT INTO epg_sources(name, url) VALUES('Guide','http://prov.test/g.xml')").lastrowid
        c.execute("INSERT INTO epg_channels(source_id, xml_id, display_name) VALUES(?,'one.uk','One')", (g,))
        c.executemany("INSERT INTO programmes(source_id, xml_id, start, stop, title) VALUES(?,'one.uk',?,?,?)", [(g, now - 100, now + 100, "On now"), (g, now - 90000, now - 86400, "Old")])
        ids = {}
        for n, name in enumerate(names, first):
            st = c.execute("INSERT INTO streams(source_id, ext_id, name, url) VALUES(?,?,?,'http://prov.test/1')", (sid, name, name)).lastrowid
            ids[name] = c.execute("INSERT INTO channels(name, group_title, enabled, number, created, epg_source_id, epg_xml_id) VALUES(?,?,1,?,0,?,'one.uk')", (name, group, n, g)).lastrowid
            c.execute("INSERT INTO channel_streams VALUES(?,?,0)", (ids[name], st))
        c.execute("INSERT INTO profiles(name, kind, token, device_id, all_groups) VALUES('Plex','plex','secret-token','d1',1)")
        c.execute("INSERT INTO settings VALUES('plex_token','PLEXSECRET')"); c.execute("INSERT INTO settings VALUES('cfg.USER_AGENT','MyAgent/1')")
        c.execute("INSERT INTO users(username, salt, hash, iterations) VALUES('kitadmin','s','h',1)")
    return ids


@pytest.fixture()
def kit(tmp_path, monkeypatch):
    """A Tunerkit backup file, and an empty Tellynest"""
    from tellynest import db as mdb, live
    d = tmp_path / "kit"; d.mkdir()
    monkeypatch.setattr(config, "DATA", d); monkeypatch.setattr(config, "DB_PATH", d / "tuner.db"); db.init()
    ids = fill(["Nine", "BBC One", "ITV1"])
    with db.conn() as c:
        c.execute("INSERT INTO profile_hidden SELECT 1, id FROM channels WHERE name='ITV1'")
        c.execute("INSERT INTO profiles(name, kind, token, device_id, all_groups) VALUES('Kids','plex','t2','d2',0)")
    f = tmp_path / "backup.db"
    x = sqlite3.connect(d / "tuner.db"); x.execute("VACUUM INTO ?", (str(f),)); x.close()
    t = tmp_path / "tn"; t.mkdir()
    monkeypatch.setattr(config, "DATA", t); monkeypatch.setattr(config, "DB_PATH", t / "tuner.db"); db.init()
    monkeypatch.setattr(mdb, "DATA", str(t)); mdb.init()
    monkeypatch.setattr(live, "refresh", lambda: None); monkeypatch.setattr(manager, "sessions", {})
    addon.state.update(started=True, job=None, loop=None)
    yield f, ids
    addon.state.update(started=False); config.apply({})


def client(ok=True):
    def check(request):
        if not ok:
            raise HTTPException(403)
    a = FastAPI(); a.include_router(admin.make_router(check)); return TestClient(a)


def send(c, data):
    return c.post("/api/tuner/import/file", content=data)


def rows(q, *a):
    with db.conn() as c:
        return [tuple(r) for r in c.execute(q, a)]


def test_import_into_an_empty_tellynest(kit):
    from tellynest import live
    f, _ = kit; c = client()
    d = send(c, f.read_bytes()).json()
    assert d["sources"] == ["Prov"] and d["on"] == 3 and d["guides"] == 1 and d["replaces"] == 0 and [(x["name"], x["channels"]) for x in d["lineups"]] == [("Plex", 2), ("Kids", 0)]
    assert "kit-pass" not in str(d) and "prov.test" not in str(d) and not rows("SELECT 1 FROM channels")             # looked at, nothing changed
    assert c.post("/api/tuner/import", json={"token": d["token"], "lineup": 99}).status_code == 400
    r = c.post("/api/tuner/import", json={"token": d["token"], "lineup": 1}); assert r.json() == {"on": 2}, r.text
    assert rows("SELECT name, number, group_title FROM channels ORDER BY number") == [("Nine", 1, "Sport"), ("BBC One", 2, "Sport"), ("ITV1", 3, "Sport")]
    assert rows("SELECT username, password, max_streams, last_refresh FROM sources") == [("kit-user", "kit-pass", 2, None)] and rows("SELECT title FROM programmes") == [("On now",)]
    assert rows("SELECT name FROM profiles ORDER BY id") == [("Plex",), ("Kids",)] and rows("SELECT p.name FROM settings s JOIN profiles p ON p.id=s.value WHERE s.key='tellynest_profile'") == [("Plex",)] and "secret-token" not in str(rows("SELECT * FROM profiles"))
    assert rows("SELECT ch.name FROM profile_hidden h JOIN channels ch ON ch.id=h.channel_id") == [("ITV1",)]
    assert not rows("SELECT 1 FROM users") and "PLEXSECRET" not in str(rows("SELECT * FROM settings")) and config.USER_AGENT == "MyAgent/1"
    assert live.builtin() and not list((config.DATA / "tmp").glob("import-*"))                                       # the upload, with its login, is gone
    assert c.post("/api/tuner/import", json={"token": d["token"], "lineup": 1}).status_code == 400
    assert (config.DATA / "tuner.db.before-import").stat().st_mode & 0o77 == 0


def test_import_keeps_favourites_and_bookings_and_can_be_undone(kit):
    from tellynest import db as mdb, settings
    f, new = kit; mine = fill(["BBC One", "Nine", "Mine only"], login="old-pass"); c = client()       # the same names, ids swapped
    assert mine["Nine"] == new["BBC One"]
    soon = int(time.time()) + 9000
    with mdb.conn() as p:
        p.execute("INSERT INTO users(username, salt, hash, iterations, created) VALUES('mum','s','h',1,0)")
        p.executemany("INSERT INTO live_fav VALUES('mum',?)", [(mine["BBC One"],), (mine["Nine"],), (mine["Mine only"],)])
        for n in ("BBC One", "Nine"):
            p.execute("INSERT INTO recordings(username, channel, chname, title, sub, descr, start, stop, status) VALUES('mum',?,?,?,'','',?,?,'scheduled')", (mine[n], n, n + " show", soon, soon + 60))
            p.execute("INSERT INTO rec_rules(username, channel, chname, title) VALUES('mum',?,?,'Show')", (mine[n], n))
        p.execute("INSERT INTO recordings(username, channel, chname, title, sub, descr, start, stop, status) VALUES('mum',?,'Mine only','Past','','',5,6,'done')", (mine["Mine only"],))
    settings.save({"hidden": [mine["Nine"]]})

    def state():
        with mdb.conn() as p:
            return ({r[0] for r in p.execute("SELECT channel FROM live_fav")}, {r[0]: r[1] for r in p.execute("SELECT chname, channel FROM recordings WHERE status='scheduled'")},
                    {r[0]: r[1] for r in p.execute("SELECT chname, channel FROM rec_rules")}, settings.get("hidden"))
    before = state(); d = send(c, f.read_bytes()).json(); assert d["replaces"] == 3
    r = c.post("/api/tuner/import", json={"token": d["token"], "lineup": 1}); assert r.status_code == 200, r.text
    want = {"BBC One": new["BBC One"], "Nine": new["Nine"]}
    assert state() == (set(want.values()), want, want, [new["Nine"]]) and rows("SELECT password FROM sources") == [("kit-pass",)]
    assert c.get("/api/tuner").json()["undo"]
    assert c.post("/api/tuner/import/undo").json() == {"on": 3} and state() == before and rows("SELECT password FROM sources") == [("old-pass",)]
    assert rows("SELECT name, token FROM profiles") == [("Plex", "secret-token")] and c.post("/api/tuner/import/undo").status_code == 400


def test_import_refuses_rather_than_lose_something(kit):
    from tellynest import db as mdb
    f, _ = kit; mine = fill(["Mine only"], login="old-pass"); c = client(); token = send(c, f.read_bytes()).json()["token"]
    go = lambda: c.post("/api/tuner/import", json={"token": token, "lineup": 1})
    book = "INSERT INTO recordings(username, channel, chname, title, sub, descr, start, stop, status) VALUES('mum',?,'Mine only','X','','',9999999999,9999999999,?)"
    with mdb.conn() as p: p.execute(book, (mine["Mine only"], "scheduled"))
    r = go(); assert r.status_code == 400 and "Mine only" in r.json()["detail"]
    with mdb.conn() as p: p.execute("UPDATE recordings SET status='recording'")
    r = go(); assert r.status_code == 400 and "recording is running" in r.json()["detail"]
    with mdb.conn() as p: p.execute("DELETE FROM recordings")
    manager.sessions[1] = type("S", (), {"done": False})(); assert "watching" in go().json()["detail"]; manager.sessions.clear()
    addon.state["job"] = ("source", 1); assert "being updated" in go().json()["detail"]; addon.state["job"] = None
    assert rows("SELECT name FROM channels") == [("Mine only",)] and importer.undo_from() is None
    assert go().status_code == 200


def test_import_checks_the_file(kit, tmp_path):
    f, _ = kit; c = client(); good = f.read_bytes()
    assert send(client(False), good).status_code == 403
    assert send(c, b"PK\x03\x04 a zip").status_code == 400 and send(c, b"").status_code == 400 and send(c, good[:20000]).status_code == 400
    other = tmp_path / "other.db"; x = sqlite3.connect(other); x.execute("CREATE TABLE a(b)"); x.commit(); x.close()
    r = send(c, other.read_bytes()); assert r.status_code == 400 and "isn't a Tunerkit backup" in r.json()["detail"]
    x = sqlite3.connect(f); x.execute("ALTER TABLE channels RENAME TO real_channels"); x.execute("CREATE VIEW channels AS SELECT * FROM real_channels"); x.commit(); x.close()
    assert send(c, f.read_bytes()).status_code == 400                                                     # a view dressed up as a table
    assert not list((config.DATA / "tmp").glob("import-*"))
    for t in ("../../etc/passwd", "a" * 32, ""):
        assert c.post("/api/tuner/import", json={"token": t, "lineup": 1}).status_code == 400


def test_a_failed_import_changes_nothing(kit):
    f, _ = kit; fill(["Mine only"], login="old-pass"); c = client()
    x = sqlite3.connect(f); x.execute("PRAGMA foreign_keys=OFF"); x.execute("UPDATE streams SET source_id=77"); x.commit(); x.close()       # passes the checks, breaks half-way
    token = send(c, f.read_bytes()).json()["token"]
    r = c.post("/api/tuner/import", json={"token": token, "lineup": 1}); assert r.status_code == 400 and "Nothing was changed" in r.json()["detail"]
    assert rows("SELECT name FROM channels") == [("Mine only",)] and rows("SELECT password FROM sources") == [("old-pass",)]


def test_import_from_an_older_tunerkit(kit):
    f, _ = kit; x = sqlite3.connect(f)
    for t, col in (("streams", "catchup_days"), ("sources", "keep_groups"), ("channels", "name_manual"), ("profiles", "audio_lang")):
        x.execute(f"ALTER TABLE {t} DROP COLUMN {col}")
    x.commit(); x.close(); c = client(); token = send(c, f.read_bytes()).json()["token"]
    assert c.post("/api/tuner/import", json={"token": token, "lineup": 1}).json() == {"on": 2}
