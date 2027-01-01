"""Guides matched to channels: never another region's, never by an id a provider has put on everything, and Sky's short names understood."""
import pytest

from tnlive import catalog, db, matching


def _run(chans, guide, fuzzy=True):
    """chans: (name, provider's stream name, group, tvg id[, guide id it has now[, picked by hand]]); guide: (id, name). Returns name -> guide id"""
    with db.conn() as c:
        g = c.execute("INSERT INTO epg_sources(name, url) VALUES('g','http://x')").lastrowid
        c.executemany("INSERT INTO epg_channels(source_id, xml_id, display_name, match_key) VALUES(?,?,?,?)", [(g, i, n, matching.key(n)) for i, n in guide])
        src = c.execute("INSERT INTO sources(name, kind, url) VALUES('s','m3u','http://x')").lastrowid
        for n, st, grp, tid, *had in chans:
            s = c.execute("INSERT INTO streams(source_id, ext_id, name, url, group_title) VALUES(?,?,?,'http://x',?)", (src, n + st, st, grp)).lastrowid
            ch = c.execute("INSERT INTO channels(name, match_key, enabled, tvg_id, group_title, epg_source_id, epg_xml_id, epg_manual, created) VALUES(?,?,1,?,?,?,?,?,0)",
                           (n, matching.key(st), tid, grp, g if had else None, had[0] if had else None, int(len(had) > 1))).lastrowid
            c.execute("INSERT INTO channel_streams VALUES(?,?,0)", (ch, s))
        catalog.automap(c, fuzzy)
        return {r["name"]: r["epg_xml_id"] for r in c.execute("SELECT name, epg_xml_id FROM channels")}


UK = "United Kingdom"


def test_never_another_region(data):
    got = _run([("BBC One East", "UKFHD BBC One East", UK, ""), ("BBC One East Midlands", "UKFHD BBC One East Midlands", UK, ""), ("ITV YORKSHIRE EAST", "UK: ITV YORKSHIRE EAST", UK, ""),
                ("BBC One Scotland", "UK: BBC One Scotland", UK, ""), ("Sky Comedy", "UK: Sky Comedy", UK, "")],
               [("se.uk", "BBC One S East HD"), ("sw.uk", "BBC One South East"), ("wm.uk", "BBC One West Midlands"), ("yw.uk", "ITV Yorkshire West"), ("sc.uk", "BBC One Scotland"), ("cc.uk", "Sky Cinema Comedy")])
    assert got == {"BBC One East": None, "BBC One East Midlands": None, "ITV YORKSHIRE EAST": None, "BBC One Scotland": "sc.uk", "Sky Comedy": None}


def test_wrong_ones_from_before_are_let_go_but_not_a_persons_choice(data):
    got = _run([("BBC One West", "UK: BBC One West", UK, "sw.uk", "sw.uk"), ("ITV Wales", "UK: ITV Wales", UK, "", "ty.uk"), ("BBC One East", "UK: BBC One East", UK, "", "sw.uk", True),
                ("HBO East", "US: HBO East", "USA", "", "hbo.us"), ("STV", "UK: STV", UK, "stv.uk", "stv.uk")],
               [("sw.uk", "BBC One South West"), ("w.uk", "BBC One West"), ("ty.uk", "ITV Tyne Tees Border"), ("hbo.us", "HBO"), ("stv.uk", "STV North")])
    assert got == {"BBC One West": "w.uk", "ITV Wales": None, "BBC One East": "sw.uk", "HBO East": "hbo.us", "STV": "stv.uk"}


def test_an_id_on_everything_says_nothing(data):
    got = _run([("4seven", "UK: 4seven", UK, "4seven.uk", "4seven.uk"), ("Tiny Pop", "UK: TINY POP SD", UK, "4seven.uk", "4seven.uk"), ("ITVBE", "UK: ITVBE", UK, "4seven.uk", "4seven.uk"),
                ("Odd One", "UK: Odd One", UK, "4seven.uk", "4seven.uk"), ("Two A", "UK: Two A", UK, "two.uk")],
               [("4seven.uk", "4seven"), ("tinypop.uk", "Tiny Pop"), ("itvbe.uk", "ITVBE"), ("two.uk", "Two")])
    assert got == {"4seven": "4seven.uk", "Tiny Pop": "tinypop.uk", "ITVBE": "itvbe.uk", "Odd One": None, "Two A": "two.uk"}


def test_copies_of_one_channel_keep_its_id(data):
    names = ["US HBO (East) (A)", "US HBO (East) (H)", "US HBO East (S)", "US HBO West (S)"]
    got = _run([(n, n, "USA", "hbo.us", "hbo.us") for n in names], [("hbo.us", "HBO East")])
    assert got == dict.fromkeys(names[:3], "hbo.us") | {names[3]: None}


def test_skys_short_names_and_the_name_you_see(data):
    got = _run([("National Geographic", "UK: National Geo", UK, ""), ("TNT Sports 2", "TNT Sports 2 FHD 50 FPS", UK, ""), ("Sky Sports+", "HEVC HD Sky Sports Plus", UK, ""), ("LFCTV", "UKHD LFC HD", UK, ""),
                ("Ginx eSports TV", "UK: Ginx", UK, ""), ("Discovery HD Showcase", "CA: Disc Show", "Canada", "")],
               [("ng.uk", "Nat Geo HD"), ("ng.us2", "National Geographic"), ("t1.uk", "TNT Sports 1 HD"), ("t2.uk", "TNT Sports 2 HD"), ("sp.uk", "SkySp+ HD"), ("l.uk", "LFCTV HD"), ("ginx.pl", "Ginx eSports TV"), ("ds.latino", "Discovery Showcase")])
    assert got == {"National Geographic": "ng.uk", "TNT Sports 2": "t2.uk", "Sky Sports+": "sp.uk", "LFCTV": "l.uk", "Ginx eSports TV": None, "Discovery HD Showcase": None}


@pytest.mark.parametrize("i,cc", [("NatGeo.us2@x", "us"), ("BBCOne.uk", "uk"), ("a.plus1", ""), ("12388", ""), ("x.4u2", "")])
def test_country_of_an_id(i, cc):
    assert matching.xml_country(i) == cc


def _lists(c, chans):
    """chans: name -> stream names in order; every one switched on. Returns name -> id"""
    src = c.execute("INSERT INTO sources(name, kind, url) VALUES('s','m3u','http://x')").lastrowid; ids = {}
    for n, streams in chans.items():
        ids[n] = c.execute("INSERT INTO channels(name, match_key, enabled, created) VALUES(?,?,1,0)", (n, matching.key(n))).lastrowid
        for p, st in enumerate(streams):
            s = c.execute("INSERT INTO streams(source_id, ext_id, name, url) VALUES(?,?,?,'http://x')", (src, f"{n}{p}", st)).lastrowid
            c.execute("INSERT INTO channel_streams VALUES(?,?,?)", (ids[n], s, p))
    return ids


def _order(c, cid):
    return [r[0] for r in c.execute("SELECT s.name FROM channel_streams cs JOIN streams s ON s.id=cs.stream_id WHERE cs.channel_id=? ORDER BY cs.priority", (cid,))]


def test_home_streams_first_by_themselves(data):
    with db.conn() as c:
        ids = _lists(c, {f"C{n}": [f"UK: C{n}"] for n in range(6)} | {"TLC": ["CA: TLC", "PL: TLC", "UK: TLC FHD", "UK: TLC"], "Mine": ["CA: Mine", "UK: Mine"], "Canal": ["FR: Canal", "PL: Canal"],
                         "Plain": ["Plain", "UK: Plain"], "Off": ["CA: Off", "UK: Off"]})
        c.execute("UPDATE channels SET enabled=0 WHERE id=?", (ids["Off"],))
        catalog.automap(c)                                       # with no guide at all it still happens
        assert _order(c, ids["TLC"]) == ["UK: TLC FHD", "UK: TLC", "CA: TLC", "PL: TLC"] and _order(c, ids["Canal"]) == ["FR: Canal", "PL: Canal"]
        assert _order(c, ids["Plain"])[0] == "Plain" and _order(c, ids["Off"])[0] == "CA: Off"
        c.execute("UPDATE channel_streams SET priority=1-priority WHERE channel_id=?", (ids["Mine"],))       # Canada's first again, each with a guide
        g = c.execute("INSERT INTO epg_sources(name, url) VALUES('g','http://x')").lastrowid
        c.executemany("INSERT INTO epg_channels(source_id, xml_id, display_name, match_key) VALUES(?,?,?,?)", [(g, i, n, n.lower()) for i, n in (("mine.ca", "Mine"), ("mine.uk", "Mine"), ("off.ca", "Off"), ("off.uk", "Off"))])
        c.execute("UPDATE channels SET epg_source_id=?, epg_xml_id='mine.ca' WHERE id=?", (g, ids["Mine"]))
        c.execute("UPDATE channels SET epg_source_id=?, epg_xml_id='off.ca', epg_manual=1, enabled=1 WHERE id=?", (g, ids["Off"]))
        catalog.automap(c); now = {r["name"]: r["epg_xml_id"] for r in c.execute("SELECT name, epg_xml_id FROM channels")}
        assert now["Mine"] == "mine.uk" and now["Off"] == "off.ca" and _order(c, ids["Off"])[0] == "UK: Off" and catalog._home_first(c) == []


def test_no_clear_home_moves_nothing(data):
    with db.conn() as c:
        ids = _lists(c, {f"U{n}": [f"US: U{n}", f"UK: U{n}"] for n in range(6)} | {f"K{n}": [f"UK: K{n}", f"US: K{n}"] for n in range(6)})
        assert catalog._home_first(c) == []
        c.execute("DELETE FROM channels WHERE name LIKE 'K%' AND name<>'K0'")
        assert catalog._home_first(c) == [ids["K0"]] and _order(c, ids["K0"]) == ["US: K0", "UK: K0"]          # an American list puts America first
