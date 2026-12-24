"""0.75.6: Skip credits for films, from Plex's own data or the film's chapters. A scene after the credits is never skipped."""
import json
import os
import sqlite3

from test_player import env, web  # noqa: F401
from tellynest import db, library, main, media, plex, previews

ch = lambda *l: [{"t": t, "title": n} for t, n in l]


def film():
    with db.conn() as c:
        return dict(c.execute("SELECT f.*, t.kind FROM files f JOIN titles t ON t.id=f.title_id WHERE t.kind='film' AND f.root='movies'").fetchone())


def note(f, *parts):
    with db.conn() as c:
        c.execute("INSERT OR REPLACE INTO film_credits VALUES(?,?)", (previews.name(f), json.dumps(parts)))


def test_which_parts(env):  # noqa: F811
    f = film(); L = 6000
    assert previews.film_parts(f, L) == [] and previews.last_part([], L) is None
    assert previews.film_parts(f, L, ch((0, "Opening Credits"), (5600, "End Credits"))) == [[5600, 6000]]
    for none in (ch((0, ""), (100, "Credits")), ch((0, ""), (5990, "Credits")), ch((0, ""), (5600, "Never Ending Story"))):
        assert previews.film_parts(f, L, none) == [], none
    note(f, [5500, 5700], [5800, 6000.4])
    two = previews.film_parts(f, L); assert two == [[5500, 5700], [5800, 6000]] and previews.last_part(two, L) == [5800, 6000]
    assert previews.film_parts(f, L, ch((0, ""), (5540, "Credits"))) == [[5540, 5700], [5800, 6000]]         # the later start is the safer one
    assert previews.film_parts(f, L, ch((0, ""), (5400, "Credits")))[0][0] == 5500
    note(f, [5500, 5880]); one = previews.film_parts(f, L)
    assert one == [[5500, 5880]] and previews.last_part(one, L) is None                                       # two minutes come after: an older app gets no button
    note(f, [900, 1000], [5700, 6000]); assert previews.film_parts(f, L) == [[5700, 6000]]                    # not the opening ones
    for other in (f | {"kind": "show"}, f | {"id": -2}, f | {"root": "extra:movies"}, f | {"kind": "trailer", "root": None}):
        assert previews.film_parts(other, L) == []
    assert previews.film_parts(f, 900) == []


def test_read_from_plex(env, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(plex, "DIR", str(tmp_path / "plex")); os.makedirs(plex.DIR); f = film()
    c = sqlite3.connect(f"{plex.DIR}/{plex.NAME}")
    c.executescript("""CREATE TABLE accounts(id, name); CREATE TABLE metadata_item_settings(account_id, guid, view_offset, view_count, last_viewed_at);
        CREATE TABLE metadata_items(id INTEGER PRIMARY KEY, guid, metadata_type, duration); CREATE TABLE media_items(id INTEGER PRIMARY KEY, metadata_item_id); CREATE TABLE media_parts(media_item_id, file, duration);
        CREATE TABLE tags(id INTEGER PRIMARY KEY, tag_type); CREATE TABLE taggings(metadata_item_id, tag_id, text, time_offset, end_time_offset);
        INSERT INTO tags VALUES(1,12),(2,1); INSERT INTO metadata_items VALUES(1,'a',1,6000000),(2,'b',1,6000000),(3,'c',4,6000000); INSERT INTO media_items VALUES(1,1),(2,2),(3,2),(4,3);
        INSERT INTO taggings VALUES(1,1,'credits',5800000,6000000),(1,1,'credits',5500000,5700000),(1,1,'intro',1000,2000),(1,2,'credits',5,9),(1,1,'credits',NULL,NULL),(2,1,'credits',1,2),(3,1,'credits',1,2)""")
    c.executemany("INSERT INTO media_parts VALUES(?,?,0)", [(1, "/somewhere/else/" + "/".join(f["path"].split("/")[-2:])), (2, "/m/Two/a.mkv"), (3, "/m/Two/b.mkv"), (4, "/m/Season 01/e.mkv")]); c.commit()
    assert list(plex.credits().values()) == [[[5500, 5700], [5800, 6000]]]
    assert plex.keep_credits() == 1 and previews.film_parts(f, 6000) == [[5500, 5700], [5800, 6000]]
    c.execute("DELETE FROM taggings"); c.commit()
    assert plex.keep_credits() == 0 and previews.film_parts(f, 6000)                                          # what was known is kept


def test_the_player_is_told(web, monkeypatch):  # noqa: F811
    f = film(); probe = media.probe(f) | {"duration": 6000, "chapters": []}; note(f, [5500, 5700], [5800, 6000])
    monkeypatch.setattr(media, "probe", lambda x: json.loads(json.dumps(probe)))
    d = web.post(f"/api/play/{f['id']}", json={}).json()
    assert d["credit_parts"] == [[5500, 5700], [5800, 6000]] and d["credits"] == [5800, 6000]
    note(f, [5500, 5880]); d = web.post(f"/api/play/{f['id']}", json={}).json()
    assert d["credit_parts"] == [[5500, 5880]] and d["credits"] is None
