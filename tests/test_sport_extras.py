"""0.76: record every match, the bell before one, a recording's own picture, Discover's cast and reviews, and the changed-password email."""
import base64
import json
import os
import time

import pytest

from tellynest import arrs, db, discmore, downloads, live, main, recorder, settings, sportauto
from test_mail import post  # noqa: F401
from test_player import _league_files, env, person, rec, tuner, web  # noqa: F401

JPG = base64.b64encode(b"\xff\xd8\xff" + b"x" * 50).decode()


@pytest.fixture()
def guide(web, tuner, rec, monkeypatch):
    from tellynest import mysports
    monkeypatch.setattr(mysports, "_own", {"leagues": [], "teams": {}}); _league_files(); sportauto._coming.clear()
    n = int(time.time()); at = {"leeds": n + 7200, "hull": n + 20000, "again": n + 90000}
    with db.conn() as c:
        c.execute("INSERT INTO live_channels VALUES(20,20,'401','Sky Sports Main Event','Sky Sports','')")
        c.execute("INSERT INTO live_channels VALUES(21,21,'402','Sky Sports Premier League','Sky Sports','')")
        for ch, a, t in ((20, at["leeds"], "Live PL: Leeds v Arsenal"), (21, at["leeds"], "Live PL: Leeds v Arsenal"), (20, at["hull"], "Live PL: Hull v Derby"), (20, at["again"], "Live PL: Arsenal v Reading"), (20, n + 40000, "Arsenal Classic Matches")):
            c.execute("INSERT INTO live_prog(channel, start, stop, title, sub, descr) VALUES(?,?,?,?,'','')", (ch, a, a + 6000, t))
    return at


def booked(u="boss"):
    with db.conn() as c: return sorted((r["title"], r["channel"]) for r in c.execute("SELECT * FROM recordings WHERE status='scheduled' AND username=?", (u,)))


def bell(u="boss"):
    with db.conn() as c: return [x["text"] for x in downloads.notices(c, u)["items"]]


def follow(w, **k): return w.post("/api/sports/mine", json={"id": "lg-000001", **k})


def test_every_match_of_a_team(web, guide):
    f = follow(web, teams=["Arsenal"]).json()["following"][0]; assert f["rec"] is False and f["remind"] is True          # nothing records unless it's asked for
    assert sportauto.book() == 0 and booked() == []
    assert follow(web, teams=["Arsenal"], rec=True).json()["following"][0]["rec"] is True
    assert sportauto.book() == 2 and [t for t, _ in booked()] == ["Live PL: Arsenal v Reading", "Live PL: Leeds v Arsenal"]          # once, on one channel; not Hull v Derby, not old matches
    assert len(bell()) == 2 and any("Leeds v Arsenal will be recorded" in t and "Sky Sports Main Event" in t for t in bell())
    assert sportauto.book() == 0 and len(booked()) == 2 and len(bell()) == 2                                           # a second look changes nothing
    i = next(r["id"] for r in web.get("/api/recordings").json()["items"] if "Leeds" in r["title"]); web.post(f"/api/recordings/{i}/remove", json={})
    assert sportauto.book() == 0 and [t for t, _ in booked()] == ["Live PL: Arsenal v Reading"]                         # cancelled stays cancelled
    assert follow(web, teams=["Arsenal", "Reading"]).json()["following"][0]["rec"] is True                              # an older app that doesn't say keeps it
    assert follow(web, teams=["Arsenal"], rec=False).json()["following"][0]["rec"] is False


def test_booked_by_hand_first(web, guide):
    web.post("/api/recordings", json={"channel": 21, "start": guide["leeds"]}); follow(web, teams=["Arsenal"], rec=True)
    assert sportauto.book() == 1 and [c for t, c in booked() if "Leeds" in t] == [21]                                   # not a second time on the other channel


def test_never_a_whole_league_or_without_permission(web, guide):
    assert follow(web, teams=[], rec=True).json()["following"][0]["rec"] is False and sportauto.book() == 0
    with db.conn() as c: c.execute("UPDATE users SET live=1, record=0 WHERE username='kid'")
    k = person("kid", "correct-horse2"); assert follow(k, teams=["Arsenal"], rec=True).status_code == 403
    with db.conn() as c: c.execute("UPDATE users SET record=1 WHERE username='kid'")
    assert follow(k, teams=["Arsenal"], rec=True).status_code == 200
    with db.conn() as c: c.execute("UPDATE users SET record=0 WHERE username='kid'")
    assert sportauto.book() == 0 and booked("kid") == []                                                                 # taken away later: nothing more is booked


def test_no_room_is_said_once_and_tried_again(web, guide):
    follow(web, teams=["Arsenal"], rec=True)
    with db.conn() as c: c.execute("UPDATE users SET sport_gb=1 WHERE username='boss'")
    assert sportauto.book() == 0 and booked() == [] and len(bell()) == 2 and all("isn't booked" in t for t in bell())
    sportauto.book(); assert len(bell()) == 2
    with db.conn() as c: c.execute("UPDATE users SET sport_gb=0 WHERE username='boss'")
    assert sportauto.book() == 2


def test_reminder(web, guide):
    follow(web, teams=["Arsenal"]); s = guide["leeds"]
    assert sportauto.remind(s - 3600) == 0 and sportauto.remind(s - 800) == 1 and sportauto.remind(s - 700) == 0 and sportauto.remind(s + 5) == 0
    with db.conn() as c: x = downloads.notices(c, "boss")["items"][0]
    assert "Leeds v Arsenal starts at" in x["text"] and "Sky Sports" in x["text"] and x["link"] == "#/sports" and bell("kid") == []
    follow(web, teams=["Arsenal"], remind=False); assert sportauto.remind(guide["again"] - 600) == 0
    follow(web, teams=[], remind=True); assert sportauto.remind(guide["again"] - 600) == 0                              # a whole league would ring all day


def test_picture_of_a_recording(web, env):
    with db.conn() as c: c.execute("INSERT INTO recordings(id,username,channel,chname,title,sub,descr,start,stop,status,path,size,dur,sport) VALUES(5,'boss',-1,'TV','England v Germany','','',-9,9,'done','a.mkv',1,1,1)")
    k = person("kid", "correct-horse2")
    with db.conn() as c: c.execute("UPDATE users SET live=1, record=1 WHERE username='kid'")
    assert k.post("/api/recordings/5/picture", json={"picture": JPG}).status_code == 404 and web.post("/api/recordings/5/picture", json={"picture": "bm8="}).status_code == 400
    assert web.get("/api/recordings/5/picture").status_code == 404
    assert web.post("/api/recordings/5/picture", json={"picture": JPG}).status_code == 200
    u = next(r for r in web.get("/api/recordings").json()["items"])["pic"]; assert u.startswith("/api/recordings/5/picture?v=")
    assert web.get(u).content.startswith(b"\xff\xd8\xff") and k.get(u).status_code == 404                               # someone else's recording, someone else's picture
    with db.conn() as c: assert recorder.sport_use("boss", c)["items"][0]["pic"] == u
    recorder.remove(5, "boss"); assert web.get(u).status_code == 404; recorder.tidy_pictures(); assert not os.path.exists(recorder.picture_path(5))


def test_discover_more(web, env, monkeypatch):
    item = {"key": "film:tmdb:900", "kind": "film", "tmdb": 900, "title": "New", "year": 2026, "overview": "", "genres": [], "cast": [], "poster": "", "rating": 7}
    json.dump({"made": int(time.time()), "rows": [{"slug": "x", "name": "New", "items": [item]}]}, open(f"{db.DATA}/discover.json", "w"))
    assert web.get("/api/discover/more?key=film:tmdb:900").json() == {"cast": [], "scores": {}, "latest": []}            # no TMDB key
    asked = []
    def get(path, **q):
        asked.append(path)
        return {"vote_average": 7.84, "vote_count": 50, "credits": {"cast": [{"id": 1, "name": "Ann", "character": "Hero", "profile_path": "/a.jpg"}, {"id": 2, "name": "Bo", "profile_path": None}]},
                "reviews": {"results": [{"author": "x", "created_at": "2026-01-02T", "content": "<b>Good</b>\n\n**film** " + "y " * 900, "url": "https://www.themoviedb.org/review/1", "author_details": {"rating": 8}},
                                        {"author": "z", "created_at": "2026-02-02T", "content": "Fine", "url": "javascript:1"}, {"author": "q", "content": "  "}]}}
    monkeypatch.setattr(main.peoplepages, "key", lambda: "k"); monkeypatch.setattr(discmore.filmography, "client", lambda k: get); discmore._had.clear()
    with db.conn() as c: c.execute("INSERT INTO credits(key,pid,ord,name,job,role,photo) VALUES('film:tmdb:1',1,0,'Ann','Cast','','')")
    d = web.get("/api/discover/more?key=film:tmdb:900").json()
    assert [(p["name"], p["role"], p["known"], p["photo"]) for p in d["cast"]] == [("Ann", "Hero", True, "https://image.tmdb.org/t/p/w185/a.jpg"), ("Bo", "", False, "")]
    assert d["scores"] == {"tmdb": 78} and [r["by"] for r in d["latest"]] == ["z", "x"] and d["latest"][0]["link"] == "" and d["latest"][1]["text"].startswith("Good film y") and len(d["latest"][1]["text"]) < 910
    web.get("/api/discover/more?key=film:tmdb:900"); assert len(asked) == 1 and web.get("/api/discover/more?key=film:tmdb:901").status_code == 404
    class R:
        def call(self, path, params=None, timeout=0): assert params == {"tmdbId": 900}; return {"ratings": {"imdb": {"value": 7.2}, "rottenTomatoes": {"value": 91}}}
    monkeypatch.setattr(arrs, "_arrs", lambda: {"movies": R()}); monkeypatch.setattr(discmore.asks, "conns", lambda k: ["movies"]); discmore._had.clear()
    assert web.get("/api/discover/more?key=film:tmdb:900").json()["scores"] == {"imdb": 7.2, "rt": 91, "tmdb": 78}


def _mails(post, n):
    end = time.time() + 4
    while len(post) < n and time.time() < end: time.sleep(.02)
    return post


def test_password_changed_email(web, post):
    k = person("kid", "correct-horse2"); web.post("/api/people/kid/password", json={"password": "another-good-1"}); time.sleep(.3); assert post == []          # no address, no email
    web.post("/api/people/kid/email", json={"email": "kid@example.com"})
    web.post("/api/people/kid/password", json={"password": "another-good-2"}); m = _mails(post, 1)
    assert m[0][0] == "kid@example.com" and "An admin of this Tellynest changed it" in m[0][1] and "another-good-2" not in m[0][1] and "changed" in m[0][2]
    k = person("kid", "another-good-2"); assert k.post("/api/account/password", json={"current": "wrong", "new": "another-good-3"}).status_code >= 400
    assert k.post("/api/account/password", json={"current": "another-good-2", "new": "another-good-3"}).status_code == 200
    assert "You changed it yourself" in _mails(post, 2)[1][1]; time.sleep(.2); assert len(post) == 2                     # the wrong try sent nothing
