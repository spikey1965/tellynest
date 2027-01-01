"""0.76.0-beta5: recently watched channels, and the new seasons"""
import time
from datetime import date, timedelta

from tellynest import db, live, seasons
from test_player import env, ids, person, tuner, web  # noqa: F401


class S:
    def __init__(self, user, ch, ago): self.user, self.channel, self.began = user, {"id": ch}, time.time() - ago


def chans(w): return {c["id"]: c["seen"] for c in w.get("/api/live").json()["channels"]}


def test_recent_channels(web, tuner):
    a, b = list(chans(web))[:2]; assert not any(chans(web).values())
    live.seen(S("boss", a, 30)); assert not chans(web)[a]                          # only flicked past
    s = S("boss", a, 130); live.seen(s); assert chans(web)[a] and not chans(web)[b]
    with db.conn() as c: c.execute("UPDATE live_seen SET at=5"); c.execute("UPDATE users SET live=1 WHERE username='kid'")
    live.seen(s); assert chans(web)[a] == 5                                        # at most once a minute
    s.noted = 0; live.seen(s); assert chans(web)[a] > 5
    assert not any(chans(person("kid", "correct-horse2")).values())                # everyone has their own
    for i in range(1000, 1050): live.seen(S("boss", i, 130))
    with db.conn() as c: assert c.execute("SELECT COUNT(*) FROM live_seen").fetchone()[0] == 40


def test_recent_starts_from_activity(env):
    with db.conn() as c:
        c.execute("DROP TABLE live_seen")
        for at, last, u, ep, lv in ((1, 9000, "boss", 7, 1), (9100, 9101, "boss", 8, 1), (1, 900, "boss", 3, 0)):
            c.execute("INSERT INTO plays(at, last, username, what, ep, live) VALUES(?,?,?,'x',?,?)", (at, last, u, ep, lv))
    db.init(); db.init()
    with db.conn() as c: assert [tuple(r) for r in c.execute("SELECT * FROM live_seen")] == [("boss", 7, 9000)]


def test_new_seasons():
    n = seasons.now
    assert n(date(2027, 2, 6)) == "awards" and n(date(2027, 2, 7)) == n(date(2027, 2, 14)) == "valentine" and n(date(2027, 2, 15)) is None
    assert n(date(2027, 2, 28)) is None and n(date(2027, 3, 1)) == n(date(2027, 3, 7)) == "mothers" and n(date(2027, 3, 8)) is None and n(date(2027, 11, 5)) == "bonfire"
    for y in range(2026, 2060):                                                    # never two at once
        d = date(y, 1, 1)
        while d.year == y: assert sum(a <= d <= b for s in seasons.ORDER for a, b in (seasons.when(s, y), seasons.when(s, y - 1))) <= 1; d += timedelta(days=1)
    a = seasons.auto
    assert a("awards", "X", ["Drama"], [], "15", 8.1) and not a("awards", "X", ["Drama"], [], "15", 7.4) and not a("awards", "X", ["Comedy"], [], "15", 9) and not a("awards", "X", ["Drama"], [], "15", None)
    assert a("valentine", "X", ["Romance", "Comedy"], []) and not a("valentine", "X", ["Romance", "Thriller"], [])
    assert a("bonfire", "X", ["Action", "Thriller"], [], "15") and not a("bonfire", "X", ["Action", "Horror"], [])
    assert a("mothers", "X", ["Comedy"], ["mother daughter relationship", "murder mystery night"][:1], "PG") and not a("mothers", "X", ["Drama"], ["single mother", "death of mother"], "PG")
    assert not a("mothers", "X", ["Comedy"], ["single mother"], "15") and not a("mothers", "X", ["Action"], ["single mother"], "PG") and not a("mothers", "Hubie Halloween", ["Comedy"], ["single mother"], "PG") and not a("mothers", "Motherland", ["Comedy"], [], "PG")


def test_season_rows_and_by_hand(web):
    ts, _ = ids(web)
    with db.conn() as c: c.execute("UPDATE titles SET genres='[\"Romance\"]', cert='12', rating=7 WHERE id=?", (ts["film"],))
    r = web.get("/api/home/season?day=2027-02-10").json(); assert r["name"] == "Valentine's films" and r["films"] == [ts["film"]] and r["episodes"] == []
    assert web.get("/api/home/season?day=2027-01-20").json()["films"] == []
    assert web.post(f"/api/title/{ts['film']}/season", json={"season": "awards", "on": True}).status_code == 200
    assert web.get("/api/home/season?day=2027-01-20").json()["films"] == [ts["film"]]


def test_movie_night_starts_under_more(web):
    menu = lambda: web.get("/api/library").json()["menu"]
    assert menu()["hidden"] == ["night"] and menu()["order"][-1] == "night"
    save = lambda order, hidden: web.post("/api/account/menu", json={"order": order, "hidden": hidden}).json()["hidden"]
    assert save(menu()["order"], []) == [] and menu()["hidden"] == []                 # put back in the menu: it stays there
    assert save(menu()["order"], ["calendar"]) == ["calendar"] and menu()["hidden"] == ["calendar"]
    assert save([], []) == ["night"]                                                  # "Back to the usual order"
    web.post("/api/account/look", json={"look": {"theme": "light"}}); assert menu()["hidden"] == ["night"]
