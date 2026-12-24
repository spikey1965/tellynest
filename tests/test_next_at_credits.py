"""0.75.5: the next episode is offered at the credits, also when they couldn't be found from the sound."""
import json
import os

from test_player import env, web  # noqa: F401
from tellynest import db, library, previews


def shows(season, n, credits, length=1500):
    d = f"{library.MEDIA}/tv/Show (2021) {{tvdb-2}}/Season {season:02}"
    os.makedirs(d, exist_ok=True)
    for i in range(1, n + 1):
        open(f"{d}/Show (2021) - S{season:02}E{i:02} - X [HDTV-720p].mkv", "w").write("x" * i)
    library.scan()
    with db.conn() as c:
        c.execute("UPDATE files SET probe=? WHERE season=?", (json.dumps({"duration": length}), season))
        eps = [dict(r) for r in c.execute("SELECT f.*, t.kind FROM files f JOIN titles t ON t.id=f.title_id WHERE season=? ORDER BY ep", (season,))]
    for f, left in zip(eps, credits):
        previews.keep(previews.name(f), credits=json.dumps([length - left, length]) if left else "")
    return eps


def test_from_the_season_then_the_show_then_half_a_minute(env):  # noqa: F811
    two = shows(2, 5, (40, 42, 41, 0))
    assert previews.known(two[3])[2] is None and previews.guess(two[3], 1400) == [1359, 1400]        # the middle one, from the end of this file
    three = shows(3, 2, ())
    assert previews.guess(three[0], 2000) == [1959, 2000]
    four = shows(4, 3, (90, 92, 0))
    assert previews.guess(four[2], 1500) == [1409, 1500]                                             # its own season first
    with db.conn() as c:
        c.execute("DELETE FROM made")
    assert previews.guess(two[3], 1500) == [1470, 1500]


def test_chapters_come_first(env):  # noqa: F811
    f = shows(2, 5, (40, 42, 41, 0))[3]
    ch = lambda *l: [{"t": t, "title": n} for t, n in l]
    assert previews.guess(f, 1500, ch((0, "Opening Credits"), (60, ""), (1440.5, "End Credits"))) == [1440.5, 1500]
    for other in (ch((0, "Opening Credits"), (60, "")), ch((0, ""), (100, "Credits")), ch((0, ""), (1497, "Credits")), ch((0, ""), (1400, "Never Ending Story"))):
        assert previews.guess(f, 1500, other) == [1459, 1500], other


def test_only_for_episodes(env):  # noqa: F811
    f = shows(2, 2, ())[0]
    for other, length in ((f | {"kind": "film"}, 1500), (f | {"id": -3}, 1500), (f | {"root": "sports"}, 1500), (f | {"root": "extra:tv"}, 1500), (f, 0), (f, 150)):
        assert previews.guess(other, length) is None


def test_the_player_is_told(web, monkeypatch):  # noqa: F811
    from tellynest import main, media
    f = shows(2, 4, (40, 42, 41, 0))
    probe = {"duration": 1500, "start": 0, "video": {"index": 0, "codec": "h264", "w": 1280, "h": 720, "hdr": False, "dv": None, "fps": 25, "range": ""}, "audio": [], "subs": [], "chapters": [], "pics": []}
    real = media.probe
    monkeypatch.setattr(media, "probe", lambda x: json.loads(json.dumps(probe)) if x.get("season") == 2 else real(x))
    class S:
        id, mode, start, height, surround, tone, audio, burn, dv, engine = "x1", "copy", 0, 720, False, "normal", None, None, False, "cpu"
    monkeypatch.setattr(main, "_best_copy", lambda f, p, quality, *a: (f, p, quality, None))
    monkeypatch.setattr(media, "start", lambda *a, **k: S()); monkeypatch.setattr(media, "sound_name", lambda *a: "")
    for e, start in ((f[0], 1460), (f[3], 1459)):
        r = web.post(f"/api/play/{e['id']}", json={}); assert r.status_code == 200, r.text
        assert r.json()["credits"][0] == start
