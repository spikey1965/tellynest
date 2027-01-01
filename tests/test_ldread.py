"""Library Doctor's read-only key and what it can read."""
import json, os, subprocess, time
from fastapi.testclient import TestClient
from tellynest import auth, db, ldread, library, main, media, titleinfo
from test_player import env, web          # noqa: F401  (fixtures)

H = lambda k: {"X-Tellynest-Key": k}


def key(web):
    return web.post("/api/settings/ldkey", json={}).json()["key"]


def anon():
    return TestClient(main.app)


def test_the_key_opens_only_its_own_pages(web):
    c = anon()
    assert c.get("/api/ld/info").status_code == 401 and c.get("/api/ld/info", headers=H("")).status_code == 401
    k = key(web); assert k.startswith("tnk_") and len(k) > 40
    assert c.get("/api/ld/info", headers=H(k)).json()["version"] == main.VERSION
    assert c.get("/api/ld/info", headers=H(k + "x")).status_code == 401
    for u in ("/api/library", "/api/settings", "/api/dashboard", "/api/settings/ldkey", "/api/title/1"):
        assert c.get(u, headers=H(k)).status_code == 401, u
        assert c.get(u, headers={"Authorization": "Bearer " + k}).status_code == 401, u
    for u in ("/api/scan", "/api/settings/ldkey", "/api/settings/ldkey/remove"): assert c.post(u, json={}, headers=H(k)).status_code == 401, u
    assert web.get("/api/ld/info").status_code == 401                      # an admin's sign-in isn't the key either
    assert c.get("/api/ld/info", headers=H(k) | {main.OUTSIDE: "1"}).status_code == 404         # home only
    assert web.get("/api/settings/ldkey", headers={main.OUTSIDE: "1"}).status_code in (403, 404)


def test_the_key_is_hashed_replaced_and_removed(web):
    a = key(web); p = os.path.join(db.DATA, "ldkey.json")
    assert a not in open(p).read() and oct(os.stat(p).st_mode & 0o777) == "0o600"
    c = anon(); one = c.get("/api/ld/info", headers=H(a)).json()["id"]; assert one
    b = key(web); assert c.get("/api/ld/info", headers=H(a)).status_code == 401
    assert c.get("/api/ld/info", headers=H(b)).json()["id"] == one         # the same server, so Library Doctor keeps its history
    assert web.get("/api/settings/ldkey").json()["used"] and b not in web.get("/api/settings/ldkey").text
    assert web.post("/api/settings/ldkey/remove", json={}).json() == {"ok": True}
    assert c.get("/api/ld/info", headers=H(b)).status_code == 401 and web.get("/api/settings/ldkey").json()["on"] is False
    k = TestClient(main.app); k.post("/api/login", json={"username": "kid", "password": "correct-horse2"})
    assert k.get("/api/settings/ldkey").status_code == 403 and k.post("/api/settings/ldkey", json={}).status_code == 403


def test_libraries_and_items(web, env):
    c = anon(); h = H(key(web)); get = lambda u, **q: c.get("/api/ld/" + u, params=q, headers=h).json()
    assert [(x["id"], x["kind"]) for x in get("libraries")["libraries"]] == [("movies", "film"), ("tv", "show")]          # empty folders aren't libraries
    f = get("items", library="movies", kind="film"); assert f["total"] == 1
    f = f["items"][0]; assert f["ids"] == {"tmdb": "1"} and f["year"] == 2020 and len(f["files"]) == 1 and f["files"][0]["known"] is False
    assert not f["files"][0]["path"].endswith("trailer.mkv")
    assert get("item", id=f["id"])["id"] == f["id"] and c.get("/api/ld/item", params={"id": "film|movies||nope"}, headers=h).status_code == 404
    e = get("items", library="tv", kind="episode")["items"]; assert [(x["ep"], x["ep_end"]) for x in e] == [(1, 2), (3, 3)]
    s = get("items", library="tv", kind="show")["items"][0]; assert s["episodes"] == 2 and s["ids"] == {"tvdb": "2"} and e[0]["show"] == s["id"]
    assert get("items", library="tv", kind="season")["items"][0]["id"] == e[0]["season_id"]
    assert len(get("items", library="tv", kind="episode", show="show:tvdb:2")["items"]) == 2
    for bad in ({"library": "sports", "kind": "show"}, {"library": "../etc", "kind": "film"}, {"library": "tv", "kind": "x"}): assert c.get("/api/ld/items", params=bad, headers=h).status_code == 400


def test_a_4k_and_a_1080p_copy_are_never_one_item(web, env):
    d = f"{library.MEDIA}/movie4k/Test Film (2020) {{tmdb-1}}"; os.makedirs(d); open(d + "/Test Film (2020) [2160p].mkv", "w").write("x"); library.scan()
    for lib in ("movies", "movie4k"):
        x = ldread.items(lib, "film")["items"]; assert len(x) == 1 and len(x[0]["files"]) == 1 and f"/{lib}/" in x[0]["files"][0]["path"]


def test_two_copies_are_measured_and_a_double_episode_is_not_a_copy(web, env):
    d = f"{library.MEDIA}/movies/Test Film (2020) {{tmdb-1}}"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=5:d=60", "-c:v", "libx264", d + "/Test Film (2020) - second.mkv"], check=True)
    one = f"{library.MEDIA}/tv/Show (2021) {{tvdb-2}}/Season 01/Show - S01E01.mkv"; open(one, "w").write("x"); library.scan()
    fs = ldread.items("movies", "film")["items"][0]["files"]; assert sorted(f["height"] for f in fs) == [180, 360] and all(f["known"] and f["duration"] > 59000 for f in fs)
    assert [len(x["files"]) for x in ldread.items("tv", "episode")["items"]] == [1, 1, 1]
    open(d + "/Test Film (2020) - broken.mkv", "wb").write(b"\0" * 5000); library.scan()
    assert sorted(f["known"] for f in ldread.items("movies", "film")["items"][0]["files"]) == [False, True, True]


def test_unmatched_and_no_poster_only_when_it_was_looked_up(web, env):
    os.makedirs(d := f"{library.MEDIA}/movies/Odd Name (2011)"); open(d + "/a.mkv", "w").write("x"); library.scan()
    look = lambda: {x["title"]: x for x in ldread.items("movies", "film")["items"]}
    x = look(); assert x["Odd Name"]["matched"] is None and x["Odd Name"]["poster"] is None and x["Test Film"]["matched"] is True and x["Test Film"]["poster"] is None
    now = time.time(); titleinfo._save({"film:name:odd name:2011": {"at": now, "tmdb": 0, "name": "Odd Name"}, "film:tmdb:1": {"at": now, "tmdb": 1, "name": "Test Film"}})
    x = look(); assert x["Odd Name"]["matched"] is False and x["Test Film"]["poster"] is False
    todo = lambda: [t[0] for t in titleinfo.todo(titleinfo.load())]; assert todo() == ["show:tvdb:2"]
    ldread.rescan(x["Odd Name"]["id"]); assert sorted(todo()) == ["film:name:odd name:2011", "show:tvdb:2"]
    titleinfo._ask.clear()


def test_pages(web):
    with db.conn() as c:
        for i in range(2300):
            t = c.execute("INSERT INTO titles(key,kind,title,year) VALUES(?,?,?,?)", (f"film:tmdb:{5000 + i}", "film", f"P {i:04}", 2000)).lastrowid
            c.execute("INSERT INTO files(title_id,root,path,size,mtime) VALUES(?,?,?,?,?)", (t, "movies", f"/m/{i}.mkv", 1, 1))
    seen, at = [], 0
    while got := ldread.items("movies", "film", at, 99999)["items"]:
        assert len(got) <= 1000; seen += [x["id"] for x in got]; at += len(got)
    assert len(seen) == len(set(seen)) == 2301


def test_rescan_sees_a_deleted_file(web, env):
    c = anon(); h = H(key(web)); p = ldread.items("tv", "episode")["items"][1]["files"][0]["path"]; os.remove(p)
    assert c.post("/api/ld/rescan", json={}, headers=h).json() == {"ok": True}
    for _ in range(50):
        time.sleep(.1)
        if not c.get("/api/ld/info", headers=h).json()["scanning"]: break
    assert ldread.items("tv", "episode")["total"] == 1
