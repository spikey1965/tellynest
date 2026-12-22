from conftest import TK_FIX as FIX
from tnlive import catalog, db


def _add_m3u(path):
    with db.conn() as c:
        return c.execute("INSERT INTO sources(name, kind, url) VALUES('t','m3u',?)", (str(path),)).lastrowid


def test_refresh_merges_and_numbers(data):
    sid = _add_m3u(FIX / "sample.m3u")
    catalog.refresh_source(sid)
    with db.conn() as c:
        chans = {r["name"]: r for r in c.execute("SELECT * FROM channels")}
        assert "BBC One" in chans and "Channel 4" in chans and "France 24" in chans
        bbc = chans["BBC One"]
        streams = c.execute("SELECT s.name FROM channel_streams cs JOIN streams s ON s.id=cs.stream_id WHERE channel_id=? ORDER BY priority",
                            (bbc["id"],)).fetchall()
        assert [s["name"] for s in streams] == ["UK: BBC One FHD", "UK: BBC One HD"]
        assert chans["Channel 4"]["number"] == 7
        assert all(not r["enabled"] for r in chans.values())
        n_channels = len(chans)
    # second refresh changes nothing
    catalog.refresh_source(sid)
    with db.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM channels").fetchone()[0] == n_channels
        assert c.execute("SELECT COUNT(*) FROM streams").fetchone()[0] == 6


def test_vanished_streams(data, tmp_path):
    p = tmp_path / "a.m3u"
    p.write_text((FIX / "sample.m3u").read_text())
    sid = _add_m3u(p)
    catalog.refresh_source(sid)
    with db.conn() as c:
        c.execute("UPDATE channels SET enabled=1 WHERE name='Channel 4'")
    p.write_text("\n".join(line for line in (FIX / "sample.m3u").read_text().splitlines()
                           if "Channel 4" not in line and "live/3.ts" not in line and "France 24" not in line and "5.m3u8" not in line))
    msg = catalog.refresh_source(sid)
    assert "2 gone" in msg
    with db.conn() as c:
        names = [r["name"] for r in c.execute("SELECT name FROM channels")]
    assert "Channel 4" in names          # switched on: kept so the user sees it lost its stream
    assert "France 24" not in names      # switched off and empty: tidied away


def test_refresh_error_is_recorded(data):
    sid = _add_m3u("/nonexistent.m3u")
    try:
        catalog.refresh_source(sid)
    except RuntimeError:
        pass
    with db.conn() as c:
        assert "not found" in c.execute("SELECT last_error FROM sources WHERE id=?", (sid,)).fetchone()[0]


def test_epg_and_automap(data, guide_file):
    sid = _add_m3u(FIX / "sample.m3u")
    catalog.refresh_source(sid)
    with db.conn() as c:
        eid = c.execute("INSERT INTO epg_sources(name, url) VALUES('g',?)", (str(guide_file),)).lastrowid
    msg = catalog.refresh_epg(eid)
    assert "4 guide channels" in msg and "3 programmes" in msg
    with db.conn() as c:
        m = {r["name"]: r["epg_xml_id"] for r in c.execute("SELECT name, epg_xml_id FROM channels")}
        logo = c.execute("SELECT logo FROM channels WHERE name='Channel 4'").fetchone()[0]
    assert m["BBC One"] == "BBCOne.uk"     # by tvg-id
    assert m["Channel 4"] == "C4.uk"       # by name
    assert m["ITV1"] == "ITV1.uk"          # by tvg-id
    assert logo == ""                      # guide had no icon for C4
    # a hand-picked match survives a guide refresh
    with db.conn() as c:
        c.execute("UPDATE channels SET epg_xml_id='f24', epg_source_id=?, epg_manual=1 WHERE name='France 24'", (eid,))
    catalog.refresh_epg(eid)
    with db.conn() as c:
        assert c.execute("SELECT epg_xml_id FROM channels WHERE name='France 24'").fetchone()[0] == "f24"
        assert c.execute("SELECT COUNT(*) FROM programmes").fetchone()[0] == 3
        assert c.execute("SELECT COUNT(*) FROM programmes_stage").fetchone()[0] == 0


def test_manual_stream(data):
    cid = catalog.add_manual_stream("My Cam", "http://cam.invalid/live.ts", "Cams")
    with db.conn() as c:
        ch = c.execute("SELECT * FROM channels WHERE id=?", (cid,)).fetchone()
    assert ch["enabled"] == 1 and ch["group_title"] == "Cams"


def test_errors_hide_credentials(data, monkeypatch):
    import httpx
    from tnlive.redact import redact
    monkeypatch.setattr(catalog, "http_transport", httpx.MockTransport(lambda r: httpx.Response(404)))
    with db.conn() as c:
        sid = c.execute("INSERT INTO sources(name, kind, url) VALUES('t','m3u',?)",
                        ("http://prov.invalid/get.php?username=u1&password=secretpw&type=m3u",)).lastrowid
        xid = c.execute("INSERT INTO sources(name, kind, url, username, password) VALUES('x','xtream','prov.invalid','xuser','xsecret!')").lastrowid
    for s in (sid, xid):
        try:
            catalog.refresh_source(s)
        except RuntimeError as e:
            assert "secretpw" not in str(e) and "xsecret" not in str(e)
    with db.conn() as c:
        errs = " ".join(r[0] for r in c.execute("SELECT last_error FROM sources"))
    assert "404" in errs and "secretpw" not in errs and "xsecret" not in errs and "xuser" not in errs
    msg = redact("Error opening input file http://h:8080/live/xuser/xsecret%21/1.ts")
    assert "xsecret" not in msg and "xuser" not in msg and "h:8080" in msg
    assert redact("http://a:b@host/x?token=zz") == "http://host/x?…"


def test_daily_backup(data):
    import sqlite3
    t = db.backup(keep=2)
    assert t and t.exists() and db.backup() is None          # once per day
    assert sqlite3.connect(t).execute("SELECT COUNT(*) FROM sources").fetchone()[0] == 0
    for d in ("20200101", "20200102", "20200103"):
        (t.parent / f"tunerkit-{d}.db").write_bytes(b"x")
    t.unlink()
    db.backup(keep=2)
    assert len(list(t.parent.glob("tunerkit-*.db"))) == 2 and t.exists()


def test_guide_renames_are_followed(data, tmp_path, caplog):
    """A supplier renaming its guide channels must not leave hand-picked channels without a guide."""
    import logging, time
    now = int(time.time())
    def guide(chans):
        ts = lambda t: time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(t))
        p = tmp_path / "g.xml"
        p.write_text("<tv>" + "".join(f'<channel id="{i}"><display-name>{n}</display-name></channel>' for i, n, _ in chans) + "".join(
            f'<programme channel="{i}" start="{ts(now + k * 3600)}" stop="{ts(now + k * 3600 + 3600)}"><title>{t} {k}</title></programme>' for i, _, t in chans for k in range(4)) + "</tv>")
        return str(p)
    names = ["Sky Sports F1", "Comedy Central", "BBC One", "ITV1", "Gone 1", "Gone 2", "Gone 3", "Gone 4", "Gone 5"]
    old = [(f"old{i}.uk", n, "Show" + chr(65 + i)) for i, n in enumerate(names)]
    with db.conn() as c:
        eid = c.execute("INSERT INTO epg_sources(name, url) VALUES('g',?)", (guide(old),)).lastrowid
    catalog.refresh_epg(eid)
    with db.conn() as c:
        for i, n in enumerate(names):
            c.execute("INSERT INTO channels(name, match_key, enabled, created, epg_source_id, epg_xml_id, epg_manual) VALUES(?,?,1,0,?,?,1)", (n, n.lower(), eid, f"old{i}.uk"))
        c.execute("INSERT INTO channels(name, match_key, enabled, created, epg_manual) VALUES('ITV1','itv1',1,0,1)")       # left without a guide on purpose
    guide([("SkySp.F1.HD.uk@es_all", "SkySp F1 HD", "ShowA"), ("CC.uk@es_all", "ComedyCentral", "Different"), ("I1.schedulesdirect.org@talk_uk", "UK - BBC ONE", "Local"),
           ("BBC.One.HD.uk@es_all", "BBC One HD", "ShowC"), ("ITV1.de@x", "ITV1", "ShowD")])
    with caplog.at_level(logging.INFO, "tnlive.catalog"), caplog.at_level(logging.INFO, "tellynest.tnlive.catalog"):
        catalog.refresh_epg(eid)
    with db.conn() as c:
        got = [r[0] for r in c.execute("SELECT epg_xml_id FROM channels ORDER BY id")]
    assert got[:4] == ["SkySp.F1.HD.uk@es_all", "CC.uk@es_all", "BBC.One.HD.uk@es_all", "old3.uk"]       # another country's ITV1 isn't used
    assert got[4:9] == [f"old{i}.uk" for i in range(4, 9)] and got[9] is None
    warn = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warn) == 1 and "6 channels lost" in warn[0]
    caplog.clear()
    catalog.refresh_epg(eid)                # the next day says nothing again
    assert not [r for r in caplog.records if r.levelno == logging.WARNING]


def test_guide_key():
    for a, b in (("SkySpMainEvHD", "Sky Sports Main Event"), ("SkySp F1 HD", "Sky Sports F1"), ("UK - BBC ONE", "BBC One"), ("U and Dave HD", "U&Dave"), ("Skyspace", "Skyspace")):
        assert catalog.guide_key(a) == catalog.guide_key(b)
    assert catalog.guide_key("BBC One +1") != catalog.guide_key("BBC One")
