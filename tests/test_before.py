"""0.70: trailers before films"""
import json
import os

import pytest
from tellynest import db, main
from test_player import env, no_codes, person, web  # noqa: F401


@pytest.fixture
def t(web):
    with db.conn() as c:
        c.execute("UPDATE titles SET genres='[\"Comedy\",\"Drama\"]', cert='12A' WHERE kind='film'"); film = c.execute("SELECT id FROM titles WHERE kind='film'").fetchone()["id"]; show = c.execute("SELECT id FROM titles WHERE kind='show'").fetchone()["id"]
        for i, (n, g, cert, root) in enumerate([("Both", ["Comedy", "Drama"], "12A", "movies"), ("One", ["Comedy"], "18", "movies"), ("Other", ["Horror"], "U", "movies"), ("Unrated", ["Drama"], "", "movies"), ("4K only", ["Comedy", "Drama"], "U", "movie4k"), ("Out now", ["Comedy"], "U", "movies")]):
            k = c.execute("INSERT INTO titles(key, kind, title, genres, cert) VALUES(?,'film',?,?,?)", (f"film:tmdb:{900 + i}", n, json.dumps(g), cert)).lastrowid
            c.execute("INSERT INTO files(title_id, root, path, size, mtime, label) VALUES(?,?,?,?,1,'Trailer')", (k, "soon:" + root, f"/x/{n}.mp4", 9_000_000))
            if n == "Out now": c.execute("INSERT INTO files(title_id, root, path, size, mtime) VALUES(?,'movies','/x/out.mkv',5,1)", (k,))
    return film, show


get = lambda w, i: [x["title"] for x in w.get(f"/api/title/{i}/before").json()["trailers"]]


def test_off_until_someone_wants_them_and_then_only_ones_that_match(web, t):
    film, show = t; assert get(web, film) == [] and web.get("/api/library").json()["menu"]["trailers"] == 0
    assert web.post("/api/account/trailers", json={"trailers": 3}).status_code == 422 and web.post("/api/account/trailers", json={"trailers": 2}).json() == {"trailers": 2} and web.get("/api/library").json()["menu"]["trailers"] == 2
    seen = {x for _ in range(40) for x in get(web, film)}; assert {"Both", "4K only"} <= seen <= {"Both", "4K only", "One", "Unrated"}
    assert all(len(set(get(web, film))) == 2 for _ in range(10)) and get(web, show) == []
    assert web.post("/api/account/sound", json={"sound": "night"}).status_code == 200 and web.get("/api/library").json()["menu"]["trailers"] == 2          # one choice doesn't undo another
    with db.conn() as c: c.execute("UPDATE titles SET genres='[\"Western\"]' WHERE id=?", (film,))
    assert get(web, film) == [] and web.get("/api/library").json()["menu"]["sound"] == "night"


def test_age_limits_and_libraries(web, t):
    film, _ = t; k = person("kid", "correct-horse2"); assert get(k, film) == []                                 # it's each person's own choice
    k.post("/api/account/trailers", json={"trailers": 2}); web.post("/api/people/kid", json={"role": "viewer", "libs": ["movies"], "live": False, "streams": 1}); assert "4K only" not in {x for _ in range(20) for x in get(k, film)}
    n = web.post("/api/profiles", json={"display": "Little", "maxage": 12, "unrated": True}).json()["name"]; web.post("/api/profiles/switch", json={"name": n}); web.post("/api/account/trailers", json={"trailers": 2})
    assert {x for _ in range(40) for x in get(web, film)} == {"Both", "4K only"}                                 # never an 18, and never one that isn't rated yet
