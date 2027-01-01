"""0.70: people pages: who made what, by person and not by name, and what isn't in the library"""
import glob
import json
import os
import time

import pytest
from fastapi.testclient import TestClient
from tellynest import db, discover, filmography, library, main, people
from test_player import env, no_codes, person, web  # noqa: F401

KEY = "0123456789abcdef" * 2
C = lambda i, n, r="", **k: {"id": i, "name": n, "character": r, "profile_path": f"/{i}.jpg"} | k
M = lambda i, t, d, **k: {"id": i, "media_type": "movie", "title": t, "release_date": d, "vote_average": 7.04, "vote_count": 50, "poster_path": f"/m{i}.jpg", "genre_ids": [18], "overview": "About " + t} | k
T = lambda i, t, d, **k: {"id": i, "media_type": "tv", "name": t, "first_air_date": d, "vote_average": 8, "vote_count": 5, "poster_path": None, "genre_ids": [18], "overview": ""} | k


class Tmdb:
    def __init__(self):
        self.seen, self.down = [], False
        ann = C(7, "Ann O'Dell", "Boss")
        self.d = {"movie/1": {"id": 1, "credits": {"cast": [ann, C(9, "Sam Twin", "Guard")], "crew": [{"id": 11, "name": "Dee Rector", "job": "Director"}, {"id": 11, "name": "Dee Rector", "job": "Screenplay"}, {"id": 12, "name": "Gaffer", "job": "Gaffer"}]}},
                  "find/2": {"tv_results": [{"id": 900}]},
                  "tv/900": {"id": 900, "created_by": [{"id": 11, "name": "Dee Rector"}], "aggregate_credits": {"cast": [C(7, "Ann O'Dell", roles=[{"character": "Queen"}], character=None), C(10, "Sam Twin", "Other")], "crew": [{"id": 13, "name": "Tune Smith", "jobs": [{"job": "Original Music Composer"}]}]}},
                  "person/7": {"id": 7, "name": "Ann O'Dell", "biography": "", "birthday": "1970-05-01", "profile_path": "/7.jpg", "combined_credits": {
                      "cast": [M(1, "Test Film", "2020-01-01", character="Boss"), T(900, "Show", "2021-01-01", character="Queen"), M(50, "Missing One", "2022-02-02", character="Lead"), M(50, "Missing One", "2022-02-02", character="Lead (voice)"), T(60, "Missing Series", "2019-01-01", character="Spy"),
                               T(61, "The Chat", "2018-01-01", character="Ann", genre_ids=[10767]), M(51, "Making Of", "2017-01-01", character="Self"), M(52, "Rude", "2016-01-01", adult=True), M(53, "Not Yet", "", character="X")],
                      "crew": [M(54, "Directed It", "2015-01-01", job="Director"), M(55, "Paid For It", "2014-01-01", job="Producer")]}},
                  "tv/60/external_ids": {"tvdb_id": 606}, "configuration": {}}

    def client(self, key, api=None):
        def get(path, **q):
            self.seen.append(path)
            if self.down: raise filmography.Fail("TMDB didn't answer.")
            return json.loads(json.dumps({"biography": "Born in Leeds."} if q.get("language") == "en-US" else self.d.get(path)))
        return get


@pytest.fixture
def t(web, monkeypatch):
    f = Tmdb(); monkeypatch.setattr(filmography, "client", f.client)
    assert web.post("/api/settings/tmdb", json={"key": KEY}).json()["said"] == "Connected to TMDB."
    with db.conn() as c: c.executemany("INSERT INTO people_in VALUES(?,?,?,?,?)", [("film:tmdb:1", 0, "Ann O'Dell", "Boss", ""), ("film:tmdb:1", 1, "Sam Twin", "Guard", ""), ("show:tvdb:2", 0, "Ann O'Dell", "Queen", ""), ("show:tvdb:2", 1, "Sam Twin", "Other", "")])
    f.film, f.show = (next(x["id"] for x in web.get("/api/library").json()["titles"] if x["kind"] == k) for k in ("film", "show"))
    return f


go = lambda idle=False: people.once(people.key(), idle)
ann = lambda w, **k: w.get("/api/person", params={"name": "Ann O'Dell"} | k)


def test_the_first_visit_fetches_and_the_page_has_everything(web, t):
    d = ann(web, title=t.film).json(); assert d["state"] == "wait" and [x["id"] for x in d["titles"]] == [t.show, t.film]             # what's known is shown at once
    assert go() and t.seen[1:] == ["movie/1"]
    d = ann(web, title=t.film).json(); assert d["state"] == "wait" and d["pid"] == 7 and go(True) is True
    while go(True): pass
    d = ann(web, pid=7).json(); assert d["state"] == "ready" and [(x["id"], x["role"]) for x in d["titles"]] == [(t.show, "Queen"), (t.film, "Boss")]
    assert [(x["title"], x["role"], x["jobs"], x["side"]) for x in d["missing"]] == [("Not Yet", "X", [], False), ("Missing One", "Lead", [], False), ("Missing Series", "Spy", [], False), ("The Chat", "Ann", [], True), ("Making Of", "Self", [], True), ("Directed It", "", ["Director"], False)]
    assert d["total"] == 6 and d["about"]["bio"] == "Born in Leeds." and d["about"]["born"] == "1970-05-01" and [(x["pid"], x["n"]) for x in d["with"]] == [(11, 2)]
    n = len(t.seen); ann(web, pid=7); assert not go() and len(t.seen) == n                                      # kept, not asked again


def test_two_people_with_one_name_stay_apart(web, t):
    while go(True): pass
    a, b = (web.get("/api/person", params={"name": "Sam Twin", "title": x}).json() for x in (t.film, t.show))
    assert (a["pid"], b["pid"]) == (9, 10) and [x["id"] for x in a["titles"]] == [t.film] and [x["id"] for x in b["titles"]] == [t.show]
    d = web.get("/api/person", params={"name": "Sam Twin"}).json(); assert len(d["titles"]) == 2 and "pid" not in d                 # the Apple TV app's way, as before


def test_the_title_page_names_who_made_it(web, t):
    d = web.get(f"/api/title/{t.film}").json(); assert d["crew"] == [] and d["cast"][0]["pid"] is None
    while go(True): pass
    d = web.get(f"/api/title/{t.film}").json(); assert [(x["job"], x["pid"]) for x in d["crew"]] == [("Director", 11), ("Writer", 11)] and d["cast"][0]["pid"] == 7
    assert [(x["job"], x["name"]) for x in web.get(f"/api/title/{t.show}").json()["crew"]] == [("Creator", "Dee Rector"), ("Composer", "Tune Smith")]
    d = web.get("/api/person", params={"name": "x", "pid": 11}).json(); assert d["name"] == "Dee Rector" and len(d["titles"]) == 2 and web.get("/api/person", params={"name": "x", "pid": 12}).status_code == 404


def ready(web, t):
    while go(True): pass
    ann(web, pid=7); assert go()


def test_requests_go_the_same_way_as_discover(web, t):
    ready(web, t); u = "/api/person/7/title/"; assert web.get(u + "m/50").json()["own"] and web.post(u + "m/50/request", json={}).status_code == 409      # without server jobs: on its Discover page (0.76)
    for x in ("host-jobs", "people-job"): open(f"{db.DATA}/{x}", "w").close()
    d = web.get(u + "m/50").json(); assert d["title"] == "Missing One" and d["may_request"] and not d["wait"] and d["here"] is None and d["genres"] == ["Drama"]
    assert web.post(u + "m/50/request", json={}).json()["state"] == "queued"
    assert web.post(u + "t/60/request", json={}).status_code == 503
    assert web.get(u + "t/60").json()["wait"] and go() and web.get(u + "t/60").json()["key"] == "show:tvdb:606" and web.post(u + "t/60/request", json={}).status_code == 200
    assert {(r["key"], r["tmdb"], r["tvdb"], r["title"]) for r in discover.pending()} == {("film:tmdb:50", 50, None, "Missing One"), ("show:tvdb:606", 60, 606, "Missing Series")}
    assert {x["title"] for x in ann(web, pid=7).json()["missing"] if x["asked"]} == {"Missing One", "Missing Series"}
    assert web.get(u + "m/1").json()["here"] == t.film and web.get(u + "m/999").status_code == 404 and web.post(u + "m/999/request", json={}).status_code == 404 and web.get("/api/person/12/title/m/50").status_code == 404
    k = person("kid", "correct-horse2"); d = k.get(u + "m/50").json(); assert not d["may_request"] and d["request"] is None and k.post(u + "m/50/request", json={}).status_code == 403


def test_childrens_profiles_only_see_whats_theirs(web, t):
    ready(web, t)
    with db.conn() as c: c.execute("UPDATE titles SET cert='18' WHERE id=?", (t.film,)); c.execute("UPDATE titles SET cert='U' WHERE id=?", (t.show,))
    n = web.post("/api/profiles", json={"display": "Little", "maxage": 8}).json()["name"]; assert web.post("/api/profiles/switch", json={"name": n}).status_code == 200
    d = ann(web, pid=7).json(); assert [x["id"] for x in d["titles"]] == [t.show] and d["missing"] == [] and "total" not in d and d["with"] == []
    assert web.get("/api/person", params={"name": "Sam Twin", "pid": 9}).status_code == 404
    for u in ("m/50", "t/60"): assert web.get("/api/person/7/title/" + u).status_code == 403 and web.post(f"/api/person/7/title/{u}/request", json={}).status_code == 403


def test_when_tmdb_is_away_it_says_so_and_stops_asking(web, t):
    t.down = True; assert ann(web, title=t.film).json()["state"] == "wait"
    for _ in range(4): go()
    d = ann(web, title=t.film).json(); assert d["state"] == "off" and len(d["titles"]) == 2 and not people.pending()
    with db.conn() as c: c.execute("UPDATE pjobs SET at=at-4000")
    t.down = False; assert ann(web, title=t.film).json()["state"] == "wait" and go() and ann(web, title=t.film).json()["pid"] == 7
    web.post("/api/settings/tmdb", json={"key": ""}); d = ann(web, pid=7).json(); assert d["state"] == "off" and len(d["titles"]) == 1


def test_the_key_stays_here(web, t):
    s = web.get("/api/settings/tmdb"); assert KEY not in s.text and s.json()["key"] and s.json()["on"] and oct(os.stat(f"{db.DATA}/tmdb-key.json").st_mode)[-3:] == "600"
    assert web.post("/api/settings/tmdb", json={"key": "nope"}).status_code == 400 and person("kid", "correct-horse2").get("/api/settings/tmdb").status_code == 403
    assert web.get("/api/settings/tmdb", headers={main.OUTSIDE: "1"}).status_code in (403, 404)


def test_a_server_with_its_own_job(web, t):
    open(f"{db.DATA}/host-jobs", "w").close(); assert not people.ready() and web.post("/api/settings/tmdb", json={"key": KEY}).status_code == 409 and ann(web, title=t.film).json()["state"] == "off"
    open(f"{db.DATA}/people-job", "w").close(); assert ann(web, title=t.film).json()["state"] == "wait" and os.path.exists(f"{db.DATA}/people-wanted") and people.pending() == ["c:film:tmdb:1"]
    people.done([filmography.work(t.client(""), "c:film:tmdb:1")]); assert people.pending() == [] and people.pending(True) == ["c:show:tvdb:2"]
