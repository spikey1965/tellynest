"""0.76: Discover without a server job, and requests straight to Radarr and Sonarr"""
import http.server, json, os, shutil, threading, time, urllib.parse
import pytest
from tellynest import arrs, asks, db, discfill, discover, downloads, filmography, library, main, people
from test_player import env, no_codes, pair, person, web          # noqa: F401

KEY = "0123456789abcdef" * 2


class Fake:
    """Radarr and Sonarr in one: what's asked of it is kept, and it can be away or say no"""
    def __init__(self):
        self.movies, self.series, self.eps, self.log, self.down, self.bad = [], [], {}, [], False, None
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def out(self, code, d):
                b = json.dumps(d).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

            def go(self):
                u = urllib.parse.urlparse(self.path); app, path = u.path.split("/api/v3/"); q = dict(urllib.parse.parse_qsl(u.query))
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or "null")
                if me.down: return self.out(503, {})
                if self.command != "GET":
                    me.log.append((self.command, app.strip("/"), path, body))
                    if me.bad: return self.out(400, me.bad)
                self.out(*me.answer(self.command, path, q, body))
            do_GET = do_POST = do_PUT = go
        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}"

    def answer(self, how, path, q, body):
        if path == "qualityprofile": return 200, [{"id": 3, "name": "720p"}, {"id": 4, "name": "1080p"}, {"id": 5, "name": "4K"}]
        if path == "rootfolder": return 200, [{"path": "/other", "accessible": True}, {"path": "/media/movies", "accessible": True}, {"path": "/media/tv", "accessible": True}]
        if path == "movie/lookup/tmdb": return 200, {"title": "New Film", "year": 2026, "tmdbId": int(q["tmdbId"]), "id": 0}
        if path == "series/lookup": return 200, [{"title": "Long Show", "tvdbId": int(q["term"][5:]), "tmdbId": 900, "ended": False, "seasons": [{"seasonNumber": n, "monitored": n > 0} for n in range(4)]}]
        if path == "movie" and how == "GET": return 200, [m for m in self.movies if "tmdbId" not in q or m["tmdbId"] == int(q["tmdbId"])]
        if path == "movie":
            self.movies.append(body | {"id": len(self.movies) + 1, "path": f"{body['rootFolderPath']}/{body['title']} ({body['year']})", "hasFile": False, "isAvailable": True}); return 201, self.movies[-1]
        if path == "series" and how == "GET": return 200, [s for s in self.series if "tvdbId" not in q or s["tvdbId"] == int(q["tvdbId"])]
        if path == "series":
            i = len(self.series) + 1; self.series.append(body | {"id": i, "path": f"{body['rootFolderPath']}/{body['title']}"})
            self.eps[i] = [{"id": i * 100 + s * 10 + e, "seasonNumber": s, "episodeNumber": e, "monitored": True, "hasFile": False, "airDateUtc": "2020-01-01T00:00:00Z"} for s in range(4) for e in (1, 2)]
            return 201, self.series[-1]
        if path.startswith("series/"):
            i = int(path[7:]) - 1
            if how == "PUT": self.series[i] = body
            return 200, self.series[i]
        if path.startswith("movie/"): self.movies[int(path[6:]) - 1] = body; return 202, body
        if path == "episode": return 200, self.eps[int(q["seriesId"])]
        return 201, {}

    def said(self, path): return [b for _, _, p, b in self.log if p == path]


FILM = {"key": "film:tmdb:77", "kind": "film", "tmdb": 77, "title": "New Film", "year": 2026, "poster": "m77-p.jpg", "genres": [], "cast": []}
SHOW = {"key": "show:tvdb:88", "kind": "show", "tmdb": 900, "tvdb": 88, "title": "Long Show", "year": 2020, "poster": "t900-p.jpg", "genres": [], "cast": []}


@pytest.fixture
def arr(web, monkeypatch):
    f = Fake(); asks.INDEX.clear(); monkeypatch.setattr(asks, "WAIT_EPISODES", 0)
    monkeypatch.setattr(asks, "send_now", lambda key, wait=0: (asks.process(), db_row(key))[1])
    json.dump({"made": int(time.time()), "rows": [{"slug": "x", "name": "New", "items": [FILM, SHOW]}]}, open(f"{db.DATA}/discover.json", "w"))
    assert web.get("/api/discover").json()["may_request"] is False and web.post("/api/discover/request", json={"key": FILM["key"]}).status_code == 409        # nothing connected: nowhere to send it
    assert web.post("/api/settings/arrs", json={"change": {"movies": {"url": f.url + "/radarr", "key": "k" * 32}, "tv": {"url": f.url + "/sonarr", "key": "k" * 32}}}).status_code == 200
    yield f
    f.srv.shutdown(); asks.INDEX.clear()


def db_row(key):
    with db.conn() as c: return c.execute("SELECT state, note FROM requests WHERE key=?", (key,)).fetchone()


def card(web, key): return next(i for r in web.get("/api/discover").json()["rows"] for i in r["items"] if i["key"] == key)
def ask(web, item, **k): return web.post("/api/discover/request", json={"key": item["key"], "pick": ("movies" if item["kind"] == "film" else "tv") + ":4"} | k)


def test_a_film_goes_to_radarr_once_with_the_quality_picked(web, arr):
    d = web.get("/api/discover/choices", params={"key": FILM["key"]}).json(); assert [o["name"] for o in d["options"]] == ["720p", "1080p", "4K"] and d["pick"] == "movies:4"
    assert card(web, FILM["key"])["ask"] == "new" and ask(web, FILM, pick="movies:5").json()["state"] == "requested"
    m, = arr.said("movie"); assert (m["qualityProfileId"], m["rootFolderPath"], m["tmdbId"], m["monitored"], m["addOptions"]["searchForMovie"]) == (5, "/media/movies", 77, True, True)
    assert card(web, FILM["key"])["ask"] == ""; ask(web, FILM); assert len(arr.said("movie")) == 1 and arr.movies[0]["qualityProfileId"] == 5          # again: searched for, not added twice, quality left alone
    asks.process(); assert db_row(FILM["key"])["state"] == "downloading"
    for bad in ("", "tv:4", "movies:x", "nope:1"): assert ask(web, FILM, pick=bad).status_code == 400
    assert ask(web, FILM | {"key": "film:tmdb:5"}).status_code == 404 and discover.STATES["queued"] == "Requested, sending to Seerr"


def test_a_quality_that_has_gone(web, arr):
    r = ask(web, FILM, pick="movies:9").json(); assert r["state"] == "failed" and "quality" in r["note"] and not arr.said("movie") and card(web, FILM["key"])["ask"] == "new"


def test_a_film_added_in_radarr_itself(web, arr):
    arr.movies.append({"id": 1, "tmdbId": 77, "title": "New Film", "monitored": True, "hasFile": False, "isAvailable": False, "path": "/media/movies/New Film (2026)", "qualityProfileId": 5}); asks.look()
    c = card(web, FILM["key"]); assert c["ask"] == "" and c["request"]["said"] == "Already in Radarr" and "isn't out yet" in c["request"]["note"]
    arr.movies[0]["monitored"] = False; asks.look(); assert card(web, FILM["key"])["ask"] == "new"
    assert [o["name"] for o in web.get("/api/discover/choices", params={"key": FILM["key"]}).json()["options"]] == ["4K, as set in Radarr"]
    ask(web, FILM, pick="movies:0"); assert not arr.said("movie") and arr.said("movie/1")[0]["monitored"] and arr.said("command") == [{"name": "MoviesSearch", "movieIds": [1]}]


def test_only_the_seasons_picked(web, arr):
    d = web.get("/api/discover/choices", params={"key": SHOW["key"]}).json(); assert [s["n"] for s in d["seasons"]["tv"]] == [1, 2, 3, 0] and d["ended"] is False
    assert ask(web, SHOW).status_code == 400 and ask(web, SHOW, seasons=[2]).json()["state"] == "requested"
    s, = arr.said("series"); assert s["monitorNewItems"] == "none" and s["addOptions"]["searchForMissingEpisodes"] is False and s["rootFolderPath"] == "/media/tv"
    on = lambda: [x["seasonNumber"] for x in arr.series[0]["seasons"] if x["monitored"]]
    assert on() == [2] and arr.said("command") == [{"name": "SeasonSearch", "seriesId": 1, "seasonNumber": 2}]
    assert card(web, SHOW["key"])["ask"] == "more"; ask(web, SHOW, seasons=[3], more=True)                       # another season later: added to what's there
    assert on() == [2, 3] and len(arr.said("series")) == 1 and arr.said("command")[1:] == [{"name": "SeasonSearch", "seriesId": 1, "seasonNumber": 3}] and arr.series[0]["monitorNewItems"] == "all"


def test_a_series_that_was_switched_off_doesnt_start_again_whole(web, arr):
    ask(web, SHOW, seasons=[1]); s = arr.series[0]; s["monitored"] = False
    for x in s["seasons"]: x["monitored"] = True
    ask(web, SHOW, seasons=[3]); assert [x["seasonNumber"] for x in arr.series[0]["seasons"] if x["monitored"]] == [3]


def test_away_then_back_and_no(web, arr):
    arr.down = True; r = ask(web, FILM).json(); assert r["state"] == "queued" and "keeps trying" in r["note"]
    arr.down = False; asks.process(); assert db_row(FILM["key"])["state"] == "requested" and len(arr.said("movie")) == 1
    arr.bad = [{"propertyName": "Path", "errorMessage": "Path is already configured"}]; r = ask(web, SHOW, seasons=[1]).json(); assert r["state"] == "failed" and "Path is already configured" in r["note"]
    arr.bad = None; assert ask(web, SHOW, seasons=[1]).json()["state"] == "requested"
    arr.movies.clear(); asks.process(); assert "taken out" in db_row(FILM["key"])["note"]


def test_it_arrives_in_a_folder_without_a_number(web, arr):
    """The library calls it by its folder's name, Discover by TMDB's number: they have to meet"""
    ask(web, FILM); web.post("/api/discover/watchlist", json={"key": FILM["key"], "on": True}); arr.movies[0]["hasFile"] = True
    p = f"{library.MEDIA}/movies/New Film (2026)"; os.makedirs(p); src = f"{library.MEDIA}/movies/Test Film (2020) {{tmdb-1}}"
    shutil.copy(next(os.path.join(src, f) for f in os.listdir(src) if f.endswith("[h264].mkv")), f"{p}/New Film.mkv")
    assert asks.process() is True and db_row(FILM["key"])["state"] == "available"; library.scan()
    c = card(web, FILM["key"]); t = next(t for t in web.get("/api/library").json()["titles"] if t["title"] == "New Film")
    assert c["id"] == t["id"] and c["ask"] == "" and c["saved"] and c["request"] is None and web.get("/api/library").json()["watchlist"] == [t["id"]] and web.get("/api/library").json()["watchlist_more"] == []
    n = web.get("/api/notices").json()["items"]; assert [(x["text"], x["title_id"]) for x in n] == [("Ready to watch: New Film", t["id"])]
    asks.INDEX.clear()
    with db.conn() as c: c.execute("INSERT INTO credited VALUES('film:name:new film:2026', 77, 1)")
    assert card(web, FILM["key"])["id"] == t["id"]                                                              # also without Radarr, from what TMDB said about the folder


def test_badges_by_number(web, arr):
    json.dump({"made": int(time.time()), "items": [{"key": "film:name:new film:2026", "lib": "movies", "s": None, "e": None, "state": "downloading", "id": "a", "size": 100, "left": 50, "secs": 60}], "missing": [],
               "names": {"film:name:new film:2026": "film:tmdb:77"}}, open(f"{db.DATA}/queue.json", "w"))
    assert web.get("/api/downloads").json()["by_key"]["film:tmdb:77"]["pct"] == 50


def test_who_may(web, arr):
    k = person("kid", "correct-horse2"); assert web.post("/api/people/kid/requests", json={"how": "no", "most": 5}).status_code == 200; assert ask(k, FILM).status_code == 403 and k.get("/api/discover/choices", params={"key": FILM["key"]}).status_code == 403
    d = k.get("/api/discover").json(); assert not d["may_request"] and all(i["ask"] == "" and i["request"] is None for r in d["rows"] for i in r["items"])
    assert web.post("/api/discover/request", json={"key": FILM["key"], "pick": "movies:4"}, headers={main.OUTSIDE: "1"}).json()["state"] == "waiting"          # away from home it waits for a yes at home
    tv, _, key = pair(web); h = {"Authorization": "Bearer " + key}; assert tv.post("/api/discover/request", json={"key": FILM["key"], "pick": "movies:4"}, headers=h).status_code == 403 and tv.get("/api/discover/choices", params={"key": FILM["key"]}, headers=h).status_code == 403
    assert arr.log == []


def test_a_server_with_its_own_jobs_is_left_alone(web, arr):
    open(f"{db.DATA}/host-jobs", "w").close(); r = web.post("/api/discover/request", json={"key": FILM["key"]}).json(); assert r == {"state": "queued", "said": "Requested, sending to Seerr"}
    assert discover.pending()[0]["key"] == FILM["key"] and not asks.process() and arr.log == [] and asks.conns() == {} and not discfill.on() and web.get("/api/discover/search", params={"q": "abc"}).status_code == 409
    assert web.get("/api/discover").json()["own"] is False and web.get("/api/discover/choices", params={"key": FILM["key"]}).status_code == 409


# ---------- TMDB ----------
@pytest.fixture
def tmdb(web, monkeypatch):
    today = time.strftime("%Y-%m-%d"); seen = []
    def client(key, api=None):
        def get(path, **q):
            seen.append(path)
            if path == "search/multi": return {"results": [{"media_type": "person", "id": 1, "name": "X"}, {"media_type": "movie", "id": 77, "title": "New Film", "release_date": "2026-02-02", "poster_path": "/a.jpg"}, {"media_type": "movie", "id": 5, "title": "Rude", "adult": True},
                                                           {"media_type": "movie", "id": 1, "title": "Test Film"}, {"media_type": "tv", "id": 900, "name": "Long Show", "first_air_date": "2020-01-01"}]}
            if path.startswith(("discover/movie", "movie/now")): return {"results": [{"id": 100 + n, "release_date": today} for n in range(12)]}
            if path.startswith(("discover/tv", "trending")): return {"results": [{"id": 300 + n, "media_type": "tv", "genre_ids": []} for n in range(12)]}
            if path == "movie/404": return None
            if path.startswith("movie/"): return {"id": 1, "title": "Film " + path[6:], "release_date": today, "poster_path": "/p.jpg", "backdrop_path": "/b.jpg"}
            if path.startswith("tv/"): return {"id": 1, "name": "Long Show", "first_air_date": today, "poster_path": "/p.jpg", "external_ids": {"tvdb_id": 88 if path == "tv/900" else None}}
            return {}
        return get
    monkeypatch.setattr(filmography, "client", client); discfill._said.clear(); discover._cache.update(at=None, data={"rows": [], "made": 0})
    monkeypatch.setattr(discfill, "fetch", lambda src, dest: open(dest, "wb").write(b"\xff\xd8\xff") > 0)
    json.dump({"key": KEY}, open(f"{db.DATA}/tmdb-key.json", "w")); return seen


def test_discover_fills_itself(web, tmdb, monkeypatch):
    discfill.make(); d = web.get("/api/discover").json(); assert d["search"] and d["own"] and len(d["rows"]) >= 5 and d["rows"][0]["name"] == "Trending this week" and web.get("/api/calendar").json()["items"]
    i = d["rows"][0]["items"][0]; assert i["key"] == "show:tmdb:300" and web.get(i["poster"]).status_code == 200
    was = open(f"{db.DATA}/discover.json").read(); monkeypatch.setattr(discfill, "lists", lambda g: [])
    with pytest.raises(filmography.Fail): discfill.make()
    assert open(f"{db.DATA}/discover.json").read() == was                                                       # a poor answer keeps the old lists


def test_search_open_and_keep(web, tmdb):
    d = web.get("/api/discover/search", params={"q": "new"}).json()["items"]; assert [(x["ref"], bool(x["id"])) for x in d] == [("m77", False), ("m1", True), ("t900", False)]
    n = len(tmdb); web.get("/api/discover/search", params={"q": " NEW "}); assert len(tmdb) == n and web.get("/api/discover/search", params={"q": "n"}).json()["items"] == []
    t = web.get("/api/discover/title/t900").json(); assert t["key"] == "show:tvdb:88" and t["id"] is None and t["ask"] == "" and not t["may_request"]
    assert web.post("/api/discover/watchlist", json={"key": t["key"], "on": True}).status_code == 200 and web.get("/api/library").json()["watchlist_more"][0]["title"] == "Long Show"
    for bad in ("m404", "x1", "m1x"): assert web.get("/api/discover/title/" + bad).status_code == 404
    web.get("/api/discover/title/m55")
    with db.conn() as c: c.execute("UPDATE opened SET at=1")
    os.utime(f"{db.DATA}/art/discover/m55-p.jpg", (1, 1)); os.utime(f"{db.DATA}/art/discover/t900-p.jpg", (1, 1)); discfill._tidy(set())
    assert "film:tmdb:55" not in discover.items() and "show:tvdb:88" in discover.items() and not os.path.exists(f"{db.DATA}/art/discover/m55-p.jpg") and os.path.exists(f"{db.DATA}/art/discover/t900-p.jpg")


def test_no_key_no_search_and_no_children(web, tmdb):
    os.unlink(f"{db.DATA}/tmdb-key.json"); assert web.get("/api/discover/search", params={"q": "new"}).status_code == 409 and not web.get("/api/discover").json()["search"]


def test_continue_watching_has_a_picture_without_the_server_job(web):
    t = next(t for t in web.get("/api/library").json()["titles"] if t["kind"] == "film"); u = f"/api/art/{t['id']}/wide"; assert web.get(u).status_code == 404
    with db.conn() as c: k = c.execute("SELECT key FROM titles WHERE id=?", (t["id"],)).fetchone()["key"]
    p = lambda what: os.path.join(db.DATA, "art", library.art_name(k, what)); os.makedirs(f"{db.DATA}/art", exist_ok=True)
    open(p("fanart"), "wb").write(b"\xff\xd8\xff back"); assert web.get(u).content == b"\xff\xd8\xff back"
    open(p("wide"), "wb").write(b"\xff\xd8\xff wide"); assert web.get(u).content == b"\xff\xd8\xff wide"               # the job's own picture still wins
