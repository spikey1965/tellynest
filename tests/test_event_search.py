"""0.68: event channels are renamed for every game, and the search goes by today's name"""
import time
from datetime import datetime

from tellynest import chansearch as cs
from test_player import addon_db, env, no_codes, person, web  # noqa: F401
from tnlive import events

UK, ET = cs.UK, cs.ET
uk = lambda *a: int(datetime(*a, tzinfo=UK).timestamp())
et = lambda *a: int(datetime(*a, tzinfo=ET).timestamp())
NOW = uk(2026, 12, 23, 10, 0)


def test_names_and_times():
    n = "EFL14ⓧ| Burton Albion 15:00 Sheffield Wednesday (L1) 26/12"
    assert events.game(n, NOW) == ("Burton Albion v Sheffield Wednesday", "League One", uk(2026, 12, 26, 15)) and cs.event_name(n) == "Burton Albion v Sheffield Wednesday"
    assert events.read(n, "EFL 14", NOW) == {"title": "Burton Albion v Sheffield Wednesday", "sub": "League One", "start": uk(2026, 12, 26, 15), "stop": uk(2026, 12, 26, 19)}
    for name, at, title in (("Flo Hockey 002: TO Warriors vs Oakville (Home) | 2026 12 23 01:00 PM EST", et(2026, 12, 23, 13), "TO Warriors vs Oakville"),
                            ("NHL: Calgary vs Dallas @ Dec 22 8:00 PM :Sportsnet+  17", et(2026, 12, 22, 20), None), ("SC: CFL Plays B @ Dec 22 06:00 :TSN+  07", et(2026, 12, 22, 6), None),
                            ("UFC event 01 : CAGE FURY FC 163 start:2026 12 20 02:55:00 stop:2026 12 20 08:00:00", uk(2026, 12, 20, 2, 55), None),
                            ("ESPN+ 03: Campbell vs. Richmond (12.22 11:00AM ET)", et(2026, 12, 22, 11), "Campbell vs. Richmond"), ("BBC One HD", None, "BBC One HD"), ("24/7 Friends 10/12", None, None)):
        assert cs._when(name, NOW) == at, name
        if title: assert cs.event_name(name) == title
    # over New Year: the nearest one, both ways
    assert cs._when("ESPN+ 03: A vs. B (1.2 3:00PM ET)", uk(2026, 12, 30, 9)) == et(2027, 1, 2, 15) and cs._when("ESPN+ 03: A vs. B (12.31 3:00PM ET)", uk(2027, 1, 1, 9)) == et(2026, 12, 31, 15)
    assert events.game("EFL01| A 15:00 B (L1) 1/1", uk(2026, 12, 31, 9))[2] == uk(2027, 1, 1, 15) and events.game("EFL01| A 15:00 B (L1) 31/2", NOW) is None and events.game("EFL01| A 25:00 B (L1) 1/2", NOW) is None


def rename(cid, stream, channel=None, on=0):
    from tnlive import db
    with db.conn() as c:
        c.execute("INSERT OR IGNORE INTO channels(id,name,enabled,created) VALUES(?,?,?,0)", (cid, channel or stream, on))
        c.execute("INSERT OR REPLACE INTO streams(id,source_id,ext_id,name,url) VALUES(?,1,?,?,'http://prov.example/live/LOGINUSER/x')", (cid, str(cid), stream))
        c.execute("INSERT OR IGNORE INTO channel_streams(channel_id,stream_id) VALUES(?,?)", (cid, cid))


def test_search_and_where_use_todays_name(web, addon_db):
    now = int(time.time()); d = datetime.fromtimestamp(now + 2 * 86400, UK).replace(hour=15, minute=0, second=0, microsecond=0); at = int(d.timestamp())
    was = datetime.fromtimestamp(now - 11 * 86400, UK); new = f"EFL14ⓧ| Burton Albion 15:00 Sheffield Wednesday (L1) {d:%d/%m}"
    rename(40, new, f"EFL14ⓧ| Burton Albion 12:30 Reading (L1) {was:%d/%m}")
    rename(41, "EFL CH 01: No Event Scheduled", "EFL CH 01: Burton Albion vs Wrexham")
    rename(42, "DAZN 05 HD", f"DAZN 05: Burton Albion vs Bolton ({was.month}.{was.day} 3:00PM ET)")
    rename(43, f"(UK) (Dazn 009) | Burton Albion vs. Sheffield Wednesday ({d:%Y %m %d} 15:00:00)", "DAZN UK 09")
    rename(44, "UK FHD BURTON TV", "Local TV", 1)
    find = lambda q: (cs._last.clear(), web.get("/api/live/search", params={"q": q}))[1]
    r = find("burton albion"); e = r.json()["events"]; assert "LOGIN" not in r.text
    assert [(x["name"], x["sub"], x["start"]) for x in e] == [("Burton Albion v Sheffield Wednesday", "League One", at)], e
    assert {c["id"]: c["name"] for c in e[0]["channels"]} == {40: new, 43: "DAZN UK 09"}              # a name of its own stays; an old game's name doesn't
    assert find("reading").json()["events"] == [] and find("wrexham").json()["events"] == [] and find("burton tv").json()["events"] == []
    assert [x["name"] for x in find("local tv").json()["events"]] == ["Local TV"]                      # ordinary channels: by their own name, as before
    assert cs.addon_channel(40)["name"] == new and cs.addon_channel(43)["name"] == "DAZN UK 09" and cs.addon_channel(42)["name"].startswith("DAZN 05")
    w = lambda **k: (cs._last.clear(), web.get("/api/sports/where", params={"name": "Burton Albion vs Sheffield Wednesday", "at": at, "timed": True, "league": "English League 1"} | k).json()["channels"])[1]
    assert {c["id"] for c in w()} == {40, 43} and w(at=at + 5 * 86400) == [] and w(name="Burton Albion vs Reading") == []
    p = person("kid", "correct-horse2"); cs._last.clear(); assert p.get("/api/live/search", params={"q": "burton albion"}).json()["events"] == []       # still only their own list
