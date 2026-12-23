"""0.64: DAZN and PPV: the event in a channel's name, at its time, and the order of their sections"""
import calendar
import gzip
import io
import time

import pytest

from tnlive import addon, db, events, outputs

NOW = calendar.timegm((2026, 12, 23, 18, 0, 0))


def at(*a):
    return calendar.timegm(a + (0,) * (6 - len(a)))


@pytest.mark.parametrize("name, channel, title, sub, start, stop", [
    ("(UK) (Dazn 040) | Basketball Champions League | Legia Warszawa vs. Strasbourg (2026 12 23 17:00:00)", "DAZN UK 40", "Legia Warszawa vs. Strasbourg", "Basketball Champions League", at(2026, 12, 23, 17), at(2026, 12, 23, 21)),
    ("(UK) (Dazn 058) | NFL Game Pass | Packers @ Bears (2026 12 25 18:00:00)", "DAZN UK 58", "Packers @ Bears", "NFL Game Pass", at(2026, 12, 25, 18), at(2026, 12, 25, 22)),
    ("(CA) (Dazn 003) | NHL.TV | A @ B (2026 12 23 19:00:00)", "DAZN CA 03", "A @ B", "NHL.TV", at(2026, 12, 24), at(2026, 12, 24, 4)),
    ("(UK) (Dazn 001) | NHL.TV | Kings @ Sabres (2026 12 20 23:00:00)", "DAZN UK 01", "Kings @ Sabres (ended 20 Dec)", "NHL.TV", None, None),
    ("UFC event 01 : CAGE FURY FC 163 start:2026 12 20 02:55:00 stop:2026 12 20 08:00:00", "UFC 01", "CAGE FURY FC 163 (ended 20 Dec)", "", None, None),
    ("UFC event 02 : ZFN 05 start:2026 12 23 17:55:00 stop:2026 12 23 23:00:00", "UFC 02", "ZFN 05", "", at(2026, 12, 23, 17, 55), at(2026, 12, 23, 23)),
    ("HEVC FHD Eubank Jr vs Benn", "Sky Box Office 4", "Eubank Jr vs Benn", "", None, None),
    ("DAZN UK | Boxing TV", "DAZN Boxing TV", "Boxing TV", "", None, None),
    ("2623 Abu Dhabi GP  F1 Race (2027 12 06 08:00:00)", "F1TV 13", "2623 Abu Dhabi GP  F1 Race", "", at(2027, 12, 6, 13), at(2027, 12, 6, 17)),
    ("Bivol vs. Smith & Soro vs. Liddard", "Boxing 02", "Bivol vs. Smith & Soro vs. Liddard", "", None, None),
    ("(F1 TV CAM) Alpine Pierre Gasly", "F1 Onboard: Pierre Gasly", "(F1 TV CAM) Alpine Pierre Gasly", "", None, None),
])
def test_names(name, channel, title, sub, start, stop):
    assert events.read(name, channel, NOW) == {"title": title, "sub": sub, "start": start, "stop": stop}


def test_no_event():
    for n in (None, "", "(UK) (Dazn 001)", "(UK) (Dazn 001) | ", "(UK) (Dazn 001) | (2026 12 23 17:00:00)"):
        assert events.read(n, "DAZN UK 01", NOW) is None, n
    assert events.read("Odd (2026 13 45 99:00:00)", "X", NOW)["start"] is None             # a time that isn't one


def add(c, name, stream, group, n):
    sid = (c.execute("SELECT id FROM sources").fetchone() or [None])[0] or c.execute("INSERT INTO sources(name, kind, url) VALUES('P','m3u','x')").lastrowid
    st = c.execute("INSERT INTO streams(source_id, ext_id, name, url) VALUES(?,?,?,'http://x.test/1')", (sid, name, stream)).lastrowid
    ch = c.execute("INSERT INTO channels(name, group_title, enabled, number, created) VALUES(?,?,1,?,0)", (name, group, n)).lastrowid
    c.execute("INSERT INTO channel_streams VALUES(?,?,0)", (ch, st))
    return ch


def test_sections_end_to_end(data, monkeypatch):
    """stream names -> guide -> Tellynest's list, in the order its section shows them"""
    from tellynest import db as mdb, live
    monkeypatch.setattr(mdb, "DATA", str(data)); mdb.init()
    now = int(time.time()); f = lambda t: time.strftime("%Y %m %d %H:%M:00", time.gmtime(t))
    span = lambda a, b: f"start:{f(a)} stop:{f(b)}"
    zone = events.UK; events.UK = __import__("datetime").timezone.utc
    try:
        with db.conn() as c:
            ids = {k: add(c, k, s, g, n) for n, (k, s, g) in enumerate((
                ("DAZN UK 01", "DAZN UK 01:", "DAZN UK"), ("UFC 01", "UFC event 01 : Old " + span(now - 99999, now - 90000), "PPV"), ("DAZN Boxing TV", "DAZN UK | Boxing TV", "DAZN UK"),
                ("UFC 02", "UFC event 02 : Later " + span(now + 2 * 86400, now + 2 * 86400 + 9000), "PPV"), ("UFC 03", "UFC event 03 : Now " + span(now - 600, now + 6000), "PPV"),
                ("Live Event 01", "LIVE EVENT 01   NO EVENT", "PPV"), ("BBC One", "BBC One", "Other")), 1)}
            pid = addon.profile_id(c)
            chans = [dict(x) for x in outputs.channels_for(c, c.execute("SELECT * FROM profiles WHERE id=?", (pid,)).fetchone())]
        xml = gzip.decompress(b"".join(outputs.gzip_chunks(outputs.xmltv(pid))))
    finally:
        events.UK = zone
    with mdb.conn() as c:
        c.executemany("INSERT INTO live_channels VALUES(?,?,?,?,?,'')", [(x["id"], i, x["guide_number"], x["name"], x["group_title"]) for i, x in enumerate(chans)])
        c.executemany("INSERT INTO live_prog(channel, start, stop, title, sub, descr, icon, cat) VALUES(?,?,?,?,?,?,?,?)", live.parse_guide(io.BytesIO(xml), {x["id"]: x["name"] for x in chans}, now))
    got = {x["name"]: x for x in live.channels("bob")["channels"]}
    assert {k: v.get("slot") for k, v in got.items()} == {"DAZN UK 01": 4, "UFC 01": 3, "DAZN Boxing TV": 2, "UFC 02": 1, "UFC 03": 0, "Live Event 01": 4, "BBC One": None}
    assert got["UFC 03"]["now"]["title"] == "Now" and got["UFC 02"]["coming"]["title"] == "Later" and got["UFC 02"]["now"] is None
    assert got["Live Event 01"]["sport"] and not got["BBC One"]["sport"] and not live.is_sport_channel("Live Event 01")     # shown in Sports only, never auto-deleted for it
    assert not live.sporty("Rocky", "PPV Movies")
