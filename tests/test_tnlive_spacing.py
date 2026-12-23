from tnlive import catalog, db, matching


def test_names_that_differ_only_by_spaces():
    t = lambda n: matching.tight(matching.key(n))
    for a, b in (("5USA", "5 USA"), ("More 4", "More4 HD"), ("That's TV 2", "Thats TV 2"), ("5", "Channel 5 HD"), ("5 +1", "Channel 5+1"), ("BBC ONE South", "BBC One Sth HD")): assert t(a) == t(b), (a, b)
    for a, b in (("5USA", "5USA+1"), ("That's TV", "Thats TV 2"), ("5", "5STAR"), ("BBC ONE South", "BBC One S East HD")): assert t(a) != t(b), (a, b)


def _world(data, guides, chans):
    with db.conn() as c:
        c.execute("INSERT INTO epg_sources(id, name, url, enabled) VALUES(1,'g','http://g',1)")
        c.executemany("INSERT INTO epg_channels(source_id, xml_id, display_name, icon, match_key) VALUES(1,?,?,'',?)", [(i, n, matching.key(n)) for i, n in guides])
        for n in chans: c.execute("INSERT INTO channels(name, match_key, enabled, created) VALUES(?,?,0,0)", (n, matching.key(n)))
        catalog.automap(c)
        return {r["name"]: r["epg_xml_id"] for r in c.execute("SELECT name, epg_xml_id FROM channels")}


def test_a_box_on_the_aerial_finds_its_guide(data):
    got = _world(data, [("5USA.uk", "5 USA"), ("More4.uk", "More4 HD"), ("Ch5.uk", "Channel 5 HD"), ("Fox.us", "Fox News"), ("Fox.au", "Foxnews")], ["5USA", "More 4", "5", "FoxNe ws", "Nothing Like It"])
    assert got == {"5USA": "5USA.uk", "More 4": "More4.uk", "5": "Ch5.uk", "FoxNe ws": None, "Nothing Like It": None}      # two countries have it: no guess
