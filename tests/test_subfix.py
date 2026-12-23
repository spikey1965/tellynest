"""0.69: subtitles through Bazarr: find, try different ones, fix the timing, put the old ones back"""
import glob
import json
import os
import threading
import time

import pytest
from fake_bazarr import SRT, Fake
from tellynest import auth, bazarr, db, library, subfix
from test_player import env, no_codes, person, web  # noqa: F401

A, B, C, D = (SRT((5, x), (8, x + "2")) for x in "abcd")


@pytest.fixture
def b(web, monkeypatch):
    monkeypatch.setattr(bazarr, "POLL", .03)
    mk = lambda p: next(x for x in glob.glob(f"{library.MEDIA}/{p}/**/*.mkv", recursive=True) if "trailer" not in x)
    f = Fake(mk("movies"), next(x for x in glob.glob(f"{library.MEDIA}/tv/**/*.mkv", recursive=True) if "S01E03" in x))
    assert web.post("/api/settings/bazarr", json={"change": {"main": {"url": f.url, "key": "k" * 32}}}).status_code == 200
    f.fid = web.get("/api/title/1").json()["items"][0]["files"][0]["id"]; f.srt = glob.glob(f"{library.MEDIA}/movies/**/*.en.srt", recursive=True)[0]
    yield f
    f.srv.shutdown()


def ask(web, b, what, sub="f0", fid=None):
    fid = fid or b.fid; r = web.post(f"/api/subs/{fid}/help", json={"what": what, "sub": sub}); assert r.status_code == 200, r.text
    assert web.get(f"/api/subs/{fid}/help/{r.json()['job']}").json() == {"wait": True} and subfix.once(subfix.load())
    return web.get(f"/api/subs/{fid}/help/{r.json()['job']}").json()


put = lambda b, t, p=None: open(p or b.srt, "w").write(t)
now = lambda b: {n.split("].")[-1]: bazarr.cues(t)[0][2] for n, t in bazarr.sidecars(b.film).items()}
names = lambda d: [s["name"] for s in d["subs"]]


def test_find_when_there_are_none(web, b):
    os.unlink(b.srt); p = web.post(f"/api/play/{b.fid}", json={}).json(); assert p["subhelp"] == {"find": True, "undo": False, "sync": []}
    assert ask(web, b, "find", "")["note"] == "None were found for this one."
    b.found = [{"id": "wrong", "text": D, "matches": ["title"]}, {"id": "de", "text": D, "lang": "de"}, {"id": "a", "text": A}]
    d = ask(web, b, "find", ""); assert d["ok"] and d["sub"] == "f0" and names(d) == ["en"] and now(b) == {"en.srt": "a"} and d["subhelp"] == {"find": False, "undo": False, "sync": ["f0"]}
    assert [x[1] for x in b.seen if x[0] == "POST"] == ["providers/movies", "movies/subtitles"]                       # and kept safe from its own upgrades
    assert "a" in web.get(f"/api/subs/{b.fid}/f0").text


def test_different_ones_never_the_same_again_and_back_to_the_first(web, b):
    put(b, A); web.post(f"/api/subs/{b.fid}/f0/shift", json={"shift": 1.5})
    b.found = [{"id": "copy", "text": A.replace("\r\n", "\n"), "provider": "z"}, {"id": "b", "text": B}, {"id": "c", "text": C, "hi": True}]
    d = ask(web, b, "other"); assert d["ok"] and now(b) == {"en.srt": "b"} and d["subhelp"]["undo"] and d["subs"][0]["shift"] == 0      # the copy of the first was tried and passed over
    d = ask(web, b, "other"); assert d["ok"] and now(b) == {"en.srt": "b", "en.hi.srt": "c"} and d["subs"][int(d["sub"][1:])]["name"] == "en.hi"
    d = ask(web, b, "other", d["sub"]); assert not d["ok"] and d["note"] == "No others were found." and now(b) == {"en.srt": "b", "en.hi.srt": "c"} and d["subhelp"]["undo"]
    d = ask(web, b, "undo", d["subs"][0]["id"]); assert d["ok"] and now(b) == {"en.srt": "a"} and d["sub"] == "f0" and d["subs"][0]["shift"] == 1.5 and not d["subhelp"]["undo"]
    assert web.post(f"/api/subs/{b.fid}/help", json={"what": "undo"}).status_code == 400


def test_nothing_different_leaves_what_was_there(web, b):
    put(b, A); b.found = [{"id": "x", "text": A}, {"id": "y", "text": A, "hi": True}]
    d = ask(web, b, "other"); assert not d["ok"] and now(b) == {"en.srt": "a"} and not d["subhelp"]["undo"]
    b.found = [{"id": "q", "text": B}]; b.refuse = {"q"}; d = ask(web, b, "other"); assert not d["ok"] and "tomorrow" in d["note"] and now(b) == {"en.srt": "a"}
    b.refuse = set(); assert ask(web, b, "other")["ok"]                                   # one that couldn't be fetched may be tried again
    b.limit = True; d = ask(web, b, "other"); assert d["note"] == bazarr.LIMIT and now(b) == {"en.srt": "b"}


def test_timing(web, b):
    put(b, A); d = ask(web, b, "sync"); assert d["ok"] and d["changed"] and "2.0 s later" in d["note"] and bazarr.cues(open(b.srt).read())[0][0] == 7
    assert ask(web, b, "undo")["ok"] and bazarr.cues(open(b.srt).read())[0][0] == 5
    b.shift = .04; d = ask(web, b, "sync"); assert d["ok"] and "already" in d["note"] and bazarr.cues(open(b.srt).read())[0][0] == 5 and not d["subhelp"]["undo"]
    b.shift, b.strict = -3.0, True; d = ask(web, b, "sync"); assert d["changed"] and "3.0 s earlier" in d["note"] and ask(web, b, "undo")["ok"]
    b.shift = 0; assert "as it was" in ask(web, b, "sync")["note"]
    odd = b.srt.replace(".en.srt", ".srt"); put(b, A, odd); s = web.post(f"/api/play/{b.fid}", json={}).json()
    i = next(x["id"] for x in s["subs"] if x["file"] == os.path.basename(odd)); assert i not in s["subhelp"]["sync"] and web.post(f"/api/subs/{b.fid}/help", json={"what": "sync", "sub": i}).status_code == 400


def test_an_episode(web, b):
    with db.conn() as c: r = c.execute("SELECT * FROM files WHERE path=?", (b.ep,)).fetchone()
    b.found = [{"id": "e", "text": A, "matches": ["series", "season"]}]; j = {"id": 1, "what": "find", "path": b.ep, "season": r["season"], "sub": "", "lang": "en", "tried": [], "old": {}}
    z = bazarr.Bazarr(b.url, "k" * 32); assert not z.run(j)["ok"]
    b.found = [{"id": "e", "text": A}]; assert z.run(j)["ok"] and [q["episodeid"] for m, w, q in b.seen if m == "POST"] == ["9", "9"] and len(bazarr.sidecars(b.ep)) == 1
    b.ep = "/nowhere/S/x/y.mkv"; assert "doesn't know" in z.run(j)["note"]
    assert "didn't answer" in bazarr.Bazarr("http://127.0.0.1:9", "k" * 32).run(j)["note"]


def test_who_may_ask_and_how_often(web, b):
    put(b, A); b.found = []; kid = person("kid", "correct-horse2")
    go = lambda w, what="other": w.post(f"/api/subs/{b.fid}/help", json={"what": what, "sub": "f0"})
    j = go(kid).json()["job"]; assert go(kid).json()["job"] == j and go(web).status_code == 400 and web.get(f"/api/subs/{b.fid}/help/{j}").status_code == 404
    subfix.once(subfix.load())
    for _ in range(9): assert go(kid).status_code == 200; subfix.once(subfix.load())
    assert "10 today" in go(kid).json()["detail"] and go(kid, "sync").status_code == 200; subfix.once(subfix.load())
    for _ in range(11): assert go(web).status_code == 200; subfix.once(subfix.load())
    assert go(web, "rm").status_code == 400
    name = web.post("/api/profiles", json={"display": "Kids", "maxage": 12, "unrated": True}).json()["name"]; assert web.post("/api/profiles/switch", json={"name": name}).status_code == 200
    assert web.post(f"/api/play/{b.fid}", json={}).json()["subhelp"] is None and go(web).status_code == 403; web.post("/api/profiles/switch", json={"name": "boss"})
    assert kid.get("/api/settings/bazarr").status_code == 403 and web.get("/api/settings/bazarr", headers={"X-Tellynest-Outside": "1"}).status_code == 404


def test_settings(web, b):
    s = web.get("/api/settings/bazarr"); assert "k" * 32 not in s.text and s.json()["links"]["main"] == {"name": "Bazarr", "url": b.url, "key": True} and s.json()["on"]
    assert os.stat(os.path.join(db.DATA, "bazarr.json")).st_mode & 0o777 == 0o600
    t = lambda **k: web.post("/api/settings/bazarr/test", json={"kind": "main", "url": b.url} | k); assert t().json() == {"ok": True, "said": "Connected to Bazarr 1.6.2."}
    assert not t(key="j" * 32).json()["ok"] and t(url="file:///etc/passwd").status_code == 400
    assert web.post("/api/settings/bazarr", json={"change": {"main": {"url": "http://10.0.0.9:1", "key": ""}}}).status_code == 400                  # the kept key doesn't go to another address
    subfix.keep_missing(bazarr.together([bazarr.Bazarr(b.url, "k" * 32).missing()] * 2)); m = web.get("/api/settings/bazarr").json()["missing"]
    assert m["episodes"] == 6 and m["shows"] == [["B", 4], ["A", 2]] and m["films"] == ["F", "F"]


def test_a_server_with_its_own_job(web, b):
    put(b, A); open(os.path.join(db.DATA, "host-jobs"), "w").close(); p = lambda: web.post(f"/api/play/{b.fid}", json={}).json()["subhelp"]
    assert p() is None and web.post("/api/settings/bazarr", json={"change": {}}).status_code == 403
    open(os.path.join(db.DATA, "subs-job"), "w").close(); assert p()["sync"] == ["f0"]
    j = web.post(f"/api/subs/{b.fid}/help", json={"what": "other", "sub": "f0"}).json()["job"]; assert os.path.exists(os.path.join(db.DATA, "subs-wanted"))
    got = subfix.pending(); assert [x["id"] for x in got] == [j] and subfix.pending() == [] and "k" * 32 not in json.dumps(got)
    with db.conn() as c: c.execute("UPDATE subjobs SET at=at-9999")
    assert "Try again" in web.get(f"/api/subs/{b.fid}/help/{j}").json()["note"]                       # it died: the person hears, and the next one can go
    subfix.done([{"id": j, "ok": True, "note": "late"}]); assert web.post(f"/api/subs/{b.fid}/help", json={"what": "other", "sub": "f0"}).status_code == 200
    os.utime(os.path.join(db.DATA, "subs-job"), (1, 1)); assert p() is None


def test_changed_by_someone_else_since(web, b):
    put(b, A); b.found = [{"id": "b", "text": B}, {"id": "c", "text": C}]; assert ask(web, b, "other")["subhelp"]["undo"]
    put(b, D); assert not web.post(f"/api/play/{b.fid}", json={}).json()["subhelp"]["undo"]              # Bazarr or a person put another there: not ours to undo
    ask(web, b, "other"); assert now(b) == {"en.srt": "c"} and ask(web, b, "undo")["ok"] and now(b) == {"en.srt": "d"}
