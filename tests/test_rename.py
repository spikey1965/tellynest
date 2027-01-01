"""0.76: a new username. Everything of the account's goes with it."""
import json
import os
import time

import pytest
from fastapi.testclient import TestClient

from tellynest import auth, db, main, recorder
from test_player import env, person, web  # noqa: F401


def _names(c):
    """Every place a name is kept: {(table, column): values}"""
    out = {}
    for (t,) in [tuple(r) for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]:
        cols = [r["name"] for r in c.execute(f"PRAGMA table_info({t})").fetchall()]
        for col in cols:
            out[t, col] = [r[0] for r in c.execute(f"SELECT {col} FROM {t}").fetchall()]
    return out


def test_everything_moves(web, monkeypatch, tmp_path):
    monkeypatch.setattr(recorder, "DIR", str(tmp_path / "rec"))
    auth.set_user("kid@example.com", "correct-horse3"); auth.set_user("kid@example.community", "correct-horse4")       # the second only looks alike
    k, now = person("kid@example.com", "correct-horse3"), int(time.time())
    prof = "kid@example.com~tim"
    with db.conn() as c:
        c.execute("PRAGMA foreign_keys=OFF")
        if not c.execute("SELECT 1 FROM users WHERE username=?", (prof,)).fetchone():
            c.execute("INSERT INTO users(username, salt, hash, iterations, role, created, parent, display) VALUES(?,'00','00',1,'viewer',0,'kid@example.com','Tim')", (prof,))
        skip = {"users", "sessions"}
        for (t,) in [tuple(r) for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]:       # a row for each of them in every table with a username
            cols = c.execute(f"PRAGMA table_info({t})").fetchall()
            if t in skip or "username" not in [x["name"] for x in cols]: continue
            for i, who in enumerate(("Kid@Example.com", prof, "kid@example.community", "boss")):
                v = {x["name"]: 7000 + i if "INT" in x["type"] or "REAL" in x["type"] else "[]" if x["name"] in ("kept_by", "keys", "pool", "people", "seasons") else f"{t}{i}" for x in cols if x["notnull"] or x["pk"]}
                v["username"] = who
                if t == "recordings": v |= {"status": "done", "kept_by": json.dumps(["kid@example.com", "boss"])}
                if t == "nights": v["people"] = json.dumps(["boss", prof])
                if t == "petitions": v["home"] = "kid@example.com" if i < 2 else "boss"
                if t in ("reports", "subjobs"): v["who"] = who
                c.execute(f"INSERT INTO {t}({','.join(v)}) VALUES({','.join('?' * len(v))})", list(v.values()))
    os.makedirs(tmp_path / "rec" / recorder.folder("kid@example.com"))
    assert k.post("/api/account/username", json={"current": "wrong", "new": "robert"}).status_code == 400
    assert k.post("/api/account/username", json={"current": "correct-horse3", "new": "Robert"}).json() == {"username": "Robert"}
    with db.conn() as c:
        left = {w: [v for v in l if isinstance(v, str) and ("kid@example.com" in v.lower().replace("kid@example.community", ""))] for w, l in _names(c).items()}
        assert not {w: v for w, v in left.items() if v}                                                 # nowhere at all, whatever tables come later
        assert c.execute("SELECT parent FROM users WHERE display='Tim'").fetchone()[0] == "Robert"
        assert c.execute("SELECT count(*) FROM progress WHERE username='Robert' OR username LIKE 'Robert~%'").fetchone()[0] == 2
        assert json.loads(c.execute("SELECT kept_by FROM recordings LIMIT 1").fetchone()[0]) == ["Robert", "boss"]
        assert c.execute("SELECT count(*) FROM progress WHERE username='kid@example.community'").fetchone()[0] == 1           # someone else's stays theirs
    assert k.get("/api/library").json()["user"] == "Robert" and not (tmp_path / "rec" / recorder.folder("kid@example.com")).exists()       # still signed in
    c = TestClient(main.app); assert c.post("/api/login", json={"username": "kid@example.com", "password": "correct-horse3"}).status_code == 401
    assert c.post("/api/login", json={"username": "robert", "password": "correct-horse3"}).status_code == 200


def test_what_isnt_allowed(web):
    say = lambda new: web.post("/api/account/username", json={"current": "correct-horse", "new": new})
    assert "taken" in say("KID").json()["detail"] and say("a b").status_code == 400 and say("boss~x").status_code == 400 and say("ab").status_code == 400
    assert say("Boss").json() == {"username": "Boss"}                                                   # only the capitals
    with db.conn() as c: c.execute("INSERT INTO recordings(username, channel, chname, title, sub, descr, start, stop, status) VALUES('boss',1,'x','x','','',1,2,'recording')")
    assert "recording" in say("robert").json()["detail"] and web.get("/api/people").json()["people"][0]["username"] == "Boss"


def test_sign_in_with_the_email_address(web):
    say = lambda name, pw: TestClient(main.app).post("/api/login", json={"username": name, "password": pw})
    auth.set_email("kid", "Kid.Smith@example.com")
    assert say(" kid.smith@EXAMPLE.com ", "correct-horse2").status_code == 200 and say("kid", "correct-horse2").status_code == 200
    a, b = say("kid.smith@example.com", "wrong"), say("nobody@example.com", "wrong"); assert (a.status_code, a.json()) == (b.status_code, b.json())       # nothing given away
    assert say("kid.smith@example.com", "correct-horse").status_code == 401                             # boss's password doesn't open it
    assert "taken" in web.post("/api/account/username", json={"current": "correct-horse", "new": "kid.smith@example.com"}).json()["detail"]
    t = auth.invite("x", ["movies"], False, 1); assert "taken" in TestClient(main.app).post("/api/invite/accept", json={"token": t, "username": "kid.smith@example.com", "password": "long-enough-1"}).json()["detail"]
    auth.set_email("boss", "kid.smith@example.com"); assert say("kid.smith@example.com", "correct-horse2").status_code == 401            # shared: it can't say which
    assert say("kid", "correct-horse2").status_code == 200


def test_the_address_and_the_name_share_their_tries(web):
    auth.set_email("kid", "kid@example.com")
    for i in range(auth.NAME_FAILS):
        with pytest.raises(ValueError, match="Wrong"): auth.login(("kid", "kid@example.com")[i % 2], "nope", f"9.9.{i}.1", outside=True)
    with pytest.raises(ValueError, match="Too many"): auth.login("kid@example.com", "correct-horse2", "8.8.8.8", outside=True)
