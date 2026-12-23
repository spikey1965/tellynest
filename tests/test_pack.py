"""0.70: Pack for a trip"""
import json
import os
import shutil
import subprocess
import threading
import time

import pytest
from fastapi.testclient import TestClient
from tellynest import db, library, main, media, pack, recorder, settings
from test_player import env, no_codes, person, web  # noqa: F401


@pytest.fixture
def t(web, tmp_path, monkeypatch):
    os.makedirs(tmp_path / "rec"); monkeypatch.setattr(recorder, "DIR", str(tmp_path / "rec")); monkeypatch.setattr(pack, "TICK", .05); monkeypatch.setattr(pack, "MIN_FREE", 0)
    pack._halt.clear(); pack.now.update(id=None, part=0, resting=False)
    film = next(f"{r}/{n}" for r, _, l in os.walk(f"{library.MEDIA}/movies") for n in l if "h264" in n and n.endswith(".mkv"))
    for r, _, l in os.walk(f"{library.MEDIA}/tv"):
        for n in l: shutil.copy(film, f"{r}/{n}")
    show = next(r for r, _, l in os.walk(f"{library.MEDIA}/tv") if l)
    for n in ("S01E04 - Four", "S01E05 - Five"): shutil.copy(film, f"{show}/Show (2021) - {n} [HDTV-720p].mkv")
    library.scan(); ts = {x["kind"]: x["id"] for x in web.get("/api/library").json()["titles"]}
    class T: pass
    x = T(); x.film, x.show, x.path, x.dir = ts["film"], ts["show"], film, show
    return x


plan = lambda w, ids, hours=1, q="480": w.post("/api/trip/plan", json={"titles": ids, "hours": hours, "quality": q})
add = lambda w, items, q="480": w.post("/api/trip", json={"files": [x["file"] for x in items], "quality": q})
listing = lambda w: w.get("/api/trip").json()["items"]
go = lambda: pack.once(threading.Event())
info = lambda p: json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", p], capture_output=True, text=True).stdout)


def test_plan_pack_download_watch(web, t):
    d = plan(web, [t.show, t.film]).json(); assert [x["title"] for x in d["items"]] == ["Show S1 E1–2", "Test Film", "Show S1 E3", "Show S1 E4", "Show S1 E5"] and d["size"] == sum(x["size"] for x in d["items"]) and d["room"] > 0
    assert [x["title"] for x in plan(web, [t.show, t.film], .5).json()["items"]] == [x["title"] for x in d["items"]] and listing(web) == []         # each is a minute long, so all of it is needed
    assert add(web, d["items"][:2]).json() == {"added": 2} and add(web, d["items"][:2]).json() == {"added": 0} and [x["state"] for x in listing(web)] == ["queued"] * 2
    assert web.get(f"/api/trip/{listing(web)[0]['id']}/file").status_code == 404 and go() and go() and not go()
    a, b = listing(web); assert (a["state"], b["state"]) == ("ready", "ready") and a["until"] > time.time() + 13 * 86400
    r = web.get(f"/api/trip/{b['id']}/file"); assert r.headers["content-type"] == "video/mp4" and 'Test%20Film.mp4' in r.headers["content-disposition"] or "Test Film.mp4" in r.headers["content-disposition"]
    p = web.get(f"/api/trip/{b['id']}/file", headers={"Range": "bytes=100-199"}); assert p.status_code == 206 and p.content == r.content[100:200]              # a download that stopped can carry on
    i = info(pack.file(b["id"])); assert [(s["codec_name"], s.get("channels")) for s in i["streams"]][:3] == [("h264", None), ("aac", 2), ("mov_text", None)] and abs(float(i["format"]["duration"]) - 60) < 2 and i["streams"][2]["disposition"]["default"] == 0
    assert r.content[:4000].find(b"moov") > 0                                                                                                              # it can start before all of it is there
    assert web.post(f"/api/trip/{a['id']}/watched", json={}).status_code == 200 and not os.path.exists(pack.file(a["id"])) and [x["id"] for x in listing(web)] == [b["id"]]
    assert [x["title"] for x in plan(web, [t.show]).json()["items"]] == ["Show S1 E3", "Show S1 E4", "Show S1 E5"]                                          # both halves of the double one count
    assert {e["ep"]: e["done"] for e in web.get(f"/api/title/{t.show}").json()["items"]}[1]
    assert web.post(f"/api/trip/{b['id']}/remove", json={}).status_code == 200 and os.listdir(pack.folder()) == [] and web.post(f"/api/trip/{b['id']}/remove", json={}).status_code == 404


def test_shows_carry_on_from_the_last_one_watched(web, t):
    web.post(f"/api/watched/{t.show}", json={"season": 1, "ep": 4, "done": True}); names = [x["title"] for x in plan(web, [t.show]).json()["items"]]; assert names == ["Show S1 E5"]
    web.post(f"/api/watched/{t.show}", json={"season": 1, "ep": 5, "done": True}); assert [x["title"] for x in plan(web, [t.show]).json()["items"]] == ["Show S1 E1–2", "Show S1 E3"]


def test_big_ones_are_made_smaller_and_hdr_is_never_first(web, t):
    p = lambda **k: {"duration": 3600, "video": dict(codec="hevc", pix="yuv420p10le", w=3840, h=2160, dv=None, hdr=True, interlaced=False) | k}
    assert pack.plan(p(), 40_000_000_000, "720")[:3] == ("convert", 720, 4000) and 1.8e9 < pack.plan(p(), 40_000_000_000, "720")[3] < 2e9 and 0.7e9 < pack.plan(p(), 40_000_000_000, "480")[3] < 0.8e9
    assert pack.plan(p(codec="h264", pix="yuv420p", w=1280, h=720, hdr=False), 1_500_000_000, "720")[0] == "copy" and pack.plan(p(codec="h264", pix="yuv420p", w=1280, h=720, hdr=False), 6_000_000_000, "720")[0] == "convert"
    with pytest.raises(media.CantPlay): pack.plan(p(dv=5), 1, "720")
    f = lambda i, **k: dict(id=i, probe=None, uhd=0, label="", size=1) | k
    assert pack.best([f(1, uhd=1), f(2, label="WEBDL-1080p HDR"), f(3)])["id"] == 3 and pack.best([f(1, uhd=1)])["id"] == 1
    big = f"{t.dir}/Show (2021) - S02E01 - Big [HDTV-1080p].mkv"; subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=25:d=6", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", big], check=True); library.scan()
    with db.conn() as c: i = c.execute("SELECT id FROM files WHERE path=?", (big,)).fetchone()["id"]
    assert add(web, [{"file": i}]).status_code == 200 and go(); x = listing(web)[0]; assert x["state"] == "ready", x
    s = info(pack.file(x["id"]))["streams"]; assert len(s) == 1 and s[0]["height"] == 480                                     # no sound in it at all


def test_playing_comes_first(web, t):
    assert add(web, plan(web, [t.film]).json()["items"]).status_code == 200
    with db.conn() as c: fid = c.execute("SELECT id FROM files WHERE path=?", (t.path,)).fetchone()["id"]
    real, hits = pack.args, []
    def slow(*a, **k): return (lambda x: x[:x.index("-i")] + ["-re"] + x[x.index("-i"):])(real(*a, **k))
    pack.args = slow
    try:
        w = threading.Thread(target=go); w.start(); time.sleep(1.2)
        d = web.post(f"/api/play/{fid}", json={"quality": "480"}).json(); assert d["mode"] == "convert"
        time.sleep(.5); x = listing(web)[0]; assert x["state"] == "working" and x["resting"]; one = listing(web)[0]["part"]; time.sleep(.8); assert listing(web)[0]["part"] == one
        web.post(f"/api/stop/{d['sid']}"); time.sleep(1.5); x = listing(web)[0]; assert not x["resting"] and x["part"] > one
        web.post(f"/api/trip/{x['id']}/remove", json={}); w.join(10); assert not w.is_alive() and listing(web) == [] and os.listdir(pack.folder()) == []           # cancelled half way: nothing is left behind
    finally: pack.args = real


def test_a_restart_begins_it_again_and_old_ones_go(web, t):
    add(web, plan(web, [t.film, t.show]).json()["items"][:2]); os.makedirs(pack.folder())
    a, b = [x["id"] for x in listing(web)]
    with db.conn() as c: c.execute("UPDATE packed SET state='working' WHERE id=?", (a,))
    for n in (f"{a}.part", f"{a}.vtt", "999.mp4", "notes.txt"): open(f"{pack.folder()}/{n}", "w").close()
    pack.tidy(True); assert os.listdir(pack.folder()) == ["notes.txt"] and [x["state"] for x in listing(web)] == ["queued", "queued"] and go() and go()
    with db.conn() as c: c.execute("UPDATE packed SET until=5 WHERE id=?", (a,))
    pack.tidy(); assert [x["id"] for x in listing(web)] == [b] and sorted(os.listdir(pack.folder())) == sorted([f"{b}.mp4", "notes.txt"])
    media.sweep(); assert os.path.exists(pack.file(b))


def test_limits_and_switches(web, t, monkeypatch):
    items = plan(web, [t.film, t.show]).json()["items"]; monkeypatch.setattr(pack, "GB", items[0]["size"] // 50 + 1)                 # room for one of them
    assert "room" in add(web, items).json()["detail"] and listing(web) == [] and add(web, items[:1]).status_code == 200 and add(web, items[1:2]).status_code == 400
    assert web.post("/api/settings", json={"pack": {"each": 7}}).status_code == 400 and web.post("/api/settings", json={"pack": {"on": 0}}).status_code == 200
    assert web.get("/api/library").json()["trip"] is False and plan(web, [t.film]).status_code == 409 and "off" in web.get("/api/trip").json()["why"] and not go() and listing(web)[0]["state"] == "queued"
    settings.save({"pack": {"on": 1}, "encode": {"never": 1}}); assert "Converting" in web.get("/api/trip").json()["why"]
    settings.save({"encode": {"never": 0}, "convert": {"quality": 480}}); assert web.get("/api/trip").json()["qualities"] == ["480"] and plan(web, [t.film], q="720").status_code == 400
    assert web.get("/api/settings/converting").json()["packs"]["waiting"] == 1


def test_only_yours_and_only_what_you_may_see(web, t):
    items = plan(web, [t.film]).json()["items"]; add(web, items); go(); i = listing(web)[0]["id"]; k = person("kid", "correct-horse2")
    assert listing(k) == [] and [k.get(f"/api/trip/{i}/file").status_code, k.post(f"/api/trip/{i}/remove", json={}).status_code, k.post(f"/api/trip/{i}/watched", json={}).status_code] == [404] * 3
    assert TestClient(main.app).get(f"/api/trip/{i}/file").status_code == 401 and web.get(f"/api/trip/{i}/file", headers={main.OUTSIDE: "1"}).status_code in (403, 404)
    n = web.post("/api/profiles", json={"display": "Little", "maxage": 12}).json()["name"]; web.post("/api/profiles/switch", json={"name": n})
    with db.conn() as c: c.execute("UPDATE titles SET cert='U'")
    add(web, plan(web, [t.film]).json()["items"]); go(); j = listing(web)[0]["id"]; assert j != i and web.get(f"/api/trip/{j}/file").status_code == 200
    with db.conn() as c: c.execute("UPDATE titles SET cert='18' WHERE id=?", (t.film,))
    assert web.get(f"/api/trip/{j}/file").status_code == 404 and plan(web, [t.film]).json()["items"] == [] and add(web, items).status_code == 404
    with db.conn() as c: c.execute("UPDATE titles SET cert='U'"); c.execute("UPDATE users SET st_weekday=60, st_weekend=60 WHERE username=?", (n,))
    assert plan(web, [t.show]).status_code == 403 and "grown-up" in add(web, items).json()["detail"]


def test_a_broken_file_says_so_and_the_rest_go_on(web, t):
    add(web, plan(web, [t.film, t.show]).json()["items"][:2]); os.unlink(t.path); assert go() and go()
    d = {x["title"]: x for x in listing(web)}; assert d["Test Film"]["state"] == "failed" and "Pack it again" in d["Test Film"]["note"] and d["Show S1 E1–2"]["state"] == "ready"


def test_subtitles_start_on_only_for_people_who_want_them(web, t):
    web.post("/api/languages", json={"audio": "eng", "subs": "always", "sublang": "eng"}); assert web.get("/api/library").json()["languages"]["subs"] == "always"
    add(web, plan(web, [t.film]).json()["items"]); assert go(); s = info(pack.file(listing(web)[0]["id"]))["streams"][2]; assert s["disposition"]["default"] == 1 and s["tags"]["language"] == "eng"
