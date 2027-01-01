"""0.76: other people ask, an admin says yes or no"""
import json, re, time
from tellynest import alerts, asks, auth, backup, db, downloads, main, petitions
from test_player import env, no_codes, pair, person, web          # noqa: F401
from test_asks import FILM, KEY, SHOW, arr, ask, card, db_row      # noqa: F401
OUT = {"x-tellynest-outside": "1"}


def mum(web, how="ask", most=5, name="mum", libs=("movies", "tv")):
    auth.set_user(name, "correct-horse", "viewer")
    assert web.post(f"/api/people/{name}", json={"role": "viewer", "libs": list(libs), "live": False, "streams": 2}).status_code == 200
    assert web.post(f"/api/people/{name}/requests", json={"how": how, "most": most}).status_code == 200
    return person(name, "correct-horse")


def bell(c): return [(n["text"], n["link"]) for n in c.get("/api/notices").json()["items"]]
def rows(): 
    with db.conn() as c: return [(r["username"], r["key"], r["state"]) for r in c.execute("SELECT * FROM petitions ORDER BY id")]


def test_nothing_is_sent_without_a_yes(web, arr, monkeypatch):
    sent = []; monkeypatch.setattr(alerts, "_start", lambda fn: fn()); monkeypatch.setattr(alerts, "saved", lambda: {"token": "x"}); monkeypatch.setattr(alerts, "send", lambda *a: sent.append(a))
    m = mum(web); d = m.get("/api/discover").json(); assert d["may_request"] and d["wait"] and card(m, FILM["key"])["ask"] == "new"
    ch = m.get("/api/discover/choices", params={"key": FILM["key"]}).json(); assert ch["options"] == [] and ch["wait"] and ch["left"] == 5
    r = ask(m, FILM, pick="movies:5").json(); assert r["state"] == "waiting"; ask(m, FILM); assert len(rows()) == 1                        # twice is once
    asks.process(); assert not arr.said("movie") and db_row(FILM["key"]) is None and card(m, FILM["key"])["request"]["state"] == "waiting" and card(m, FILM["key"])["ask"] == ""
    assert bell(web) == [("mum asked for New Film", "#/settings/requests")] and len(sent) == 1 and web.get("/api/dashboard").json()["requests"] == 1
    k = mum(web, name="dad"); ask(k, FILM); w, = web.get("/api/requests").json()["waiting"]; assert w["who"] == ["mum", "dad"] and w["ref"] == "m77"
    assert [o["name"] for o in web.get("/api/requests/choices", params={"key": FILM["key"]}).json()["options"]] == ["720p", "1080p", "4K"]
    yes = lambda: web.post("/api/requests/approve", json={"key": FILM["key"], "pick": "movies:3"}); assert yes().json()["state"] == "requested" and yes().status_code == 409
    x, = arr.said("movie"); assert x["qualityProfileId"] == 3 and {s for _, _, s in rows()} == {"approved"}
    for c in (m, k): assert bell(c)[0] == ("New Film: your request was approved", "#/discover/m77")
    with db.conn() as c: assert {r["username"] for r in c.execute("SELECT username FROM wants WHERE key=? AND done=0", (FILM["key"],))} == {"mum", "dad"}          # both hear when it's here


def test_no_with_a_reason(web, arr):
    m = mum(web); ask(m, FILM); assert web.post("/api/requests/decline", json={"key": FILM["key"], "note": " too  long "}).status_code == 200
    assert bell(m)[0][0] == "New Film: not this time. too long" and card(m, FILM["key"])["request"] == {"state": "declined", "said": "Not this time", "note": "too long"} and card(m, FILM["key"])["ask"] == ""
    assert web.post("/api/requests/decline", json={"key": FILM["key"]}).status_code == 409 and not arr.said("movie") and web.get("/api/requests").json()["declined"][0]["who"] == "mum" and m.get("/api/requests/mine").json()["left"] == 5
    with db.conn() as c: c.execute("UPDATE petitions SET decided=decided-40*86400")
    assert card(m, FILM["key"])["ask"] == "new"                                                                     # after a month they may try again


def test_who_may_not(web, arr):
    m = mum(web, "no"); assert not m.get("/api/discover").json()["may_request"] and ask(m, FILM).status_code == 403 and m.get("/api/discover/choices", params={"key": FILM["key"]}).status_code == 403
    m = mum(web, "yes"); tv, _, _ = pair(m); assert ask(tv, FILM).status_code == 403
    boss, _, _ = pair(web); assert ask(boss, FILM).status_code == 403
    kid = m.post("/api/profiles", json={"display": "Kid", "maxage": 12}).json()["name"]; teen = m.post("/api/profiles", json={"display": "Teen", "maxage": None}).json()["name"]
    k, t = person("mum", "correct-horse"), person("mum", "correct-horse"); assert k.post("/api/profiles/switch", json={"name": kid}).status_code == 200 and t.post("/api/profiles/switch", json={"name": teen}).status_code == 200
    assert ask(k, FILM).status_code == 403 and k.get("/api/requests/mine").status_code == 403 and ask(t, FILM).json()["state"] == "waiting"          # a profile asks first, whatever its account may do
    assert web.get("/api/requests").json()["waiting"][0]["who"] == ["Teen (mum)"] and not arr.said("movie")
    for c in (m, t, tv):
        for how, p, j in (("get", "/api/requests", None), ("get", "/api/requests/choices?key=" + FILM["key"], None), ("post", "/api/requests/approve", {"key": FILM["key"], "pick": "movies:4"}), ("post", "/api/requests/decline", {"key": FILM["key"]}), ("post", "/api/people/mum/requests", {"how": "yes", "most": 0})):
            assert (c.get(p) if how == "get" else c.post(p, json=j)).status_code == 403, p
    assert web.post("/api/people/mum/requests", json={"how": "all", "most": 5}).status_code == 400 and web.post("/api/people/nobody/requests", json={"how": "no", "most": 5}).status_code == 400


def test_away_from_home_everything_waits(web, arr):
    m = mum(web, "yes"); assert m.post("/api/discover/request", json={"key": FILM["key"]}, headers=OUT).json()["state"] == "waiting"
    assert web.post("/api/discover/request", json={"key": SHOW["key"], "seasons": [1]}, headers=OUT).json()["state"] == "waiting"                    # an admin too
    assert web.post("/api/requests/approve", json={"key": FILM["key"], "pick": "movies:4"}, headers=OUT).status_code == 403 and not arr.said("movie") and not arr.said("series")


def test_straight_away_with_the_usual_quality(web, arr):
    m = mum(web, "yes"); assert ask(m, FILM, pick="movies:5").json()["state"] == "requested"; x, = arr.said("movie"); assert x["qualityProfileId"] == 4          # what they send doesn't count
    assert rows() == [("mum", FILM["key"], "approved")] and not bell(web) and m.get("/api/requests/mine").json()["left"] == 4


def test_only_for_a_library_they_can_open(web, arr):
    web.post("/api/settings/arrs", json={"change": {"movie4k": {"url": arr.url + "/radarr4k", "key": "k" * 32}}})
    m = mum(web, "yes", libs=("tv",)); assert card(m, FILM["key"])["ask"] == "" and card(m, SHOW["key"])["ask"] == "new" and ask(m, FILM).status_code == 409 and not arr.said("movie")
    m = mum(web, "yes"); ask(m, FILM); assert [(a, p) for h, a, p, _ in arr.log if p == "movie"] == [("radarr", "movie")]


def test_the_weekly_limit_is_shared_with_profiles(web, arr):
    m = mum(web, most=1); assert ask(m, FILM).json()["state"] == "waiting"; r = ask(m, SHOW, seasons=[1]); assert r.status_code == 400 and "1 for this week" in r.json()["detail"]
    teen = m.post("/api/profiles", json={"display": "Teen", "maxage": None}).json()["name"]; t = person("mum", "correct-horse"); t.post("/api/profiles/switch", json={"name": teen}); assert ask(t, SHOW, seasons=[1]).status_code == 400
    assert m.post("/api/requests/cancel", json={"key": FILM["key"]}).status_code == 200 and m.post("/api/requests/cancel", json={"key": FILM["key"]}).status_code == 409 and ask(t, SHOW, seasons=[1]).status_code == 200


def test_more_seasons_dont_disturb_what_is_on_its_way(web, arr):
    ask(web, SHOW, seasons=[1]); asks.process(); was = db_row(SHOW["key"])["state"]; m = mum(web); assert card(m, SHOW["key"])["ask"] == "more"
    assert ask(m, SHOW).status_code == 400 and ask(m, SHOW, seasons=[2, True, -1]).status_code in (200, 422); ask(m, SHOW, seasons=[2]); asks.process()
    on = lambda: [x["seasonNumber"] for x in arr.series[0]["seasons"] if x["monitored"]]; assert on() == [1] and db_row(SHOW["key"])["state"] == was
    with db.conn() as c: c.execute("UPDATE petitions SET here=1")                                                   # it was in their library
    web.post("/api/requests/approve", json={"key": SHOW["key"], "pick": "tv:0", "seasons": [2]}); assert on() == [1, 2]
    for s in arr.series[0]["seasons"]: s["statistics"] = {"episodeFileCount": 2, "episodeCount": 2, "totalEpisodeCount": 2}
    asks.process(); asks.process(); assert [t for t, _ in bell(m) if t.startswith("Ready")] == ["Ready to watch: Long Show, season 2"]


def test_a_yes_that_fails_tells_the_admin_and_a_wrong_pick_changes_nothing(web, arr):
    m = mum(web); ask(m, FILM); assert web.post("/api/requests/approve", json={"key": FILM["key"], "pick": "nope:1"}).status_code == 400 and rows()[0][2] == "waiting"
    assert web.post("/api/requests/approve", json={"key": FILM["key"], "pick": "movies:9"}).json()["state"] == "failed" and "didn't go through" in bell(web)[0][0]


def test_it_goes_in_the_backup_and_with_the_account(web, arr):
    m = mum(web, most=3); ask(m, FILM); b = backup.make("manual"); web.post("/api/requests/decline", json={"key": FILM["key"]})
    d = web.get("/api/people").json()["people"]; assert next((p["ask"], p["ask_most"]) for p in d if p["username"] == "mum") == ("ask", 3)
    assert "petitions" in backup.TABLES and web.post("/api/people/mum/delete", json={}).status_code == 200 and rows() == []


def test_a_server_with_its_own_jobs_stays_as_it_was(web, arr, monkeypatch):
    m = mum(web, "yes"); open(f"{db.DATA}/host-jobs", "w").close()
    assert not m.get("/api/discover").json()["may_request"] and ask(m, FILM).status_code == 403 and web.get("/api/requests").status_code == 409 and not web.get("/api/library").json()["asks"] and rows() == []


def test_every_settings_page_can_be_found():
    js = open(main.__file__.replace("main.py", "static/app.js")).read()
    find = re.findall(r'\["((?:settings|account)/[a-z/]+)", "', js[js.index("const FIND = ["):js.index('let foundAt')])
    for kd in ("SETTINGS", "ACCOUNT"):
        part = js[js.index(f"const {kd} = {{"):]; part = part[:part.index("}};")]
        for k in re.findall(r'(?:[{,]\s*)(\w+): \{name:', part): assert any(f.split("/")[:2] == [kd.lower(), k] for f in find), k
    conn = js[js.index("const CONN = {"):js.index("let connOpen")]
    assert set(re.findall(r'^  (\w+): \{name:', conn, re.M)) == {f.split("/")[2] for f in find if f.startswith("settings/connections/")}


def test_the_dashboard_leaves_out_the_old_setup_code(web):
    """Whoever can open it has an account, so the line that gave the first-run code isn't a problem to look at"""
    main.problems.append({"at": 1, "what": "Tellynest has no accounts yet. Open it in a browser and use this setup code: AAAA-BBBB", "bad": False})
    main.problems.append({"at": 2, "what": "A real one", "bad": True})
    said = [p["what"] for p in web.get("/api/dashboard").json()["problems"]]
    assert "A real one" in said and not any("setup code" in x for x in said)
    main.problems.clear()


def test_library_doctors_score_is_one_number():
    from tellynest import ldoctor
    assert [ldoctor._score(x) for x in ({"overall": 99.6, "areas": []}, 87, None, {}, {"overall": None})] == [99.6, 87, None, None, None]


def test_the_first_refresh_waits_for_the_built_in_tuner(monkeypatch):
    """After a restart the channels were asked for just before the server listened, which showed "Connection refused" on the dashboard"""
    import socket, threading, time
    from tellynest import live
    s = socket.socket(); s.bind(("127.0.0.1", 0)); port, seen, stop = s.getsockname()[1], [], threading.Event()
    monkeypatch.setattr(live, "builtin", lambda: True); monkeypatch.setattr(live, "playlist_url", lambda: f"http://127.0.0.1:{port}/o/k/playlist.m3u")
    def refresh():
        socket.create_connection(("127.0.0.1", port), 1).close(); seen.append(1); stop.set()
    monkeypatch.setattr(live, "refresh", refresh)
    t = threading.Thread(target=live.refresh_forever, args=(stop,)); t.start(); time.sleep(.8); assert not seen          # bound, not listening yet: refused
    s.listen(); t.join(5); s.close(); assert seen == [1] and not t.is_alive()


def test_libraries_say_their_folder_and_newest(web):
    l = {x["id"]: x for x in web.get("/api/settings").json()["libs"]}
    assert set(l) == set(main.library.LIBS if hasattr(main.library, "LIBS") else dict(main.library.ROOTS)) and all(isinstance(x["there"], bool) and len(x["newest"]) <= 5 for x in l.values())
    assert all(bool(x["newest"]) == bool(x["titles"]) for x in l.values())


def test_changing_an_account_only_stops_them_when_something_is_taken_away(web, monkeypatch):
    stopped = []; monkeypatch.setattr(main.media, "stop_user", stopped.append); auth.set_user("mum", "correct-horse2")
    go = lambda **x: web.post("/api/people/mum", json={"role": "viewer", "libs": ["movies", "tv"], "live": True, "streams": 2, "record": True} | x).status_code
    assert go() == 200; stopped.clear()
    assert go(streams=3) == 200 and go(record=False) == 200 and go(libs=["movies", "tv", "tv4k"]) == 200 and stopped == []
    assert go() == 200 and stopped == ["mum"]; assert go(live=False) == 200 and len(stopped) == 2
    assert go(role="admin") == 200 and len(stopped) == 2 and go(libs=["movies"]) == 200 and len(stopped) == 3
