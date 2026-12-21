import json, os, subprocess, time
import pytest
from fastapi.testclient import TestClient
from tellynest import settings, auth, backup, db, library, live, main, media, plex, previews, recorder


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DATA", str(tmp_path / "config")); monkeypatch.setattr(library, "MEDIA", str(tmp_path / "media"))
    monkeypatch.setattr(media, "WORK", str(tmp_path / "work"))
    os.makedirs(db.DATA)
    for r, _ in library.ROOTS: os.makedirs(f"{library.MEDIA}/{r}")
    film = f"{library.MEDIA}/movies/Test Film (2020) {{tmdb-1}}"; os.makedirs(film)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=60", "-f", "lavfi", "-i", "sine=d=60",
                    "-c:v", "libx264", "-g", "75", "-pix_fmt", "yuv420p", "-c:a", "ac3", f"{film}/Test Film (2020) [WEBDL-1080p][h264].mkv"], check=True)
    open(f"{film}/Test Film (2020)-trailer.mkv", "w").write("x")
    open(f"{film}/Test Film (2020) [WEBDL-1080p][h264].en.srt", "w").write("1\n00:00:20,000 --> 00:00:22,000\n<i>Hello</i><b onclick=x>\n")
    show = f"{library.MEDIA}/tv/Show (2021) {{tvdb-2}}/Season 01"; os.makedirs(show)
    for n in ("S01E01-E02 - Two", "S01E03 - Three"): open(f"{show}/Show (2021) - {n} [HDTV-720p].mkv", "w").write("x")
    db.init(); auth.set_user("boss", "correct-horse", "admin"); auth.set_user("kid", "correct-horse2"); library.scan()
    return tmp_path


@pytest.fixture
def web(env):
    c = TestClient(main.app); assert c.post("/api/login", json={"username": "boss", "password": "correct-horse"}).status_code == 200
    yield c
    media.stop_all()


def test_names():
    assert library.parse_folder("Anaconda (1997) {tmdb-9360}", "film") == ("film:tmdb:9360", "Anaconda", 1997)
    assert library.parse_episode("X - S20E01-E02 - A [HDTV-1080p].mkv") == (20, 1, 2, "A")
    assert library.parse_episode("X - S01E05-1080p.mkv")[:3] == (1, 5, 5)
    assert library.parse_episode("X - S2026E101 - A.mkv")[:3] == (2026, 101, 101)
    assert library.parse_episode("trailer.mkv") is None
    assert library.is_extra("Trailers/a.mkv") and library.is_extra("a-trailer.mkv") and not library.is_extra("Trailer Park.mkv")


def test_scan_skips_trailers_and_keeps_list_if_folder_empties(env):
    assert library.state["files"] == 3 and library.state["titles"] == 2
    import shutil
    shutil.rmtree(f"{library.MEDIA}/movies"); os.makedirs(f"{library.MEDIA}/movies"); library.scan()
    assert library.state["files"] == 3 and "kept" in library.state["error"]


def test_decide():
    p = lambda **k: {"video": dict(codec="hevc", pix="yuv420p", h=1080, w=1920, dv=None, interlaced=False, hdr=False) | k}
    assert media.decide(p(codec="h264"), "auto", {})[0] == "copy"
    assert media.decide(p(), "auto", {})[0] == "convert"
    assert media.decide(p(), "auto", {"hevc": True})[0] == "copy"
    assert media.decide(p(pix="yuv420p10le"), "auto", {"hevc": True})[0] == "convert"
    assert media.decide(p(codec="h264"), "720", {}) == ("convert", 720, 4000)
    with pytest.raises(media.CantPlay): media.decide(p(dv=5), "auto", {"hevc10": True})


def test_needs_login(env):
    c = TestClient(main.app)
    for u in ("/api/library", "/api/title/1", "/api/art/1/poster", "/hls/x/index.m3u8", "/api/subs/1/f0", "/nothing"): assert c.get(u).status_code == 401, u
    for u in ("/api/scan", "/api/play/1", "/api/progress/1"): assert c.post(u, json={}).status_code == 401, u
    for _ in range(5): assert c.post("/api/login", json={"username": "boss", "password": "wrong"}).status_code == 401
    assert "Too many" in c.post("/api/login", json={"username": "boss", "password": "correct-horse"}).json()["detail"]


def test_cross_site_and_roles(web):
    assert web.post("/api/scan", json={}, headers={"Origin": "http://evil.example"}).status_code == 403
    k = TestClient(main.app); k.post("/api/login", json={"username": "kid", "password": "correct-horse2"})
    assert k.post("/api/scan", json={}).status_code == 403


def test_play_copy_seek_subs_and_ownership(web):
    tid = next(t["id"] for t in web.get("/api/library").json()["titles"] if t["kind"] == "film")
    fid = web.get(f"/api/title/{tid}").json()["items"][0]["files"][0]["id"]
    d = web.post(f"/api/play/{fid}", json={"start": 20}).json()
    assert d["mode"] == "copy" and 17 < d["offset"] <= 20, d
    pl = web.get(d["url"]).text
    assert "TIME-OFFSET=0" in pl and web.get(f"/hls/{d['sid']}/init.mp4").content[4:8] == b"ftyp"
    assert web.get(f"/hls/{d['sid']}/log").status_code == 404
    k = TestClient(main.app); k.post("/api/login", json={"username": "kid", "password": "correct-horse2"})
    assert k.get(d["url"]).status_code == 404
    vtt = web.get(f"/api/subs/{fid}/f0?offset={d['offset']}").text
    assert f"00:00:{20 - d['offset']:06.3f} -->" in vtt and "onclick" not in vtt and "<i>Hello</i>" in vtt
    proc, folder = media.sessions[d["sid"]].proc, media.sessions[d["sid"]].dir
    web.post(f"/api/stop/{d['sid']}"); assert proc.poll() is not None and not os.path.exists(folder)


def test_convert_falls_back_to_cpu_and_limit(web, monkeypatch):
    f = web.get("/api/title/1").json()["items"][0]["files"][0]["id"]
    settings.save({"convert": {"most": 1}})
    a = web.post(f"/api/play/{f}", json={"quality": "480"}).json(); assert a["mode"] == "convert"
    assert person("boss", "correct-horse").post(f"/api/play/{f}", json={"quality": "480"}).status_code == 503
    assert web.post(f"/api/play/{f}", json={"quality": "480", "replaces": a["sid"]}).status_code == 200
    assert web.post(f"/api/play/{f}", json={"quality": "480"}).status_code == 200 and len(media.sessions) == 1        # the same device just moves on


def test_idle_session_is_stopped(web, monkeypatch):
    import threading
    f = web.get("/api/title/1").json()["items"][0]["files"][0]["id"]
    d = web.post(f"/api/play/{f}", json={}).json(); media.sessions[d["sid"]].touched -= 61
    ev = threading.Event(); t = threading.Thread(target=media.tend_forever, args=(ev,)); t.start(); time.sleep(1.6); ev.set(); t.join()
    assert not media.sessions


def test_progress_resume_and_next_episode(web):
    ts = {t["kind"]: t for t in web.get("/api/library").json()["titles"]}
    items = web.get(f"/api/title/{ts['show']['id']}").json()["items"]
    f = items[0]["files"][0]["id"]
    web.post(f"/api/progress/{f}", json={"pos": 100, "dur": 1000})
    assert web.get("/api/library").json()["continue"][0] == {"id": ts["show"]["id"], "season": 1, "ep": 1, "pos": 100, "dur": 1000} or \
        web.get("/api/library").json()["continue"][0]["pos"] == 100
    web.post(f"/api/progress/{f}", json={"pos": 990, "dur": 1000})
    n = web.get("/api/library").json()["continue"][0]; assert (n["ep"], n["pos"]) == (3, 0)


def test_audio_prefers_main_english():
    t = lambda i, lang, default=False, title="": {"index": i, "lang": lang, "default": default, "title": title}
    l = [t(1, "fre", True), t(2, "eng", title="Commentary"), t(3, "eng")]
    assert media.pick_audio(l)["index"] == 3 and media.pick_audio(l, 1)["index"] == 1 and media.pick_audio([]) is None
    assert media.pick_audio([t(1, "jpn"), t(2, "kor", True)])["index"] == 2


# ---- live TV, against a pretend Tunerkit ----
@pytest.fixture
def tuner(web, monkeypatch):
    import gzip, http.server, threading
    from datetime import datetime, timezone
    st = {"refuse": None, "refusals": 0, "open": 0, "down": False}
    stamp = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y%m%d%H%M%S +0000")
    n = time.time()
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            send = lambda code, b: (self.send_response(code), self.end_headers(), self.wfile.write(b))
            if st["down"]: return send(500, b"")
            if self.path == "/o/SECRET/playlist.m3u":
                return send(200, b'#EXTM3U\n#EXTINF:-1 tvg-id="tk7" tvg-logo="javascript:x" tvg-chno="101" group-title="News, Local",One, Two\nhttp://x/s/SECRET/7.ts\n'
                                 b'#EXTINF:-1 tvg-id="tk8" tvg-logo="https://l/x.png" tvg-chno="102" group-title="Kids",Eight\nhttp://x/s/SECRET/8.ts\n')
            if self.path == "/o/SECRET/epg.xml.gz":
                p = lambda c, a, b, t: f'<programme start="{stamp(n + a)}" stop="{stamp(n + b)}" channel="tk{c}"><title>{t}</title><desc>d</desc></programme>'
                return send(200, gzip.compress(("<tv>" + p(7, -600, 600, "News &amp; Weather") + p(7, 600, 1200, "Later") + p(8, -600, 600, "Eight") + p(99, -1, 9, "Gone") + "</tv>").encode()))
            if self.path.startswith("/s/SECRET/"):
                if st["refuse"] and st["refusals"] > 0:
                    st["refusals"] -= 1; return send(503, st["refuse"].encode())
                self.send_response(200); self.end_headers(); st["open"] += 1
                f = subprocess.Popen(["ffmpeg", "-v", "error", "-re", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25", "-f", "lavfi", "-i", "sine", *st.get("sound", ["-c:a", "mp2"]), "-c:v", "mpeg2video", "-flags", "+ildct+ilme", "-field_order", "tt", "-f", "mpegts", "-"], stdout=subprocess.PIPE)
                try:
                    while (b := f.stdout.read(8192)): self.wfile.write(b)
                except OSError: pass
                finally: st["open"] -= 1; f.kill(); f.wait()
                return
            send(404, b"")
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    json.dump({"playlist": f"http://127.0.0.1:{srv.server_port}/o/SECRET/playlist.m3u"}, open(f"{db.DATA}/livetv.json", "w"))
    live.refresh(); yield st
    media.stop_all(); srv.shutdown()


def test_live_list_and_favourites(web, tuner):
    d = web.get("/api/live"); a, b = d.json()["channels"]
    assert (a["name"], a["num"], a["group"], a["logo"]) == ("One, Two", "101", "News, Local", "") and b["logo"] == "https://l/x.png"
    assert a["now"]["title"] == "News & Weather" and a["next"]["title"] == "Later" and b["now"] is None      # filler left out
    assert "SECRET" not in d.text and web.get("/api/library").json()["live"] is True
    web.post("/api/live/8/fav", json={"on": True}); assert web.get("/api/live").json()["channels"][1]["fav"]
    tuner["down"] = True; live.refresh(); d = web.get("/api/live").json()
    assert len(d["channels"]) == 2 and d["error"]      # the old list stays


def test_updates_reach_browsers(web):
    p = web.get("/"); v = "?v=" + main.VERSION
    assert p.headers["cache-control"] == "no-cache" and all(f"/static/{f}{v}\"" in p.text for f in ("app.js", "hls.min.js", "style.css", "icon.svg", "icon-180.png", "manifest.webmanifest"))
    r = web.get("/static/app.js" + v); assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
    again = web.get("/static/app.js" + v, headers={"If-None-Match": r.headers["etag"]}); assert again.status_code == 304 and again.headers["cache-control"] == "no-cache"


def test_tv_guide_grid(web, tuner):
    d = web.get("/api/live/guide").json(); n = d["time"]
    assert d["start"] % 1800 == 0 and d["start"] <= n < d["start"] + 1800 and d["stop"] - d["start"] == 10800
    mine = d["rows"]["7"]; assert [p["start"] for p in mine] == sorted(p["start"] for p in mine) and all(p["stop"] > d["start"] and p["start"] < d["stop"] for p in mine)
    assert web.get("/api/live/guide", params={"start": 1}).json()["start"] >= n - 4 * 3600 and web.get("/api/live/guide", params={"start": 9 ** 12}).json()["start"] <= n + 8 * 86400
    web.post("/api/logout", json={}); assert web.get("/api/live/guide").status_code == 401


def test_live_needs_login(tuner):
    c = TestClient(main.app)
    assert c.get("/api/live").status_code == 401 and c.post("/api/live/7/play", json={}).status_code == 401


def test_live_play_change_channel_and_release(web, tuner):
    a = web.post("/api/live/7/play", json={"quality": "480"}); assert a.status_code == 200, a.text
    pl = web.get(a.json()["url"]).text; assert "s00000.m4s" in pl and "ENDLIST" not in pl and "EXT-X-START" not in pl
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,avg_frame_rate", "-of", "csv=p=0", media.sessions[a.json()["sid"]].dir + "/index.m3u8"], capture_output=True, text=True).stdout
    assert "h264,50/1" in r and "aac" in r, r
    b = web.post("/api/live/8/play", json={"replaces": a.json()["sid"]}).json(); assert list(media.sessions) == [b["sid"]]
    web.post(f"/api/stop/{b['sid']}")
    end = time.time() + 10
    while tuner["open"] and time.time() < end: time.sleep(.05)
    assert tuner["open"] == 0 and not media.sessions


def test_live_sound(web, tuner):
    tuner["sound"] = ["-map", "0:v", "-map", "1:a", "-map", "1:a", "-c:a", "ac3", "-ac:a:0", "6", "-ac:a:1", "2", "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=wel"]
    def heard(d): return [x.split(",")[:2] for x in subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,channels", "-select_streams", "a", "-of", "csv=p=0",
                                                                     media.sessions[d["sid"]].dir + "/index.m3u8"], capture_output=True, text=True).stdout.split()][-1:]
    a = web.post("/api/live/7/play", json={"surround": True, "quality": "480"}).json(); assert a["audios"] == [] and a["sound"] == "Stereo" and heard(a) == [["aac", "2"]]       # not known yet
    s = web.get(f"/api/live/{a['sid']}/sound").json(); assert [x["name"] for x in s["audios"]] == ["English, Surround 5.1", "Welsh, Stereo"] and s["audio"] == 0
    b = web.post("/api/live/7/play", json={"surround": True, "quality": "480", "replaces": a["sid"]}).json(); assert b["sound"] == "Surround 5.1" and heard(b) == [["aac", "6"]]
    c = web.post("/api/live/7/play", json={"audio": 1, "quality": "480", "replaces": b["sid"]}).json(); assert (c["audio"], c["sound"]) == (1, "Stereo") and heard(c) == [["aac", "2"]]
    kid = person("kid", "correct-horse2"); assert kid.get(f"/api/live/{c['sid']}/sound").status_code == 404
    web.post(f"/api/stop/{c['sid']}"); end = time.time() + 10
    while tuner["open"] and time.time() < end: time.sleep(.05)
    assert tuner["open"] == 0 and web.get(f"/api/live/{c['sid']}/sound").status_code == 404


def test_dolby_that_comes_too_late(web, monkeypatch):
    fid = ids(web)[1]; real, n = media.Session.silent_start, []
    monkeypatch.setattr(media.Session, "silent_start", lambda s: n.append(1) or len(n) == 1)
    d = web.post(f"/api/play/{fid}", json={"surround": True, "hevc": True}).json(); s = media.sessions[d["sid"]]
    assert n == [1] and s.surround == "aac" and d["sound"] == "Stereo" and "s00000.m4s" in web.get(d["url"]).text
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0", s.dir + "/index.m3u8"], capture_output=True, text=True).stdout; assert "aac" in r and "ac3" not in r
    open(s.dir + "/log", "w").write("[mp4 @ 0x1] Cannot write moov atom before EAC3 packets parsed."); assert real(s)


def test_live_waits_for_a_stream_then_says_why(web, tuner, monkeypatch):
    tuner.update(refuse="Channel unavailable: X: all 2 connections in use", refusals=2)
    r = web.post("/api/live/7/play", json={}); assert r.status_code == 200; web.post(f"/api/stop/{r.json()['sid']}")
    monkeypatch.setattr(live, "WAIT_FOR_SLOT", 0.1); tuner["refusals"] = 99
    r = web.post("/api/live/7/play", json={}); assert r.status_code == 503 and "in use" in r.json()["detail"]
    tuner["refuse"] = "Channel unavailable: no data"
    r = web.post("/api/live/7/play", json={}); assert r.status_code == 415 and "broadcasting" in r.json()["detail"] and not media.sessions


def test_live_limit(web, tuner, monkeypatch):
    settings.save({"streams": 1}); web.post("/api/live/7/play", json={})
    assert person("boss", "correct-horse").post("/api/live/8/play", json={}).status_code == 503
    assert web.post("/api/live/8/play", json={}).status_code == 200 and len(media.sessions) == 1


# ---- accounts and sharing ----
def person(name, pw):
    c = TestClient(main.app); assert c.post("/api/login", json={"username": name, "password": pw}).status_code == 200
    return c


def ids(web):
    ts = {t["kind"]: t["id"] for t in web.get("/api/library").json()["titles"]}
    return ts, web.get(f"/api/title/{ts['film']}").json()["items"][0]["files"][0]["id"]


def test_old_database_gets_the_new_columns(tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setattr(db, "DATA", str(tmp_path))
    c = sqlite3.connect(tmp_path / "player.db")
    c.execute("CREATE TABLE users(username TEXT PRIMARY KEY COLLATE NOCASE, salt TEXT NOT NULL, hash TEXT NOT NULL, iterations INTEGER NOT NULL, role TEXT NOT NULL DEFAULT 'viewer', created INTEGER NOT NULL)")
    c.execute("INSERT INTO users VALUES('old','00','x',1,'admin',1)"); c.execute("CREATE TABLE sessions(token TEXT PRIMARY KEY, username TEXT NOT NULL, expires INTEGER NOT NULL)")
    c.execute("INSERT INTO sessions VALUES('phone','old',9999999999)"); c.commit(); c.close()
    db.init(); db.init()
    assert auth.people()[0]["libs"] == list(auth.LIBS) and auth.people()[0]["live"]
    assert auth.session_user("phone")["tv"] == ""            # phones stay signed in after the update


def test_invite_works_once_and_gives_only_what_was_chosen(web):
    ts, film = ids(web)
    tok = web.post("/api/invites", json={"note": "Mum", "libs": ["tv"], "live": False, "streams": 1}).json()["token"]
    assert tok not in web.get("/api/people").text
    g = TestClient(main.app)
    assert g.post("/api/invite/check", json={"token": tok}).json()["note"] == "Mum"
    assert g.post("/api/invite/accept", json={"token": tok, "username": "BOSS", "password": "long-enough-1"}).status_code == 400   # name taken
    assert g.post("/api/invite/accept", json={"token": tok, "username": "mum", "password": "short"}).status_code == 400
    assert g.post("/api/invite/accept", json={"token": tok, "username": "mum", "password": "long-enough-1"}).status_code == 200      # still good after the mistakes
    assert g.post("/api/invite/accept", json={"token": tok, "username": "mum2", "password": "long-enough-1"}).status_code == 400
    assert g.post("/api/invite/check", json={"token": tok}).status_code == 410
    d = g.get("/api/library").json()
    assert d["role"] == "viewer" and [t["kind"] for t in d["titles"]] == ["show"] and d["live"] is False and "files" not in d["scan"]
    # none of the other ways in work either
    assert g.get(f"/api/title/{ts['film']}").status_code == 404 and g.get(f"/api/art/{ts['film']}/poster").status_code == 404
    assert g.post(f"/api/play/{film}", json={}).status_code == 404 and g.get(f"/api/subs/{film}/f0").status_code == 404
    assert g.post(f"/api/progress/{film}", json={"pos": 50, "dur": 60}).status_code == 404
    assert g.post(f"/api/watched/{ts['film']}", json={"done": True}).status_code == 404
    for m, u in (("get", "/api/live"), ("post", "/api/live/7/play"), ("post", "/api/live/7/fav")):
        assert getattr(g, m)(u, **({"json": {"on": True}} if m == "post" else {})).status_code == 403, u


def test_invite_expires_or_is_cancelled(web):
    make = lambda: web.post("/api/invites", json={"libs": ["tv"], "live": True, "streams": 2}).json()["token"]
    a = make()
    with db.conn() as c: c.execute("UPDATE invites SET expires=1")
    assert web.post("/api/invite/check", json={"token": a}).status_code == 410
    b = make(); web.post(f"/api/invites/{web.get('/api/people').json()['invites'][0]['id']}/delete")
    assert web.post("/api/invite/check", json={"token": b}).status_code == 410
    assert web.post("/api/invites", json={"libs": ["../etc"], "live": True, "streams": 2}).status_code == 400


def test_viewers_cannot_manage(web):
    k = person("kid", "correct-horse2"); body = {"role": "admin", "libs": [], "live": True, "streams": 1, "password": "long-enough-1"}
    assert k.get("/api/people").status_code == 403
    for u in ("/api/people/kid", "/api/people/boss/password", "/api/people/boss/delete", "/api/invites", "/api/invites/1/delete", "/api/watching/x/stop"):
        assert k.post(u, json={"password": "long-enough-1"} if u.endswith("password") else body).status_code == 403, u


def test_screen_limit_and_changes_take_effect_now(web):
    ts, film = ids(web); k = person("kid", "correct-horse2"); access = {"role": "viewer", "libs": ["movies"], "live": False, "streams": 1}
    assert web.post("/api/people/kid", json=access).status_code == 200
    a = k.post(f"/api/play/{film}", json={}).json()
    assert web.get("/api/people").json()["watching"][0]["what"] == "Test Film"
    r = person("kid", "correct-horse2").post(f"/api/play/{film}", json={}); assert r.status_code == 503 and "your limit" in r.json()["detail"]
    b = k.post(f"/api/play/{film}", json={"replaces": a["sid"]}); assert b.status_code == 200
    assert web.post(f"/api/play/{film}", json={}).status_code == 200        # someone else isn't affected
    web.post("/api/people/kid", json=access | {"libs": []})
    assert k.get(b.json()["url"]).status_code == 404 and k.get("/api/library").json()["titles"] == []
    assert [s.user for s in media.sessions.values()] == ["boss"]


def test_passwords_and_deleting(web):
    k, k2 = person("kid", "correct-horse2"), person("kid", "correct-horse2")
    assert k.post("/api/account/password", json={"current": "nope", "new": "brand-new-pass"}).status_code == 400
    assert k.post("/api/account/password", json={"current": "correct-horse2", "new": "brand-new-pass"}).status_code == 200
    assert k.get("/api/library").status_code == 200 and k2.get("/api/library").status_code == 401       # this device stays, others go
    web.post("/api/people/kid/password", json={"password": "set-by-admin-1"}); assert k.get("/api/library").status_code == 401
    k = person("kid", "set-by-admin-1")
    assert web.post("/api/people/boss", json={"role": "viewer", "libs": [], "live": True, "streams": 1}).status_code == 400
    assert web.post("/api/people/boss/delete").status_code == 400
    assert web.post("/api/people/kid/delete").status_code == 200 and k.get("/api/library").status_code == 401
    assert [p["username"] for p in web.get("/api/people").json()["people"]] == ["boss"]


# ---- TVs ----
def pair(phone, name="Front room"):
    tv = TestClient(main.app); d = tv.post("/api/tv/start", json={"name": name}).json()
    assert tv.post("/api/tv/collect", json={"secret": d["secret"]}).json() == {"ready": False}
    assert phone.post("/api/tv/find", json={"code": d["code"].lower().replace("-", " ")}).json()["name"] == name
    assert phone.post("/api/tv/approve", json={"code": d["code"]}).status_code == 200
    got = tv.post("/api/tv/collect", json={"secret": d["secret"]}).json(); tv.headers["Authorization"] = "Bearer " + got["key"]
    return tv, d, got["key"]


@pytest.fixture(autouse=True)
def no_codes():
    auth._pairs.clear(); auth._guesses.clear()


def test_tv_signs_in_once_and_plays(web):
    _, film = ids(web); tv, d, key = pair(web)
    assert tv.post("/api/tv/collect", json={"secret": d["secret"]}).status_code == 410 and web.post("/api/tv/approve", json={"code": d["code"]}).status_code == 400
    assert tv.get("/api/library").json()["user"] == "boss"
    p = tv.post(f"/api/play/{film}", json={}).json(); assert tv.get(p["url"]).status_code == 200
    assert TestClient(main.app).get(p["url"]).status_code == 401                       # a video address is no use without the key
    cookie = TestClient(main.app, cookies={auth.COOKIE: key}); assert cookie.get(p["url"]).status_code == 200 and cookie.get("/api/people").status_code == 403
    with db.conn() as c: stored = [r["token"] for r in c.execute("SELECT token FROM sessions WHERE name<>''")]
    assert len(stored) == 1 and key not in stored[0]
    for bad in (stored[0], key + "x", "tv_", ""): assert TestClient(main.app, headers={"Authorization": "Bearer " + bad}).get("/api/library").status_code == 401, bad
    assert TestClient(main.app, cookies={auth.COOKIE: stored[0]}).get("/api/library").status_code == 401


def test_tv_gets_steady_piece_lengths(web):
    _, film = ids(web); tv, _, _ = pair(web)
    p = tv.post(f"/api/play/{film}", json={}).json(); t = tv.get(p["url"]).text
    assert "#EXT-X-TARGETDURATION:20\n" in t and (t.count("#EXTINF") >= 12 or "ENDLIST" in t)
    p = web.post(f"/api/play/{film}", json={}).json(); assert "TARGETDURATION:20" not in web.get(p["url"]).text          # browsers as before


def test_tv_cannot_manage_anything(web):
    tv, d, _ = pair(web)
    for u in ("/api/people", "/api/tvs", "/nothing"): assert tv.get(u).status_code == 403, u
    for u in ("/api/scan", "/api/people/kid", "/api/people/kid/password", "/api/people/kid/delete", "/api/invites", "/api/invites/1/delete", "/api/watching/x/stop",
              "/api/account/password", "/api/tv/find", "/api/tv/approve", "/api/tvs/1/remove"): assert tv.post(u, json={"code": d["code"]}).status_code == 403, u
    out = TestClient(main.app)
    for u in ("/api/tv/find", "/api/tv/approve", "/api/tvs/1/remove"): assert out.post(u, json={"code": d["code"]}).status_code == 401, u
    assert out.get("/api/tvs").status_code == 401
    assert tv.post("/api/logout").status_code == 200 and tv.get("/api/library").status_code == 401 and web.get("/api/library").status_code == 200


def test_tv_is_removed_by_its_owner_password_or_time(web):
    kid = person("kid", "correct-horse2"); tv, _, _ = pair(kid)
    rid = kid.get("/api/tvs").json()[0]["id"]
    assert web.get("/api/tvs").json() == [] and web.post(f"/api/tvs/{rid}/remove").status_code == 404 and tv.get("/api/library").status_code == 200
    assert kid.post(f"/api/tvs/{rid}/remove").status_code == 200 and tv.get("/api/library").status_code == 401
    tv, _, _ = pair(kid); kid.post("/api/account/password", json={"current": "correct-horse2", "new": "brand-new-pass"})
    assert tv.get("/api/library").status_code == 401 and kid.get("/api/library").status_code == 200
    tv, _, _ = pair(kid); now = int(time.time())
    with db.conn() as c: c.execute("UPDATE sessions SET expires=? WHERE name<>''", (now + 86400,))
    assert tv.get("/api/library").status_code == 200 and kid.get("/api/tvs").json()[0]["used"] >= now             # using it keeps it signed in
    with db.conn() as c: c.execute("UPDATE sessions SET expires=? WHERE name<>''", (now - 1,))
    assert tv.get("/api/library").status_code == 401 and kid.get("/api/tvs").json() == []


def test_tv_codes_run_out_and_cannot_be_guessed(web, monkeypatch):
    t = TestClient(main.app); go = lambda n="TV": t.post("/api/tv/start", json={"name": n}).json()
    d = go(); auth._pairs[d["code"].replace("-", "")]["until"] = 1
    assert web.post("/api/tv/find", json={"code": d["code"]}).status_code == 400 and t.post("/api/tv/collect", json={"secret": d["secret"]}).status_code == 410
    auth._guesses.clear(); a = [go() for _ in range(8)]; assert len(auth._pairs) <= 5 and web.post("/api/tv/find", json={"code": a[-1]["code"]}).status_code == 200
    assert go("A\n\t<b>" + "x" * 90)["code"] and max(len(p["name"]) for p in auth._pairs.values()) == 40 and not any("\n" in p["name"] for p in auth._pairs.values())
    d = go(); web.post("/api/tv/approve", json={"code": d["code"]}); web.post("/api/people/boss/password", json={"password": "another-pass-1"})
    assert t.post("/api/tv/collect", json={"secret": d["secret"]}).status_code == 410            # approved, but the password changed first
    d = go()
    for _ in range(10): assert web.post("/api/tv/find", json={"code": "zzz-zzz"}).status_code == 400
    assert "Too many" in web.post("/api/tv/find", json={"code": d["code"]}).json()["detail"]
    assert person("kid", "correct-horse2").post("/api/tv/find", json={"code": d["code"]}).status_code == 200      # only that account waits


# ---- recording ----
@pytest.fixture
def rec(web, tuner, tmp_path, monkeypatch):
    d = tmp_path / "rec"; d.mkdir(); monkeypatch.setattr(recorder, "DIR", str(d)); monkeypatch.setattr(recorder, "MIN_FREE", 0)
    monkeypatch.setattr(recorder, "RETRY", .2); settings.save({"dvr": {"late": 0}}); recorder._stopping.clear()
    yield d
    recorder.shutdown(); [t.join(20) for t in list(recorder.active.values())]; recorder._stopping.clear(); recorder.halt.clear()


def on_now(web): return web.get("/api/live/7/guide").json()["programmes"]
def wait(web, status, secs=40):
    end = time.time() + secs
    while time.time() < end:
        recorder.tick(); l = web.get("/api/recordings").json()["items"]
        if l and l[0]["status"] == status: return l[0]
        time.sleep(.1)
    raise AssertionError((status, l))


def ends_in(secs):
    with db.conn() as c: c.execute("UPDATE recordings SET stop=?", (int(time.time()) + secs,))


def test_record_play_resume_and_delete(web, rec):
    p = on_now(web)[0]; assert p["title"] == "News & Weather" and not p["rec"]
    assert web.post("/api/recordings", json={"channel": 7, "start": p["start"]}).status_code == 200
    assert web.post("/api/recordings", json={"channel": 7, "start": p["start"]}).status_code == 400 and on_now(web)[0]["rec"]
    ends_in(7); r = wait(web, "done"); assert r["dur"] > 3 and r["error"] == "" and "path" not in r, r
    assert [f for f in os.listdir(rec) if f.endswith(".mkv")][0].startswith("News & Weather (") and not os.listdir(rec / ".parts")
    d = web.post(f"/api/play/{-r['id']}", json={"quality": "480"}); assert d.status_code == 200, d.text
    x = web.post(f"/api/progress/{-r['id']}", json={"pos": 40, "dur": 100}); assert x.status_code == 200, x.text
    with db.conn() as c: assert [tuple(q)[:5] for q in c.execute("SELECT * FROM progress")] == [("boss", "rec:1", 0, 0, 40)]
    assert web.get("/api/recordings").json()["items"][0]["pos"] == 40
    web.post(f"/api/stop/{d.json()['sid']}"); assert web.get("/api/library").status_code == 200
    web.post(f"/api/recordings/{r['id']}/remove"); assert web.get("/api/recordings").json()["items"] == [] and not [f for f in os.listdir(rec) if f.endswith(".mkv")]


def test_recording_goes_on_after_a_restart_and_a_refusal(web, rec, tuner):
    tuner.update(refuse="Channel unavailable: X: all 2 connections in use", refusals=2)
    web.post("/api/recordings", json={"channel": 7, "start": on_now(web)[0]["start"]}); recorder.tick()
    end = time.time() + 20
    while not recorder._parts(1) or os.path.getsize(recorder._parts(1)[0]) < 150_000: assert time.time() < end; time.sleep(.05)
    recorder.shutdown(); [t.join(20) for t in list(recorder.active.values())]
    assert web.get("/api/recordings").json()["items"][0]["status"] == "recording" and len(recorder._parts(1)) == 1
    recorder._stopping.clear(); ends_in(6); r = wait(web, "done"); assert r["dur"] > 4


def test_stop_early_keeps_it_and_failure_says_why(web, rec, tuner):
    web.post("/api/recordings", json={"channel": 7, "start": on_now(web)[0]["start"]}); recorder.tick()
    end = time.time() + 20
    while not recorder._parts(1) or os.path.getsize(recorder._parts(1)[0]) < 200_000: assert time.time() < end; time.sleep(.05)
    web.post("/api/recordings/1/remove"); assert wait(web, "done")["size"] > 0
    x = web.post("/api/recordings", json={"channel": 7, "start": on_now(web)[0]["start"]}); assert x.status_code == 400 and "Delete it first" in x.json()["detail"]
    web.post("/api/recordings/1/remove"); tuner.update(refuse="Channel unavailable: X: all 2 connections in use", refusals=999)
    web.post("/api/recordings", json={"channel": 7, "start": on_now(web)[0]["start"]}); ends_in(4)
    assert "in use" in wait(web, "failed")["error"]


def test_series_clashes_and_who_may_record(web, rec):
    n = int(time.time())
    with db.conn() as c:
        c.execute("INSERT INTO live_channels VALUES(9,9,'9','Nine','Kids','')")
        for ch, a, title, sub in ((7, 5000, "Soap", "Ep 1"), (7, 9000, "Soap", "Ep 2"), (7, 12000, "Soap", "Ep 1"), (8, 5000, "A", ""), (9, 5000, "B", "")):
            c.execute("INSERT INTO live_prog VALUES(?,?,?,?,?,'')", (ch, n + a, n + a + 1800, title, sub))
    assert web.post("/api/recordings", json={"channel": 7, "start": n + 5000, "series": True}).status_code == 200
    items = web.get("/api/recordings").json()["items"]; assert [i["sub"] for i in items] == ["Ep 1", "Ep 2"]          # the repeat is left out
    web.post(f"/api/recordings/{items[1]['id']}/remove"); recorder.match_rules(); assert len(web.get("/api/recordings").json()["items"]) == 1      # a cancelled one stays cancelled
    assert web.post("/api/recordings", json={"channel": 8, "start": n + 5000}).status_code == 200
    r = web.post("/api/recordings", json={"channel": 9, "start": n + 5000}); assert r.status_code == 400 and "all your IPTV" in r.json()["detail"]
    k = person("kid", "correct-horse2")         # an older account: Live TV but no recording
    assert k.get("/api/recordings").status_code == 403 and k.post("/api/recordings", json={"channel": 7, "start": n + 9000}).status_code == 403
    web.post("/api/people/kid", json={"role": "viewer", "libs": [], "live": True, "streams": 1, "record": True})
    assert k.get("/api/recordings").json()["items"] == [] and k.post(f"/api/recordings/{items[0]['id']}/remove").status_code == 404 and k.post("/api/rules/1/remove").status_code == 404
    web.post("/api/rules/1/remove"); assert [i["title"] for i in web.get("/api/recordings").json()["items"]] == ["A"]


@pytest.mark.parametrize("how", ["untick", "delete"])
def test_bookings_go_when_someone_may_no_longer_record(web, rec, how):
    yes = {"role": "viewer", "libs": [], "live": True, "streams": 1, "record": True}
    k = person("kid", "correct-horse2"); web.post("/api/people/kid", json=yes); n = int(time.time())
    with db.conn() as c: c.execute("INSERT INTO live_prog VALUES(7,?,?,'Soap','Ep 1','')", (n + 5000, n + 6000))
    assert k.post("/api/recordings", json={"channel": 7, "start": n + 5000, "series": True}).status_code == 200
    web.post("/api/people/kid", json=yes); assert len(web.get("/api/recordings").json()["items"]) == 1        # saving without a change keeps them
    web.post("/api/people/kid", json=yes | {"record": False}) if how == "untick" else web.post("/api/people/kid/delete", json={})
    recorder.match_rules(); d = web.get("/api/recordings").json(); assert d["items"] == [] and d["rules"] == []


def test_recordings_are_private(web, rec):
    open(rec / "x.mkv", "w").write("x")
    with db.conn() as c: c.execute("INSERT INTO recordings(username,channel,chname,title,sub,descr,start,stop,status,path) VALUES('boss',7,'One','T','','',1,2,'done','x.mkv')")
    web.post("/api/people/kid", json={"role": "viewer", "libs": ["movies"], "live": True, "streams": 1, "record": True}); k = person("kid", "correct-horse2")
    assert k.post("/api/play/-1", json={}).status_code == 404 and k.post("/api/progress/-1", json={"pos": 50, "dur": 60}).status_code == 404
    assert k.get("/api/subs/-1/f0").status_code == 404 and web.post("/api/play/-1", json={}).status_code == 415      # the owner gets as far as reading it


def test_address_for_invites(web, monkeypatch):
    assert web.get("/api/library").json()["url"] == ""
    monkeypatch.setattr(main, "URL", "https://x"); assert web.get("/api/library").json()["url"] == "https://x"


def test_app_files(env):
    c = TestClient(main.app)
    m = c.get("/static/manifest.webmanifest"); assert m.headers["content-type"].startswith("application/manifest+json") and m.json()["display"] == "standalone"
    assert all(c.get(i["src"]).content[:4] == b"\x89PNG" for i in m.json()["icons"]) and c.get("/sw.js").status_code == 200 and c.get("/static/offline.html").status_code == 200


def test_coming_soon_trailers(web):
    kid = TestClient(main.app); kid.post("/api/login", json={"username": "kid", "password": "correct-horse2"})
    web.post("/api/people/kid", json={"role": "viewer", "libs": ["movies"], "live": False, "streams": 1})
    d = f"{library.MEDIA}/placeholder/movie4k/Later (2027)"; os.makedirs(d); f = f"{d}/Later (2027) {{tmdb-9}} {{edition-Trailer}}.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=40", "-c:v", "libx264", "-pix_fmt", "yuv420p", f], check=True)
    s = f"{library.MEDIA}/placeholder/tv/New Show (2027) {{tvdb-8}}"; os.makedirs(s); open(f"{s}/trailer.mp4", "w").write("x")
    json.dump({"episodes": [], "titles": {"film:tmdb:9": {"title": "Later On", "year": 2027, "overview": "o", "genres": [], "rating": None, "cert": "", "runtime": None, "cinema": "2027-01-03", "home": None}}}, open(f"{db.DATA}/metadata.json", "w"))
    os.makedirs(f"{db.DATA}/art", exist_ok=True); open(f"{db.DATA}/art/{library.art_name('film:tmdb:9', 'poster')}", "w").write("p")
    library.scan(); assert library.state["files"] == 3 and library.state["titles"] == 2 and not library.state["error"]
    l = web.get("/api/library").json(); assert [(t["title"], t["kind"], t["cinema"]) for t in l["soon"]] == [("Later On", "film", "2027-01-03"), ("New Show", "show", None)] and "Later On" not in [t["title"] for t in l["titles"]]
    t = l["soon"][0]; assert web.get(t["poster"]).status_code == 200 and web.get(t["poster"].replace("poster", "wide")).status_code == 404 and web.get(t["poster"].replace("poster", "other")).status_code == 404 and web.get(f"/api/title/{t['id']}").status_code == 404
    p = web.post(f"/api/play/{t['file']}", json={}); assert p.status_code == 200, p.text
    assert web.post(f"/api/progress/{t['file']}", json={"pos": 39, "dur": 40, "sid": p.json()["sid"]}).json() == {"alive": True}
    with db.conn() as c: assert c.execute("SELECT COUNT(*) FROM progress").fetchone()[0] == 0
    assert kid.get("/api/library").json()["soon"] == [] and kid.get(t["poster"]).status_code == 404 and kid.post(f"/api/play/{t['file']}", json={}).status_code == 404
    real = f"{library.MEDIA}/movie4k/Later (2027) {{tmdb-9}}"; os.makedirs(real); open(f"{real}/Later (2027).mkv", "w").write("x")       # it arrives
    library.scan(); l = web.get("/api/library").json(); assert [x["title"] for x in l["soon"]] == ["New Show"] and "Later On" in [x["title"] for x in l["titles"]]
    import shutil
    shutil.rmtree(f"{library.MEDIA}/placeholder"); library.scan(); assert web.get("/api/library").json()["soon"] == [] and not library.state["error"]


def test_collections_follow_access(web):
    json.dump({"episodes": [], "titles": {"film:tmdb:1": {"title": "Test Film", "year": 2020, "overview": "", "genres": ["Drama"], "rating": 7, "cert": "", "runtime": 1, "collection": "Test"},
               "show:tvdb:2": {"title": "Show", "year": 2021, "overview": "", "genres": [], "rating": None, "cert": "", "runtime": None, "collection": "BBC One"}}}, open(f"{db.DATA}/metadata.json", "w"))
    library.scan(); assert {t["title"]: t["collection"] for t in web.get("/api/library").json()["titles"]} == {"Test Film": "Test", "Show": "BBC One"}
    web.post("/api/people/kid", json={"role": "viewer", "libs": ["movies"], "live": False, "streams": 1})
    k = TestClient(main.app); k.post("/api/login", json={"username": "kid", "password": "correct-horse2"}); assert [t["collection"] for t in k.get("/api/library").json()["titles"]] == ["Test"]


def test_film_page_details_follow_access(web):
    base = f"{library.MEDIA}/movies/Test Film (2020) {{tmdb-1}}"; import shutil
    shutil.copy(f"{base}/Test Film (2020) [WEBDL-1080p][h264].mkv", f"{base}/Test Film (2020)-trailer.mkv"); os.makedirs(f"{base}/Featurettes"); shutil.copy(f"{base}/Test Film (2020)-trailer.mkv", f"{base}/Featurettes/Making it.mkv")
    open(f"{base}/Test Film (2020)-sample.mkv", "w").write("x"); four = f"{library.MEDIA}/movie4k/Four (2022) {{tmdb-4}}"; os.makedirs(four); open(f"{four}/Four (2022).mkv", "w").write("x")
    d = lambda **k: {"cast": [["Ann O'Dell", "Her", "https://image.tmdb.org/a.jpg"]], "directors": ["Dee"], "reviews": [], "similar": []} | k
    json.dump({"film:tmdb:1": d(latest=[{"by": "New", "date": "2026-12-16", "score": 8, "text": "t", "link": "https://x"}], similar=["film:tmdb:4", "film:tmdb:99"], reviews=[{"by": "C", "source": "S", "text": "<b>ok</b>", "link": "javascript:1", "good": True}]), "film:tmdb:4": d()}, open(f"{db.DATA}/details.json", "w"))
    library.scan(); assert library.state["files"] == 4 and library.state["titles"] == 3 and not library.state["error"], library.state
    ids = {t["title"]: t["id"] for t in web.get("/api/library").json()["titles"]}; t = web.get(f"/api/title/{ids['Test Film']}").json()
    assert [x["name"] for x in t["extras"]] == ["Trailer", "Making it"] and t["similar"] == [ids["Four"]] and t["cast"][0]["role"] == "Her" and t["directors"] == ["Dee"] and len(t["reviews"]) == 1 and t["latest"][0]["date"] == "2026-12-16" and web.get(f"/api/title/{ids['Four']}").json()["latest"] == [] and len(t["items"]) == 1
    p = web.post(f"/api/play/{t['extras'][0]['id']}", json={}); assert p.status_code == 200, p.text
    web.post(f"/api/progress/{t['extras'][0]['id']}", json={"pos": 59, "dur": 60}); assert web.get(f"/api/title/{ids['Test Film']}").json()["items"][0]["done"] is False
    assert len(web.get("/api/person", params={"name": "ann o'dell"}).json()["titles"]) == 2 and web.get("/api/person", params={"name": "Nobody"}).status_code == 404
    web.post("/api/people/kid", json={"role": "viewer", "libs": ["movies"], "live": False, "streams": 1}); k = TestClient(main.app); k.post("/api/login", json={"username": "kid", "password": "correct-horse2"})
    assert k.get(f"/api/title/{ids['Test Film']}").json()["similar"] == [] and len(k.get("/api/person", params={"name": "Ann O'Dell"}).json()["titles"]) == 1
    web.post("/api/people/kid", json={"role": "viewer", "libs": ["tv"], "live": False, "streams": 1}); assert k.post(f"/api/play/{t['extras'][0]['id']}", json={}).status_code == 404 and k.get("/api/person", params={"name": "Ann O'Dell"}).status_code == 404
    os.unlink(f"{base}/Test Film (2020)-trailer.mkv"); library.scan(); assert [x["name"] for x in web.get(f"/api/title/{ids['Test Film']}").json()["extras"]] == ["Making it"]


# ---- settings ----
def test_settings_are_for_admins_only(web):
    k = person("kid", "correct-horse2")
    for u in ("/api/dashboard", "/api/settings", "/api/devices", "/api/backups/auto-20260101-000000.json.gz"): assert k.get(u).status_code == 403, u
    for u in ("/api/settings", "/api/backups", "/api/backups/x/restore", "/api/backups/x/delete", "/api/backups/upload", "/api/devices/1/remove"): assert k.post(u, json={}).status_code == 403, u
    assert TestClient(main.app).get("/api/dashboard").status_code == 401


def test_library_off_hides_it_and_stops_it(web):
    t = next(x for x in web.get("/api/library").json()["titles"] if x["kind"] == "film"); f = web.get(f"/api/title/{t['id']}").json()["items"][0]["files"][0]["id"]
    assert web.post(f"/api/play/{f}", json={}).status_code == 200
    web.post("/api/settings", json={"libs": {"movies": {"on": False, "name": " My  films "}}}); assert not media.sessions
    d = web.get("/api/library").json(); assert [x["kind"] for x in d["titles"]] == ["show"] and d["names"]["movies"] == "My films"
    assert web.get(f"/api/title/{t['id']}").status_code == 404 and web.post(f"/api/play/{f}", json={}).status_code == 404 and web.get(f"/api/art/{t['id']}/poster").status_code == 404
    library.scan(); assert next(l for l in web.get("/api/settings").json()["libs"] if l["id"] == "movies")["files"] == 1           # remembered
    assert web.get("/api/people").json()["people"][0]["libs"] == list(auth.LIBS)                                                  # what they're allowed doesn't change
    web.post("/api/settings", json={"libs": {}}); assert len(web.get("/api/library").json()["titles"]) == 2
    for bad in ({"libs": {"../etc": {}}}, {"libs": {"tv": {"name": ""}}}, {"libs": {"tv": 1}}, {"scan_hours": 5}, {"scan_hours": True}, {"nope": 1}, {"backup": {"keep": 1}}, {"backup": {"hour": "3"}}, {"backup": 3}): assert web.post("/api/settings", json=bad).status_code == 400, bad


def test_dashboard(web):
    import logging
    logging.getLogger("tellynest.live").warning("could not open http://tuner/o/SECRET/x.m3u now"); d = web.get("/api/dashboard")
    assert "SECRET" not in d.text and d.json()["problems"][0]["what"] == "could not open (address) now"
    d = d.json(); assert d["people"] == 2 and sum(l["titles"] for l in d["libs"]) == 2 and d["watching"] == [] and d["free"] > 0 and d["next"] is None


def test_devices(web):
    k = TestClient(main.app, headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605 (KHTML, like Gecko) Version/26.0 Mobile/15E Safari/604.1"}); k.post("/api/login", json={"username": "kid", "password": "correct-horse2"})
    l = web.get("/api/devices"); assert all(x not in l.text for x in (web.cookies[auth.COOKIE], k.cookies[auth.COOKIE])); l = l.json()
    mine, kid = next(d for d in l if d["this"]), next(d for d in l if d["user"] == "kid"); assert kid["name"] == "Safari on iPhone" and mine["user"] == "boss"
    assert web.post(f"/api/devices/{mine['id']}/remove").status_code == 404 and web.post(f"/api/devices/{kid['id']}/remove").status_code == 200 and k.get("/api/library").status_code == 401


def test_backup_and_restore(web):
    k = person("kid", "correct-horse2"); f = next(web.get(f"/api/title/{t['id']}").json()["items"][0]["files"][0]["id"] for t in web.get("/api/library").json()["titles"] if t["kind"] == "film")
    k.post(f"/api/progress/{f}", json={"pos": 40, "dur": 60}); web.post("/api/settings", json={"scan_hours": 12})
    name = web.post("/api/backups").json()["name"]; assert oct(os.stat(backup.path(name)).st_mode)[-3:] == "600"
    data = web.get("/api/backups/" + name).content; assert data[:2] == b"\x1f\x8b"
    web.post("/api/people/kid/delete"); web.post("/api/settings", json={"scan_hours": 1}); auth.set_user("new", "correct-horse3"); n = person("new", "correct-horse3")
    web.post("/api/account/password", json={"current": "correct-horse", "new": "changed-since-1"})
    assert web.post(f"/api/backups/{name}/restore").status_code == 200
    assert web.get("/api/settings").json()["scan_hours"] == 12 and n.get("/api/library").status_code == 401 and {p["username"] for p in auth.people()} == {"boss", "kid"}
    k = person("kid", "correct-horse2"); assert k.get("/api/library").json()["continue"][0]["pos"] == 40
    assert TestClient(main.app).post("/api/login", json={"username": "boss", "password": "changed-since-1"}).status_code == 200        # the admin's own account is left alone
    assert [b["kind"] for b in backup.listing()].count("before-restore") == 1
    web.post("/api/people/kid/delete"); assert web.post("/api/backups/upload", content=data).status_code == 200 and len(auth.people()) == 2
    web.post(f"/api/backups/{name}/delete"); assert web.get("/api/backups/" + name).status_code == 404 and web.get("/api/backups/..%2f..%2fplayer.db").status_code == 404


def test_bad_backups_change_nothing(web):
    import gzip
    good = json.loads(gzip.decompress(open(backup.path(backup.make()), "rb").read())); before = auth.people()
    def put(**k): d = json.loads(json.dumps(good)); d["tables"] |= k.pop("tables", {}); return gzip.compress(json.dumps(d | k).encode())
    u = good["tables"]["users"][0]; p = {"username": "kid", "key": "film:1", "season": 0, "ep": 0, "pos": 1, "dur": 2, "done": 0, "updated": 1}
    bad = [b"", b"hello", gzip.compress(b"[]"), put()[:-20], put()[:40] + b"broken" + put()[46:], put(app="other"), put(format=2), put(tables={"users": [u | {"role": "king"}]}), put(tables={"users": [u | {"username": "../x"}]}), put(tables={"users": [u | {"salt": "zz"}]}),
           put(tables={"users": [{"username": "half"}]}), put(tables={"progress": [p | {"pos": "far"}]}), put(tables={"progress": [p | {"pos": float("nan")}]}), put(tables={"progress": [p | {"updated": 10 ** 400}]}), put(tables={"progress": [3]}), put(tables={"settings": [{"key": "scan_hours", "value": "5"}]})]
    for i, b in enumerate(bad): r = web.post("/api/backups/upload", content=b); assert r.status_code == 400 and "backup" in r.json()["detail"], (i, r.text)
    assert auth.people() == before and not [b for b in backup.listing() if b["kind"] == "before-restore"]
    assert web.post("/api/backups/upload", content=put(tables={"users": good["tables"]["users"] + [u | {"username": "x1x", "role": "viewer", "surprise; DROP TABLE users": 1}]})).status_code == 200 and len(auth.people()) == 3


def test_nightly_backups_are_tidied(env):
    noon = time.mktime((2026, 12, 20, 12, 0, 0, 0, 0, -1)); assert backup.due(noon) and not backup.due(noon - 10 * 3600)
    for i in range(16): open(os.path.join(backup.folder(), f"auto-202611{i + 1:02}-030000.json.gz"), "w").close() if os.path.isdir(backup.folder()) else (os.makedirs(backup.folder()), None)
    for i, b in enumerate(sorted(os.listdir(backup.folder()))): os.utime(os.path.join(backup.folder(), b), (i + 1, i + 1))
    a = backup.make("auto"); l = [b["name"] for b in backup.listing()]; assert len(l) == 14 and l[0] == a and not backup.due(time.time())
    settings.save({"backup": {"on": False}}); assert not backup.due(noon)


# ---- settings, stage 2 ----
def test_new_settings_start_as_things_were(env):
    assert settings.get("dvr") == {"early": 1, "late": 3, "keep": 0} and settings.get("streams") == 2 and settings.get("hidden") == [] and settings.get("convert") == {"most": 2, "engine": "auto", "quality": 0}
    assert recorder.pad() == (60, 180)


def test_stage2_settings_are_checked_and_private(web, tuner):
    k = person("kid", "correct-horse2")
    with db.conn() as c: boss = auth.new_session("boss"); c.execute("UPDATE sessions SET name='Telly' WHERE token=?", (auth._key(boss),))
    tv = TestClient(main.app, headers={"Authorization": "Bearer " + boss}); assert tv.get("/api/live").status_code == 200
    for who in (k, tv):
        for u in ("/api/settings", "/api/settings/live", "/api/settings/network"): assert who.get(u).status_code == 403, u
        for u in ("/api/settings", "/api/settings/tunerkit", "/api/settings/guide", "/api/settings/test"): assert who.post(u, json={"address": "x"}).status_code == 403, u
    for bad in ({"dvr": {"keep": 1}}, {"dvr": {"early": True}}, {"dvr": []}, {"streams": 0}, {"streams": 9}, {"streams": "2"}, {"hidden": ["7"]}, {"hidden": 7}, {"hidden": [True]}, {"convert": {"most": 50}}, {"convert": {"engine": "rm"}}, {"convert": {"quality": 4320}},
                {"convert": {"x": 1}}, {"network": {"url": "javascript:alert(1)"}}, {"network": {"url": "https://x/y"}}, {"network": {"url": "https://a@b"}}, {"network": {}}): assert web.post("/api/settings", json=bad).status_code == 400, bad
    web.post("/api/settings", json={"network": {"url": " https://TV.Example.com/ "}}); assert web.get("/api/library").json()["url"] == "https://tv.example.com"
    web.post("/api/settings", json={"network": {"url": ""}}); assert web.get("/api/library").json()["url"] == ""


def test_tunerkit_address(web, tuner):
    d = web.get("/api/settings/live"); assert "SECRET" not in d.text and "/o/***/" in d.json()["address"] and len(d.json()["channels"]) == 2
    old = live.playlist_url()
    for bad in ("file:///etc/passwd", "http://x/playlist.m3u", old + "?a=1", old.replace("SECRET", "WRONG"), "http://127.0.0.1:1/o/SECRET/playlist.m3u", "http://bad host/o/S/playlist.m3u", ""):
        r = web.post("/api/settings/tunerkit", json={"address": bad}); assert r.status_code == 400 and "SECRET" not in r.text, bad
    assert live.playlist_url() == old
    assert web.post("/api/settings/tunerkit", json={"address": f" {old}\n"}).status_code == 200 and live.playlist_url() == old and oct(os.stat(f"{db.DATA}/livetv.json").st_mode)[-3:] == "600"
    assert web.post("/api/settings/guide").status_code == 200; tuner["down"] = True; assert web.post("/api/settings/guide").status_code == 502
    assert "SECRET" not in web.get("/api/dashboard").text + web.get("/api/settings").text


def test_hidden_channels(web, rec):
    n = on_now(web)[0]["start"]; web.post("/api/recordings", json={"channel": 7, "start": n}); web.post("/api/settings", json={"hidden": [7]})
    assert [c["id"] for c in web.get("/api/live").json()["channels"]] == [8] and "7" not in live.grid()["rows"] and 7 not in live.grid()["rows"]
    assert web.get("/api/live/7/guide").status_code == 404 and web.post("/api/live/7/play", json={}).status_code >= 400 and not media.sessions
    assert len(web.get("/api/recordings").json()["items"]) == 1                                           # what was booked still records
    later = next(p for p in _progs(7) if p != n); assert web.post("/api/recordings", json={"channel": 7, "start": later}).status_code == 400
    live.refresh(); assert len(web.get("/api/live").json()["channels"]) == 1 and [c["on"] for c in web.get("/api/settings/live").json()["channels"]] == [False, True]
    assert web.get("/api/dashboard").json()["live"]["channels"] == 1


def _progs(ch):
    with db.conn() as c: return [r[0] for r in c.execute("SELECT start FROM live_prog WHERE channel=? ORDER BY start", (ch,))]


def test_old_recordings_are_tidied_and_nothing_else(web, rec):
    n = int(time.time()); day = 86400
    with db.conn() as c:
        for i, (status, age) in enumerate((("done", 40), ("done", 5), ("done", 40), ("failed", 40), ("recording", 40)), 1):
            (rec / f"{i}.mkv").write_text("x"); c.execute("INSERT INTO recordings(id,username,channel,chname,title,sub,descr,start,stop,status,path) VALUES(?,'boss',?,'One','T','','',?,?,?,?)", (i, i, n - age * day - 60, n - age * day, status, f"{i}.mkv"))
        c.execute("INSERT INTO recordings(id,username,channel,chname,title,sub,descr,start,stop,status,path) VALUES(6,'boss',6,'One','T','','',1,2,'done','../outside.mkv')")
    (rec / "mine.mkv").write_text("x"); (rec.parent / "outside.mkv").write_text("x")
    recorder.tidy(); assert len(os.listdir(rec)) == 6                                                       # kept for good unless asked
    settings.save({"dvr": {"keep": 30, "late": 0}}); s = media.Session("boss", {"id": -3}, None, "copy", 0, 0, None, 0); media.sessions["x"] = s
    try: recorder.tidy()
    finally: media.sessions.pop("x")
    assert sorted(os.listdir(rec)) == ["2.mkv", "3.mkv", "4.mkv", "5.mkv", "mine.mkv"] and (rec.parent / "outside.mkv").exists()
    recorder.tidy(); assert not (rec / "3.mkv").exists()


def test_highest_quality_and_processor_only(web, tuner):
    v = {"dv": None, "codec": "h264", "pix": "yuv420p", "interlaced": False, "h": 1080, "w": 1920}; p = {"video": v}; wide = {"video": v | {"h": 1600, "w": 3840}}
    assert media.decide(p, "auto", {})[0] == "copy" and media.decide(p, "auto", {}, 1080)[0] == "copy" and media.decide(wide, "auto", {}, 1080) == ("convert", 1080, 8000)
    assert media.decide(p, "auto", {}, 720) == ("convert", 720, 4000) and media.decide(p, "1080", {}, 480) == ("convert", 480, 1500) and media.decide(p, "480", {}, 1080) == ("convert", 480, 1500)
    web.post("/api/settings", json={"convert": {"engine": "cpu", "quality": 480}}); assert web.get("/api/library").json()["most"] == 480
    d = web.post("/api/live/7/play", json={"quality": "auto"}).json(); assert (d["height"], d["engine"]) == (480, "cpu")


def test_connection_test(web, tuner, monkeypatch):
    real = main.urllib.request.urlopen; monkeypatch.setattr(main.urllib.request, "urlopen", lambda u, **k: real(u, **k) if "127.0.0.1" in u else (_ for _ in ()).throw(OSError("no internet in tests")))
    assert [x["ok"] for x in web.post("/api/settings/test").json()] == [False, True]; tuner["down"] = True; r = web.post("/api/settings/test"); assert not r.json()[1]["ok"] and "SECRET" not in r.text


# ---- settings, stage 3: watchlist and languages ----
def as_tv(user):
    with db.conn() as c: pass
    t = auth.new_session(user)
    with db.conn() as c: c.execute("UPDATE sessions SET name='Telly' WHERE token=?", (auth._key(t),))
    return TestClient(main.app, headers={"Authorization": "Bearer " + t})


def test_watchlist(web):
    ts, f = ids(web); k = person("kid", "correct-horse2"); tv = as_tv("boss"); mine = lambda c=web: c.get("/api/library").json()["watchlist"]
    assert mine() == []
    for i in (ts["film"], ts["show"], ts["show"]): assert tv.post(f"/api/watchlist/{i}", json={"on": True}).status_code == 200
    with db.conn() as c: c.execute("UPDATE watchlist SET added=added+5 WHERE key LIKE 'show:%' OR key LIKE 'tv:%'")
    assert sorted(mine()) == sorted([ts["film"], ts["show"]]) and mine(k) == []                                 # each person has their own
    library.scan(); assert len(mine()) == 2
    web.post("/api/people/kid", json={"role": "viewer", "libs": ["tv"], "live": False, "streams": 1}); assert k.post(f"/api/watchlist/{ts['film']}", json={"on": True}).status_code == 404
    k.post(f"/api/watchlist/{ts['show']}", json={"on": True}); web.post("/api/people/kid", json={"role": "viewer", "libs": ["movies"], "live": False, "streams": 1}); assert mine(k) == []      # no longer shared with them
    web.post(f"/api/progress/{f}", json={"pos": 35, "dur": 60}); assert ts["film"] in mine()
    web.post(f"/api/progress/{f}", json={"pos": 60, "dur": 60}); assert mine() == [ts["show"]]                     # watched, so it leaves
    web.post(f"/api/watchlist/{ts['film']}", json={"on": True}); assert ts["film"] in mine(); web.post(f"/api/watched/{ts['film']}", json={"done": True}); assert mine() == [ts["show"]]
    web.post(f"/api/watched/{ts['show']}", json={"season": 1, "ep": 1, "done": True}); assert mine() == [ts["show"]]
    web.post(f"/api/watchlist/{ts['show']}", json={"on": False}); assert mine() == []
    web.post("/api/people/kid/delete")
    with db.conn() as c: assert not c.execute("SELECT 1 FROM watchlist").fetchone()


def test_languages_belong_to_each_person(web):
    k = person("kid", "correct-horse2"); d = web.get("/api/library").json(); assert d["languages"] == {"audio": "eng", "subs": "off", "sublang": "eng"} and ["fre", "French"] in d["language_choices"]
    assert as_tv("kid").post("/api/languages", json={"audio": "fre", "subs": "always", "sublang": "eng"}).status_code == 200
    assert k.get("/api/library").json()["languages"]["audio"] == "fre" and web.get("/api/library").json()["languages"]["audio"] == "eng"
    for bad in ({"audio": "xx", "subs": "off", "sublang": "eng"}, {"audio": "eng", "subs": "yes", "sublang": "eng"}, {"audio": "eng", "subs": "off", "sublang": "file"}): assert web.post("/api/languages", json=bad).status_code == 400
    _, f = ids(web); assert web.post(f"/api/play/{f}", json={}).json()["sub"] is None and k.post(f"/api/play/{f}", json={}).json()["sub"] == "f0"


def test_which_sound_and_subtitles():
    a = lambda i, l, d=False, t="": {"index": i, "lang": l, "default": d, "title": t}
    l = [a(1, "jpn", True), a(2, "eng"), a(3, "fra"), a(4, "fre", False, "Commentary")]
    assert [media.pick_audio(l, None, x)["index"] for x in ("eng", "fre", "ger", "file")] == [2, 3, 1, 1] and media.pick_audio(l, 4, "eng")["index"] == 4
    s = lambda i, l, f=False, d=False: {"id": i, "lang": l, "forced": f, "deaf": d}
    subs = [s("e1", "eng", True), s("e2", "eng", False, True), s("e3", "eng"), s("f0", "en"), s("e4", "fre")]
    pick = lambda heard, mode, lang, l=subs: media.pick_subs(l, heard, mode, lang)
    assert pick("jpn", "off", "eng") is None and pick("jpn", "foreign", "eng") == "f0" and pick("eng", "always", "eng") == "f0"
    assert pick("en-GB", "foreign", "eng") == "e1" and pick("und", "foreign", "eng") == "e1" and pick("eng", "foreign", "eng", subs[1:]) is None      # just the foreign parts, or none
    assert pick("eng", "foreign", "fre") == "e4" and pick("eng", "always", "ger") is None and pick("jpn", "always", "eng", subs[:2]) == "e2"


def test_backups_hold_lists_and_languages_and_older_ones_still_work(web):
    import gzip
    ts, _ = ids(web); web.post(f"/api/watchlist/{ts['show']}", json={"on": True}); k = person("kid", "correct-horse2"); k.post(f"/api/watchlist/{ts['film']}", json={"on": True}); k.post("/api/languages", json={"audio": "fre", "subs": "foreign", "sublang": "wel"})
    good = open(backup.path(backup.make()), "rb").read(); web.post(f"/api/watchlist/{ts['show']}", json={"on": False}); web.post("/api/people/kid/delete")
    assert web.post("/api/backups/upload", content=good).status_code == 200 and web.get("/api/library").json()["watchlist"] == [ts["show"]]
    d = person("kid", "correct-horse2").get("/api/library").json(); assert d["watchlist"] == [ts["film"]] and d["languages"] == {"audio": "fre", "subs": "foreign", "sublang": "wel"}
    old = json.loads(gzip.decompress(good)); del old["tables"]["watchlist"]
    for u in old["tables"]["users"]: [u.pop(x) for x in ("audio", "subs", "sublang")]
    assert web.post("/api/backups/upload", content=gzip.compress(json.dumps(old).encode())).status_code == 200
    assert web.get("/api/library").json()["watchlist"] == [ts["show"]] and person("kid", "correct-horse2").get("/api/library").json()["languages"]["audio"] == "eng"
    old["tables"]["users"][1]["audio"] = "klingon"; assert web.post("/api/backups/upload", content=gzip.compress(json.dumps(old).encode())).status_code == 400


def test_hdr_choices():
    def p(**k): return {"video": dict(codec="hevc", pix="yuv420p10le", h=2160, w=3840, dv=None, interlaced=False, hdr=True, range="pq") | k}
    tv = {"hevc": True, "hevc10": True, "hdr": True, "dv": True}
    assert media.decide(p(), "auto", tv) == ("copy", 2160, 0) and media.decide(p(), "auto", tv | {"hdr": False})[0] == "convert"
    assert media.decide(p(range="", hdr=False), "auto", tv | {"hdr": False})[0] == "copy"            # 10-bit without HDR
    assert media.decide(p(), "auto", {"hevc": True, "hevc10": True})[0] == "copy"                    # browsers, as before
    assert media.decide(p(), "auto", tv, 1080) == ("convert", 1080, 8000) and media.decide(p(), "720", tv)[0] == "convert"
    assert media.decide(p(dv=5, range=""), "auto", tv)[0] == "copy"
    for caps, q, most in ((tv | {"dv": False}, "auto", 0), (tv, "1080", 0), (tv, "auto", 1080)):
        with pytest.raises(media.CantPlay): media.decide(p(dv=5, range=""), q, caps, most)
    assert media.rate("24000/1001") == 23.976 and media.rate("25/1") == 25 and media.rate("0/0") == 0 and media.rate(None) == 0


def test_hdr_front_page(tmp_path, monkeypatch):
    import contextlib, re, types
    monkeypatch.setattr(media.db, "conn", lambda: contextlib.nullcontext(types.SimpleNamespace(execute=lambda *a: None)))
    monkeypatch.setattr(media.settings, "get", lambda k: {"engine": "auto", "most": 2, "quality": 0})
    for trc, rng, want in (("smpte2084", "pq", "PQ"), ("arib-std-b67", "hlg", "HLG"), ("bt709", "", "SDR")):
        src = str(tmp_path / f"{trc}.mkv")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=24:d=9", "-f", "lavfi", "-i", "sine=d=9", "-vf", f"format=yuv420p10le,setparams=color_trc={trc}:color_primaries=bt2020:colorspace=bt2020nc",
                        "-c:v", "libx265", "-preset", "ultrafast",
                        "-x265-params", f"log-level=error:keyint=48:transfer={trc}:colorprim=bt2020:colormatrix=bt2020nc", "-c:a", "aac", src], check=True)
        p = media.probe({"id": -1, "path": src, "probe": None, "size": os.path.getsize(src)})
        assert p["video"]["range"] == rng and p["video"]["fps"] == 24 and p["video"]["dvok"] is False
        s = media.Session("boss", {"id": -1, "path": src, "size": os.path.getsize(src)}, p, "copy", 180, 0, p["audio"][0], 0)
        s.dir = str(tmp_path / ("out" + trc)); s.launch(); s.proc.wait()
        m = media.master(s)
        assert re.search(r'CODECS="hvc1\.2\.4\.L\d+(\.[0-9A-F]+)*,mp4a\.40\.2"', m) and f"VIDEO-RANGE={want}" in m and "RESOLUTION=320x180,FRAME-RATE=24.000" in m, m
        assert "SUPPLEMENTAL" not in m and m.endswith("\nindex.m3u8\n")
    assert media.codec_names(b"....") == ("", "") == media.codec_names(bytes([0, 0, 0, 31]) + b"hvcC" + bytes(23))
    dv = b"dvvC" + bytes([1, 0]) + ((8 << 9) | (6 << 3) | 5).to_bytes(2) + bytes([0x10])
    assert media.codec_names(bytes([0, 0, 0, 200]) + b"hvcC" + bytes([1, 2, 0x20, 0, 0, 0, 0xB0, 0, 0, 0, 0, 0, 153]) + dv) == ("hvc1.2.4.L153.B0", "dvh1.08.06")


def test_sound_choices():
    a = lambda codec, ch: {"codec": codec, "ch": ch, "index": 1, "lang": "eng", "title": "", "default": True}
    for codec, ch, tv, browser in (("eac3", 6, ("eac3", 6, True), ("aac", 2, False)), ("ac3", 2, ("ac3", 2, True), ("aac", 2, False)), ("truehd", 8, ("aac", 6, False), ("aac", 2, False)),
                                   ("dts", 6, ("aac", 6, False), ("aac", 2, False)), ("aac", 2, ("aac", 2, True), ("aac", 2, True)), ("aac", 6, ("aac", 6, True), ("aac", 2, False)), ("opus", 2, ("aac", 2, False), ("aac", 2, False))):
        assert media.sound(a(codec, ch), True) == tv and media.sound(a(codec, ch), False) == browser, codec
    assert media.sound(a("eac3", 8), "aac") == ("aac", 6, False) and media.sound(a("aac", 6), "aac") == ("aac", 6, True) and media.sound_name(a("dts", 8), True) == "Surround 5.1"
    assert media.sound_name(a("eac3", 6), True) == "Dolby Digital Plus 5.1" and media.sound_name(a("eac3", 6), False) == "Stereo" and media.sound_name(None, True) == ""


def test_surround_and_smaller_copy(web, env):
    folder = f"{library.MEDIA}/movie4k/Test Film (2020) {{tmdb-1}}"; os.makedirs(folder); big = f"{folder}/Test Film (2020) [WEBDL-2160p].mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=3840x2160:r=5:d=60", "-f", "lavfi", "-i", "sine=d=60", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-g", "10", "-c:a", "eac3", "-ac", "6", big], check=True)
    library.scan()
    with db.conn() as c:
        fid = c.execute("SELECT id FROM files WHERE path=?", (big,)).fetchone()[0]; small = c.execute("SELECT id FROM files WHERE root='movies' AND uhd=0").fetchone()[0]
    play = lambda **k: web.post(f"/api/play/{fid}", json=k)
    d = play(surround=True, quality="best").json(); assert (d["mode"], d["size"], d["best"], d["sound"]) == ("copy", 2160, 2160, "Dolby Digital Plus 5.1") and d["need"] > 0
    s = media.sessions[d["sid"]]; s.proc.wait()
    r = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", s.dir + "/index.m3u8"], capture_output=True, text=True).stdout)
    assert [(x["codec_name"], x.get("channels")) for x in r["streams"]][1] == ("eac3", 6)
    e = play(quality="1080", replaces=d["sid"]).json(); s = media.sessions[e["sid"]]
    assert e["mode"] == "copy" and s.file["id"] == small and e["size"] < 1000 and e["best"] == 2160 and e["sound"] == "Stereo" and e["audio"] == d["audio"]      # the 1080p copy, not a conversion
    f = play(quality="720", surround=True, start=31, replaces=e["sid"]).json(); s = media.sessions[f["sid"]]; assert f["mode"] == "convert" and s.file["id"] == fid and f["sound"] == "Surround 5.1"
    s.proc.wait(); r = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-of", "json", s.dir + "/index.m3u8"], capture_output=True, text=True).stdout)["streams"]
    assert r[1]["channels"] == 6 and abs(float(r[0]["start_time"]) - float(r[1]["start_time"])) < 0.3             # sound and picture start together
    web.post("/api/stop/" + f["sid"])
    with db.conn() as c:                # a different cut isn't used
        p = json.loads(c.execute("SELECT probe FROM files WHERE id=?", (small,)).fetchone()[0]); c.execute("UPDATE files SET probe=? WHERE id=?", (json.dumps(p | {"duration": 70}), small))
    g = play(quality="1080").json(); assert g["mode"] == "convert" and media.sessions[g["sid"]].file["id"] == fid


def test_preview_pictures(web, env):
    import threading, random
    fid = ids(web)[1]; yes = lambda: True
    with db.conn() as c: f = dict(c.execute("SELECT f.*, t.kind, t.title FROM files f JOIN titles t ON t.id=f.title_id WHERE f.id=?", (fid,)).fetchone())
    # a picture that gets brighter all the way through, so each small one says when it's from
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=black:s=640x360:r=5:d=1300,geq=lum='16+T*0.16':cb=128:cr=128", "-c:v", "libx264", "-preset", "ultrafast", "-g", "10", f["path"]], check=True)
    library.scan()
    with db.conn() as c: f = dict(c.execute("SELECT f.*, t.kind, t.title FROM files f JOIN titles t ON t.id=f.title_id WHERE f.id=?", (fid,)).fetchone())
    assert web.post(f"/api/play/{fid}", json={}).json()["previews"] is None; media.stop_all()
    previews.do(f, yes); d = web.post(f"/api/play/{fid}", json={}).json()["previews"]; assert (d["w"], d["h"], d["sheets"], d["every"]) == (320, 180, 2, 10)
    def at(t):
        n = t // 10; r = web.get(f"/api/play/{fid}/sheet/{n // 100}?v={d['v']}"); assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and "max-age" in r.headers["cache-control"]
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", "-", "-vf", f"crop=320:180:{n % 10 * 320}:{n % 100 // 10 * 180},scale=1:1,format=gray", "-f", "rawvideo", "-"], input=r.content, capture_output=True).stdout
        return raw[0]
    def film(t): return subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", f["path"], "-frames:v", "1", "-vf", "scale=1:1,format=gray", "-f", "rawvideo", "-"], capture_output=True).stdout[0]
    for t in (300, 500, 900, 1100): assert abs(at(t) - film(t)) < 5 < film(t) - film(t - 50), (t, at(t), film(t))
    kid = person("kid", "correct-horse2"); auth.update("kid", "viewer", ["tv"], False, 1, False); assert kid.get(f"/api/play/{fid}/sheet/0").status_code == 404 and web.get(f"/api/play/{fid}/sheet/9").status_code == 404
    assert main.TV_MAY.fullmatch(f"/api/play/{fid}/sheet/0") and "posters/previews" in previews.folder()
    n = previews.name(f); assert os.path.isdir(previews.folder(n)); os.utime(f["path"], (1, 1)); library.scan(); previews.tidy(); assert not os.path.exists(previews.folder(n))      # replaced
    with pytest.raises(previews.Stopped): previews.run(["sleep", "30"], lambda: False)
    assert previews.quiet() is False; media.stop_all(); assert previews.quiet() is True
    assert web.post("/api/settings", json={"previews": "x"}).status_code == 400 and web.get("/api/settings").json()["previews"]["all"] == 3


def test_openings(env):
    import random
    r = random.Random(3); noise = lambda n: [r.getrandbits(32) for _ in range(n)]; sec = lambda s: int(s / previews.ITEM); theme = noise(sec(40))
    rough = lambda l: [x ^ (1 << r.randrange(32)) ^ (1 << r.randrange(32)) if r.random() < .6 else x for x in l]
    ep = lambda before: noise(sec(before)) + [7] * sec(20) + rough(theme) + noise(sec(300))
    a, b, c, d = ep(30), ep(95), ep(0), noise(sec(400))
    s = previews.opening(a, [b, c, d]); assert s and abs(s[0] - 50) < 2 and abs(s[1] - 90) < 2, s
    assert previews.opening(d, [a, b, c]) is None and previews.opening(a, [b, d, noise(sec(300))]) is None          # only one other has it: a repeated scene
    assert previews.opening([7] * 3000, [[7] * 3000] * 3) is None and previews.opening(a, [b])                        # silence isn't; two episodes are enough if that's all there is


def test_credits(env, monkeypatch):
    import random
    r = random.Random(4); noise = lambda n: [r.getrandbits(32) for _ in range(n)]; sec = lambda s: int(s / previews.ITEM); theme = noise(sec(60)); pack = lambda l: previews.struct.pack(f"<{len(l)}I", *l)
    show = f"{library.MEDIA}/tv/Show (2021) {{tvdb-2}}/Season 02"; os.makedirs(show)
    for n in range(1, 5): open(f"{show}/Show (2021) - S02E0{n} - X [HDTV-720p].mkv", "w").write("x" * n)
    library.scan()
    with db.conn() as c: eps = [dict(x) for x in c.execute("SELECT * FROM files WHERE season=2 ORDER BY ep")]
    for f, (before, after) in zip(eps, ((290, 5), (250, 5), (270, 5), (200, 100))): previews.keep(previews.name(f), tail=pack(noise(sec(before)) + theme + noise(sec(after))), tail_at=1000)
    previews.find_openings(eps, lambda: True); got = [previews.known(f)[2] for f in eps]
    assert [round(g[0] / 5) for g in got[:3]] == [258, 250, 254] and got[3] is None, got               # the last one has something after the shared part
    assert all(previews.known(f)[1] is None for f in eps) and previews.tail_start({"duration": 3000}) == 2640 and previews.tail_start({"duration": 600}) == 390


def test_from_plex(web, tmp_path, monkeypatch):
    import sqlite3
    monkeypatch.setattr(plex, "DIR", str(tmp_path / "plex")); monkeypatch.setitem(plex._got, "people", None)
    assert web.get("/api/settings/plex").json()["people"] is None
    os.makedirs(plex.DIR); src = f"{plex.DIR}/{plex.NAME}"; c = sqlite3.connect(src); c.execute("PRAGMA journal_mode=WAL"); now = int(time.time())
    c.executescript("""CREATE TABLE accounts(id, name); CREATE TABLE metadata_item_settings(account_id, guid, view_offset, view_count, last_viewed_at);
        CREATE TABLE metadata_items(id INTEGER PRIMARY KEY, guid, metadata_type, duration); CREATE TABLE media_items(id INTEGER PRIMARY KEY, metadata_item_id); CREATE TABLE media_parts(media_item_id, file, duration);""")
    files = ["movies/Test Film (2020) {tmdb-1}/Old name.mkv", "tv/Show (2021) {tvdb-2}/Season 01/Show (2021) - S01E01-E02 - Two.mkv", "tv/Show (2021) {tvdb-2}/Season 01/Show (2021) - S01E03 - Three.mkv",
             "movies/Gone (2000) {tmdb-9}/Gone.mkv", "recordings/x/y/z.mkv"]
    for n, f in enumerate(files, 1):
        c.execute("INSERT INTO metadata_items VALUES(?,?,?,6000000)", (n, f"g{n}", 4 if "/Season" in f else 1)); c.execute("INSERT INTO media_items VALUES(?,?)", (n, n)); c.execute("INSERT INTO media_parts VALUES(?,?,6000000)", (n, f"{library.MEDIA}/{f}"))
    c.create_collation("icu_root", lambda a, b: (a > b) - (a < b)); c.execute("CREATE INDEX plexs_own ON metadata_items(guid COLLATE icu_root)")
    c.executemany("INSERT INTO accounts VALUES(?,?)", [(1, "me"), (2, ""), (3, "Pal")])
    c.executemany("INSERT INTO metadata_item_settings VALUES(?,?,?,?,?)", [(1, "g1", 1200000, 0, now - 50), (1, "g2", 0, 3, now - 900), (1, "g3", 600000, 1, now - 200 * 86400), (1, "g4", 0, 1, 5), (1, "g5", 0, 1, 5), (2, "g1", 0, 1, 5), (3, "g1", None, 1, now - 5), (3, "g3", 5000, 0, now)])
    c.commit()                                      # still open, so the newest changes are only in the -wal file
    d = web.get("/api/settings/plex").json(); assert [(p["name"], p["watched"], p["part"]) for p in d["people"]] == [("me", 3, 1), ("Pal", 1, 0)], d
    assert d["accounts"] == ["boss", "kid"] and not os.path.exists(os.path.join(db.DATA, "plex-copy")) and c.execute("SELECT COUNT(*) FROM accounts").fetchone()[0] == 3
    ts, film = ids(web); web.post(f"/api/progress/{film}", json={"pos": 40, "dur": 60})
    assert web.post("/api/settings/plex", json={"username": "boss", "plex_user": 1}).json() == {"added": 3} and web.post("/api/settings/plex", json={"username": "BOSS", "plex_user": 1}).json() == {"added": 0}
    with db.conn() as x: got = {(r["key"], r["ep"]): (r["pos"], r["done"], r["updated"]) for r in x.execute("SELECT * FROM progress WHERE username='boss'")}
    assert got["film:tmdb:1", 0][:2] == (40, 0) and got["show:tvdb:2", 1] == got["show:tvdb:2", 2] == (0, 1, now - 900) and got["show:tvdb:2", 3][1] == 1
    assert web.post("/api/settings/plex", json={"username": "nobody", "plex_user": 1}).status_code == 400 and web.post("/api/settings/plex", json={"username": "kid", "plex_user": 2}).status_code == 400
    kid = person("kid", "correct-horse2"); assert kid.get("/api/settings/plex").status_code == 403 and kid.post("/api/settings/plex", json={"username": "kid", "plex_user": 1}).status_code == 403
    tok = web.post("/api/invites", json={"note": "Pal", "libs": ["movies", "tv"], "live": False, "streams": 1, "plex_user": 3}).json()["token"]; assert web.get("/api/settings/plex").json()["invited"] == [3]
    g = TestClient(main.app); assert g.post("/api/invite/accept", json={"token": tok, "username": "pal", "password": "long-enough-1"}).status_code == 200
    end = time.time() + 10; n = 0
    while not n and time.time() < end:
        time.sleep(.05)
        with db.conn() as x: n = x.execute("SELECT COUNT(*) FROM progress WHERE username='pal' AND done=1").fetchone()[0]
    assert n == 1
    monkeypatch.setattr(plex, "_try_copy", lambda to: False); monkeypatch.setitem(plex._got, "people", None); r = web.get("/api/settings/plex"); assert r.status_code == 400 and "busy" in r.text
    b = sqlite3.connect(src + "-2026-12-18"); c.backup(b); b.close(); assert len(web.get("/api/settings/plex").json()["people"]) == 2; c.close()


# ---- visitors from the internet ----
def every_route():
    import re as r
    fill = {"tid": "1", "fid": "1", "rid": "1", "iid": "1", "cid": "7", "sid": "abc", "n": "0", "name": "x", "what": "poster", "sub": "f0"}
    for x in main.app.routes:
        for m in getattr(x, "methods", None) or ():
            if m in ("GET", "POST"): yield m, r.sub(r"{(\w+)}", lambda k: fill.get(k[1], "1"), x.path)


def test_every_address_needs_a_sign_in(env):
    c = TestClient(main.app); seen = 0
    for m, path in every_route():
        if path in main.OPEN: continue
        for h in ({}, {"X-Tellynest-Outside": "1"}, {"Authorization": "Bearer nope"}, {"Cookie": "mbp_session=s:abc"}):
            assert c.request(m, path, json={} if m == "POST" else None, headers=h).status_code == 401, (m, path, h)
        seen += 1
    assert seen > 50
    for odd in ("//api/library", "/api/library/", "/API/library", "/static/../api/library", "/static/..%2f..%2fmain.py", "/static/%2e%2e/main.py", "/hls/x/..%2f..%2fplayer.db"):
        r = c.get(odd); assert r.status_code in (401, 404), (odd, r.status_code)


def test_nobody_is_an_admin_from_outside(web):
    out = {"X-Tellynest-Outside": "1"}
    admin_only = [(m, p) for m, p in every_route() if p not in main.OPEN and p != "/api/logout" and (web.request(m, p, headers=out, json={} if m == "POST" else None).status_code == 403)]
    for m, p in (("GET", "/api/settings"), ("GET", "/api/people"), ("GET", "/api/dashboard"), ("GET", "/api/devices"), ("GET", "/api/settings/plex"), ("GET", "/api/settings/live"), ("GET", "/api/settings/network"), ("POST", "/api/backups"), ("POST", "/api/scan")):
        assert (m, p) in admin_only, p
    good = {"role": "viewer", "libs": ["tv"], "live": False, "streams": 1}
    assert web.post("/api/people/kid", json=good, headers=out).status_code == 403 and web.post("/api/people/kid/delete", json={}, headers=out).status_code == 403
    assert web.post("/api/invites", json={"libs": ["tv"], "live": False, "streams": 1}, headers=out).status_code == 403 and web.post("/api/settings", json={"previews": False}, headers=out).status_code == 403
    assert web.get("/api/backups/x", headers=out).status_code == 403 and web.post("/api/backups/upload", content=b"x", headers=out).status_code == 403
    assert web.get("/api/library", headers=out).json()["role"] == "viewer" and web.get("/api/library").json()["role"] == "admin"
    for p in ("/health",): assert web.get(p, headers=out).status_code == 404 and web.get(p).status_code == 200
    assert web.post("/api/tv/start", json={"name": "x"}, headers=out).status_code == 404
    assert web.get("/api/library", headers=out).json()["most"] == 1080 and web.get("/api/library").json()["most"] == 0


def test_guessing_passwords(env):
    import concurrent.futures as f
    with pytest.raises(ValueError, match="Wrong"): auth.verify("boss", "bad", "9.9.9.9")
    with f.ThreadPoolExecutor(30) as x:
        def go(_):
            try: auth.verify("boss", "bad", "8.8.8.8")
            except ValueError as e: return str(e)
        said = list(x.map(go, range(30)))
    assert sum("Wrong" in s for s in said) == 5 and sum("Too many" in s for s in said) == 25                                # all at once doesn't help
    for n in range(40):
        try: auth.verify("boss", "bad", f"10.0.{n}.1", True)
        except ValueError as e: last = str(e)
        assert n < 20 or "Too many" in last, (n, last)                                                                         # nor does a new address each time
    with pytest.raises(ValueError, match="Too many"): auth.verify("BOSS", "correct-horse", "7.7.7.7", True)
    assert auth.verify("boss", "correct-horse", "10.0.0.5") == "boss"                                                     # home still works
    t = auth.login("boss", "correct-horse", "10.0.0.5"); assert auth.session_user(t)["username"] == "boss"
    with db.conn() as c: rows = [r["token"] for r in c.execute("SELECT token FROM sessions")]
    assert t not in rows and all(r.startswith("s:") for r in rows) and all(auth.session_user(r) is None for r in rows)         # a copied database is no use
    auth.logout(t); assert auth.session_user(t) is None


def test_changing_film_on_the_same_device(env, monkeypatch):
    class Fake(media.Session):
        def __init__(self, user, device, live=False):
            self.id, self.user, self.device, self.live, self.began, self.shut = f"{user}{device}{len(made)}", user, device, live, len(made), False; made.append(self)
        def launch(self): pass
        def close(self): self.shut = True
    made = []; monkeypatch.setattr(media, "sessions", {}); ok = lambda all_: None
    tv, a = media.admit(Fake("joe", "tv"), ok, 2), media.admit(Fake("joe", "phone"), ok, 2)
    b = media.admit(Fake("joe", "phone"), ok, 2)                                                   # moved on to another film
    assert a.shut and not tv.shut and not b.shut and set(media.sessions) == {tv.id, b.id}
    with pytest.raises(media.Busy, match="your limit"): media.admit(Fake("joe", "laptop"), ok, 2)   # a third screen is still one too many
    with pytest.raises(media.Busy, match="your limit"): media.admit(Fake("joe", ""), ok, 2)
    assert set(media.sessions) == {tv.id, b.id} and not b.shut and not tv.shut
    with pytest.raises(media.Busy, match="no"): media.admit(Fake("joe", "phone"), lambda all_: "no", 2)
    assert b.id in media.sessions and not b.shut                                                  # nothing is stopped when it wouldn't help
    c = media.admit(Fake("joe", "phone"), ok, 5); assert not b.shut and len(media.sessions) == 3     # with room, two tabs are fine
    assert media.admit(Fake("ann", "phone"), ok, 1) and not b.shut and not c.shut


def test_own_picture(web):
    import base64
    pic = lambda b: base64.b64encode(b).decode(); k = person("kid", "correct-horse2"); jpg = b"\xff\xd8\xff\xe0" + b"x" * 900
    assert web.get("/api/library").json()["picture"] == "" and web.get("/api/account/picture").status_code == 404
    mark = web.post("/api/account/picture", json={"picture": pic(jpg)}).json()["picture"]; assert mark and web.get("/api/library").json()["picture"] == mark
    r = web.get("/api/account/picture"); assert r.content == jpg and r.headers["content-type"] == "image/jpeg" and r.headers["x-content-type-options"] == "nosniff"
    assert k.get("/api/account/picture").status_code == 404                                        # only your own
    for bad in (pic(b"<svg onload=x>"), pic(b"\x89PNG" + b"x" * 50), "not base64!", pic(b"\xff\xd8\xff" + b"x" * 45_100)): assert web.post("/api/account/picture", json={"picture": bad}).status_code == 400, bad[:20]
    assert web.post("/api/account/picture", json={"picture": "A" * 70_000}).status_code == 422
    assert web.get("/api/account/picture").content == jpg
    name = web.post("/api/backups", json={}).json()["name"]; web.post("/api/account/picture", json={"picture": ""})
    assert web.get("/api/account/picture").status_code == 404 and backup.path(name)
    assert "picture" not in web.get("/api/people").json()["people"][0]


def test_marking_from_continue_watching(web):
    ts = {t["kind"]: t["id"] for t in web.get("/api/library").json()["titles"]}; cont = lambda: {c["id"]: c for c in web.get("/api/library").json()["continue"]}
    item = lambda k, n=0: web.get(f"/api/title/{ts[k]}").json()["items"][n]; play = lambda k: web.post(f"/api/progress/{item(k)['files'][0]['id']}", json={"pos": 100, "dur": 1000})
    play("show"); play("film"); order = list(cont()); assert len(order) == 2
    assert web.post(f"/api/watched/{ts['film']}", json={"done": False, "keep": True}).status_code == 200
    f = cont()[ts["film"]]; assert (f["pos"], f["dur"]) == (0, 0) and list(cont()) == order and item("film")["pos"] == 0 and not item("film")["done"]      # still there, from the start
    s = cont()[ts["show"]]; web.post(f"/api/watched/{ts['show']}", json={"season": s["season"], "ep": s["ep"], "done": False, "keep": True})
    s = cont()[ts["show"]]; assert s["pos"] == 0 and s["ep"] in (1, 2)                                   # both halves of a double episode
    web.post(f"/api/watched/{ts['film']}", json={"done": True}); assert ts["film"] not in cont() and item("film")["done"]
    play("show"); s = cont()[ts["show"]]; web.post(f"/api/watched/{ts['show']}", json={"season": s["season"], "ep": s["ep"], "done": True}); assert cont()[ts["show"]]["ep"] == 3
    web.post(f"/api/watched/{ts['show']}", json={"season": 1, "ep": 3, "done": True}); assert ts["show"] not in cont()              # nothing left to watch
    play("film"); web.post(f"/api/watched/{ts['film']}", json={"done": False}); assert ts["film"] not in cont()                     # from the film's own page it's still forgotten


def test_marking_a_whole_show(web):
    ts = {t["kind"]: t["id"] for t in web.get("/api/library").json()["titles"]}; show = ts["show"]; cont = lambda c=web: {x["id"]: x for x in c.get("/api/library").json()["continue"]}
    items = lambda c=web: c.get(f"/api/title/{show}").json()["items"]; mark = lambda **kv: web.post(f"/api/watched/{show}", json=kv | {"whole": True}).status_code
    k = person("kid", "correct-horse2")
    web.post(f"/api/progress/{items()[0]['files'][0]['id']}", json={"pos": 100, "dur": 1000}); k.post(f"/api/progress/{items()[0]['files'][0]['id']}", json={"pos": 70, "dur": 1000})
    assert mark(done=True) == 200 and all(i["done"] for i in items()) and show not in cont()
    assert k.get(f"/api/title/{show}").json()["items"][0]["pos"] == 70 and show in cont(k)                  # nobody else's is touched
    with db.conn() as c:
        t = c.execute("SELECT * FROM files WHERE title_id=? AND ep=3", (show,)).fetchone()
        c.execute("INSERT INTO files(" + ",".join(x for x in t.keys() if x != "id") + ") VALUES(" + ",".join("?" * (len(t.keys()) - 1)) + ")", [{"ep": 4, "ep_end": 4, "path": t["path"] + "4"}.get(x, t[x]) for x in t.keys() if x != "id"])
    assert cont()[show]["ep"] == 4                                                                          # a new episode brings it back
    assert mark(done=False, keep=True) == 200; n = cont()[show]; assert (n["season"], n["ep"], n["pos"]) == (1, 1, 0) and not any(i["done"] for i in items())
    assert mark(done=True) == 200 and mark(done=False) == 200 and show not in cont() and not any(i["done"] for i in items())
    web.post("/api/people/kid", json={"role": "viewer", "libs": ["movies"], "live": False, "streams": 1}); assert k.post(f"/api/watched/{show}", json={"done": True, "whole": True}).status_code == 404
    assert web.post(f"/api/watched/{ts['film']}", json={"done": True, "whole": True}).status_code == 200 and web.get(f"/api/title/{ts['film']}").json()["items"][0]["done"]


def test_remove_from_continue_watching(web, monkeypatch):
    ts = {t["kind"]: t["id"] for t in web.get("/api/library").json()["titles"]}; cont = lambda c=web: {x["id"]: x for x in c.get("/api/library").json()["continue"]}
    fid = lambda k: web.get(f"/api/title/{ts[k]}").json()["items"][0]["files"][0]["id"]; k = person("kid", "correct-horse2")
    for x in ("film", "show"):
        for who in (web, k): who.post(f"/api/progress/{fid(x)}", json={"pos": 100, "dur": 1000})
        assert web.post(f"/api/continue/{ts[x]}/remove", json={}).status_code == 200 and ts[x] not in cont() and ts[x] in cont(k)
        assert web.get(f"/api/title/{ts[x]}").json()["items"][0]["pos"] == 100                          # the place is kept
    web.post(f"/api/watched/{ts['show']}", json={"season": 1, "ep": 3, "done": True}); real = time.time; monkeypatch.setattr(time, "time", lambda: real() + 5)
    web.post(f"/api/progress/{fid('film')}", json={"pos": 200, "dur": 1000}); assert cont()[ts["film"]]["pos"] == 200      # playing it brings it back
    assert web.post("/api/continue/9999/remove", json={}).status_code == 404 and main.TV_MAY.fullmatch(f"/api/continue/{ts['film']}/remove")


@pytest.fixture
def disc(env):
    os.makedirs(f"{db.DATA}/art/discover")
    open(f"{db.DATA}/art/discover/m1-p.jpg", "wb").write(b"\xff\xd8\xff pic")
    one = lambda k, kind, n, title, **kv: {"key": k, "kind": kind, "tmdb": n, "title": title, "year": 2026, "overview": "", "genres": [], "rating": 7.1, "cert": "",
                                          "trailer": "abc", "cast": [{"name": "A", "role": "B"}], "poster": f"{'m' if kind == 'film' else 't'}{n}-p.jpg"} | kv
    rows = [{"slug": "x", "name": "New in cinemas", "items": [one("film:tmdb:1", "film", 1, "Test Film"), one("film:tmdb:77", "film", 77, "Brand New")]},
            {"slug": "y", "name": "New series", "items": [one("show:tvdb:2", "show", 20, "Show", tvdb=2), one("show:tvdb:88", "show", 88, "New Show", tvdb=88)]}]
    json.dump({"made": 1, "rows": rows}, open(f"{db.DATA}/discover.json", "w"))
    return rows


def test_discover_cards(web, disc):
    d = web.get("/api/discover").json(); cards = {i["key"]: i for r in d["rows"] for i in r["items"]}
    assert d["may_request"] and [r["name"] for r in d["rows"]] == ["New in cinemas", "New series"]
    assert cards["film:tmdb:1"]["id"] and cards["show:tvdb:2"]["id"] and not cards["film:tmdb:77"]["id"]           # in the library or not
    assert cards["film:tmdb:77"]["poster"] == "/api/discover/art/m77-p.jpg" and "tmdb" not in cards["film:tmdb:77"]
    assert web.get("/api/discover/art/m1-p.jpg").content.startswith(b"\xff\xd8") and web.get("/api/discover/art/..%2Fplayer.db").status_code == 404
    assert web.get("/api/discover/art/x.jpg").status_code == 404
    k = person("kid", "correct-horse2"); web.post("/api/people/kid", json={"role": "viewer", "libs": ["movies"], "live": False, "streams": 1})
    kc = {i["key"]: i for r in k.get("/api/discover").json()["rows"] for i in r["items"]}
    assert kc["film:tmdb:1"]["id"] and not kc["show:tvdb:2"]["id"] and not k.get("/api/discover").json()["may_request"]   # only their own libraries


def test_discover_watchlist(web, disc):
    assert web.post("/api/discover/watchlist", json={"key": "film:tmdb:77", "on": True}).status_code == 200
    assert [t["title"] for t in web.get("/api/library").json()["watchlist_more"]] == ["Brand New"]
    assert web.get("/api/discover").json()["rows"][0]["items"][1]["saved"]
    assert web.post("/api/discover/watchlist", json={"key": "film:tmdb:1", "on": True}).status_code == 200 and web.get("/api/library").json()["watchlist"]   # in the library: a normal entry
    assert web.post("/api/discover/watchlist", json={"key": "film:tmdb:5", "on": True}).status_code == 404
    web.post("/api/discover/watchlist", json={"key": "film:tmdb:77", "on": False}); assert web.get("/api/library").json()["watchlist_more"] == []


def test_discover_requests(web, disc):
    from tellynest import discover
    k = person("kid", "correct-horse2")
    assert k.post("/api/discover/request", json={"key": "film:tmdb:77"}).status_code == 403
    assert web.post("/api/discover/request", json={"key": "film:tmdb:77"}, headers={"X-Tellynest-Outside": "1"}).status_code in (401, 403)   # never from outside
    assert web.post("/api/discover/request", json={"key": "film:tmdb:5"}).status_code == 404
    r = web.post("/api/discover/request", json={"key": "show:tvdb:88"}); assert r.status_code == 200 and r.json()["state"] == "queued"
    assert web.post("/api/discover/request", json={"key": "show:tvdb:88"}).json()["state"] == "queued"                     # asking twice is harmless
    assert discover.pending() == [{"key": "show:tvdb:88", "kind": "show", "tmdb": 88, "tvdb": 88, "title": "New Show", "state": "queued"}]
    discover.report([{"key": "show:tvdb:88", "state": "downloading"}, {"key": "show:tvdb:88", "state": "nonsense"}])
    c = {i["key"]: i for r in web.get("/api/discover").json()["rows"] for i in r["items"]}
    assert c["show:tvdb:88"]["request"]["state"] == "downloading" and "request" in c["film:tmdb:77"] and c["film:tmdb:77"]["request"] is None
    assert k.get("/api/discover").json()["rows"][1]["items"][1]["request"] is None                                    # viewers don't see requests
    discover.report([{"key": "show:tvdb:88", "state": "failed", "note": "Declined in Seerr"}]); assert discover.pending() == []
    assert web.post("/api/discover/request", json={"key": "show:tvdb:88"}).json()["state"] == "queued"                     # a failed one can be asked again
    tv, _, key = pair(web); h = {"Authorization": "Bearer " + key}
    assert tv.get("/api/discover", headers=h).status_code == 200 and tv.post("/api/discover/request", json={"key": "film:tmdb:77"}, headers=h).status_code == 403
    assert main.TV_MAY.fullmatch("/api/discover/art/m1-p.jpg") and main.TV_MAY.fullmatch("/api/discover/watchlist")


def test_season_cards(web):
    _, show = ids(web) if False else (None, {t["kind"]: t["id"] for t in web.get("/api/library").json()["titles"]}["show"])
    d = web.get(f"/api/title/{show}").json()
    assert [(s["season"], s["eps"], s["watched"]) for s in d["season_cards"]] == [(1, 2, 0)] and d["season_cards"][0]["poster"] == f"/api/art/{show}/poster"
    key = "show:tvdb:2"; os.makedirs(f"{db.DATA}/art", exist_ok=True); open(f"{db.DATA}/art/{library.art_name(key, 's1')}", "wb").write(b"\xff\xd8\xff x")
    web.post(f"/api/watched/{show}", json={"season": 1, "ep": 3, "done": True})
    s = web.get(f"/api/title/{show}").json()["season_cards"][0]
    assert s["poster"] == f"/api/art/{show}/s1" and s["watched"] == 1 and web.get(s["poster"]).content.startswith(b"\xff\xd8")
    assert web.get(f"/api/art/{show}/s1x").status_code == 404 and web.get(f"/api/art/{show}/../x").status_code == 404
    film = {t["kind"]: t["id"] for t in web.get("/api/library").json()["titles"]}["film"]; assert "season_cards" not in web.get(f"/api/title/{film}").json()


def test_calendar_and_next_episode(web, disc):
    import datetime as dt
    soon = (dt.datetime.utcnow() + dt.timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%SZ"); old = (dt.datetime.utcnow().replace(day=1) - dt.timedelta(days=4)).strftime("%Y-%m-%d %H:%M:%SZ")
    json.dump([["show:tvdb:2", 1, 3, "Old", old], ["show:tvdb:2", 2, 1, "Back", soon], ["show:tvdb:999", 1, 1, "Not ours", soon]], open(f"{db.DATA}/upcoming.json", "w"))
    day = (dt.date.today() + dt.timedelta(days=5)).isoformat()
    d = json.load(open(f"{db.DATA}/discover.json")); d["rows"].append({"slug": "soon-films", "name": "Coming to cinemas", "items": [d["rows"][0]["items"][1] | {"cinema": day}]})
    json.dump(d, open(f"{db.DATA}/discover.json", "w"))
    show = {t["kind"]: t["id"] for t in web.get("/api/library").json()["titles"]}["show"]
    assert web.get(f"/api/title/{show}").json()["next"] == {"season": 2, "ep": 1, "title": "Back", "at": soon}
    c = web.get("/api/calendar").json()["items"]
    assert [(x["kind"], x["title"]) for x in c] == [("episode", "Show"), ("film", "Brand New")] and c[0]["first"] and c[0]["when"].endswith("Z")
    assert c[1]["pick"]["key"] == "film:tmdb:77" and c[1]["when"] == day and main.TV_MAY.fullmatch("/api/calendar")
    k = person("kid", "correct-horse2"); web.post("/api/people/kid", json={"role": "viewer", "libs": ["movies"], "live": False, "streams": 1})
    assert [x["kind"] for x in k.get("/api/calendar").json()["items"]] == ["film"]                                   # only their own shows


def test_poster_badges(web):
    t = {x["kind"]: x for x in web.get("/api/library").json()["titles"]}
    assert t["film"]["dv"] == 0 and t["film"]["hdr"] == 0 and t["show"]["newest"] > 0 and t["film"]["added"] > 0
    with db.conn() as c:
        c.execute("UPDATE files SET label='WEBDL-2160p · DV HDR10 · EAC3 Atmos 5.1' WHERE title_id=?", (t["film"]["id"],))
        c.execute("UPDATE files SET label='DVDRip' WHERE title_id=?", (t["show"]["id"],))
    t = {x["kind"]: x for x in web.get("/api/library").json()["titles"]}
    assert (t["film"]["dv"], t["film"]["hdr"]) == (1, 1) and (t["show"]["dv"], t["show"]["hdr"]) == (0, 0)       # a DVD is not Dolby Vision


def test_side_menu_order(web):
    assert web.get("/api/library").json()["menu"] == {"order": list(main.MENU), "hidden": []}
    r = web.post("/api/account/menu", json={"order": ["live", "home", "live"], "hidden": ["home", "calendar"]}).json()
    assert r["order"][:2] == ["live", "home"] and len(r["order"]) == len(main.MENU) and r["hidden"] == ["calendar"]       # Home can't be hidden
    assert web.post("/api/account/menu", json={"order": ["nope"], "hidden": []}).status_code == 400
    k = person("kid", "correct-horse2"); assert k.get("/api/library").json()["menu"]["order"] == list(main.MENU)         # each person has their own
    assert web.post("/api/account/menu", json={"order": [], "hidden": []}).json()["order"] == list(main.MENU)


def test_own_poster(web):
    import base64
    film = {t["kind"]: t["id"] for t in web.get("/api/library").json()["titles"]}["film"]; pic = base64.b64encode(b"\xff\xd8\xff my poster").decode()
    k = person("kid", "correct-horse2")
    assert k.post(f"/api/art/{film}/poster", json={"picture": pic}).status_code == 403
    assert web.post(f"/api/art/{film}/poster", json={"picture": base64.b64encode(b"GIF89a").decode()}).status_code == 400
    assert web.post(f"/api/art/{film}/poster", json={"picture": pic}).status_code == 200
    t = [x for x in web.get("/api/library").json()["titles"] if x["id"] == film][0]
    assert "?v=" in t["poster"] and web.get(t["poster"]).content == b"\xff\xd8\xff my poster" and web.get(f"/api/title/{film}").json()["own_poster"]
    open(f"{db.DATA}/art/{library.art_name('film:tmdb:1', 'poster')}", "wb").write(b"\xff\xd8\xff copied")                       # the nightly copy doesn't win
    assert web.get(f"/api/art/{film}/poster").content == b"\xff\xd8\xff my poster"
    assert web.post(f"/api/art/{film}/poster", json={"picture": ""}).status_code == 200 and web.get(f"/api/art/{film}/poster").content == b"\xff\xd8\xff copied"
    assert "?v=" not in [x for x in web.get("/api/library").json()["titles"] if x["id"] == film][0]["poster"]


def test_scores(web):
    film = {t["kind"]: t["id"] for t in web.get("/api/library").json()["titles"]}["film"]
    assert web.get(f"/api/title/{film}").json()["scores"] == {}
    d = json.load(open(f"{db.DATA}/details.json")) if os.path.exists(f"{db.DATA}/details.json") else {}
    d["film:tmdb:1"] = {"cast": [], "directors": [], "reviews": [], "similar": [], "scores": {"imdb": 7.5, "rt": 52, "mc": 75, "tmdb": 77}}
    json.dump(d, open(f"{db.DATA}/details.json", "w")); library.load_details()
    assert web.get(f"/api/title/{film}").json()["scores"] == {"imdb": 7.5, "rt": 52, "mc": 75, "tmdb": 77}


def test_own_reviews(web):
    film = {t["kind"]: t["id"] for t in web.get("/api/library").json()["titles"]}["film"]
    assert web.get(f"/api/title/{film}").json()["own_reviews"] == []
    assert web.post(f"/api/title/{film}/review", json={"stars": 6, "text": ""}).status_code == 422
    assert web.post(f"/api/title/{film}/review", json={"stars": 4, "text": " Loved it "}).status_code == 200
    k = person("kid", "correct-horse2"); web.post("/api/people/kid", json={"role": "viewer", "libs": ["movies", "tv"], "live": False, "streams": 1})
    assert k.post(f"/api/title/{film}/review", json={"stars": 2}).status_code == 200
    r = k.get(f"/api/title/{film}").json()["own_reviews"]
    assert [(x["by"], x["stars"], x["mine"]) for x in r] == [("kid", 2, True), ("boss", 4, False)] and r[1]["text"] == "Loved it"
    assert k.post(f"/api/title/{film}/review", json={"stars": 0}).status_code == 200
    assert [x["by"] for x in web.get(f"/api/title/{film}").json()["own_reviews"]] == ["boss"]


def test_live_keeps_hdr_for_an_apple_tv(web, tuner):
    a = web.post("/api/live/7/play", json={"quality": "480", "hdr": True}).json(); assert a["url"].endswith("/index.m3u8") and a["range"] is None    # not known yet
    web.get(f"/api/live/{a['sid']}/sound")
    with db.conn() as c:
        assert c.execute("SELECT range, h FROM live_video WHERE channel=7").fetchone()[0] == ""                                   # the test channel is SDR
        c.execute("UPDATE live_video SET range='pq' WHERE channel=7")
    b = web.post("/api/live/7/play", json={"quality": "480", "replaces": a["sid"]}).json(); assert b["url"].endswith("/index.m3u8")   # a browser: no HDR
    c_ = web.post("/api/live/7/play", json={"quality": "480", "hdr": True, "replaces": b["sid"]}).json()
    assert c_["url"].endswith("/master.m3u8") and c_["range"] == "hdr10" and c_["fps"] > 0
    m = web.get(c_["url"]).text; assert "VIDEO-RANGE=PQ" in m and 'CODECS="hvc1.2.' in m and "index.m3u8" in m and "RESOLUTION=" in m, m
    assert "s00000.m4s" in web.get(c_["url"].replace("master", "index")).text
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries", "stream=codec_name,pix_fmt,color_transfer", "-of", "csv=p=0",
                        media.sessions[c_["sid"]].dir + "/index.m3u8"], capture_output=True, text=True).stdout
    assert "hevc,yuv420p10le" in r and "smpte2084" in r, r
    web.post(f"/api/stop/{c_['sid']}"); end = time.time() + 10
    while tuner["open"] and time.time() < end: time.sleep(.05)


def test_calendar_whole_month(web, disc):
    import datetime as dt
    first = dt.date.today().replace(day=1).isoformat(); later = (dt.date.today() + dt.timedelta(days=100)).isoformat()
    d = json.load(open(f"{db.DATA}/discover.json")); f = d["rows"][0]["items"][1]
    d["calendar"] = [f | {"when": first, "what": "cinema"}, f | {"when": later, "what": "home"}, f | {"when": "2001-01-01", "what": "cinema"}]
    json.dump(d, open(f"{db.DATA}/discover.json", "w"))
    c = [x for x in web.get("/api/calendar").json()["items"] if x["kind"] == "film"]
    assert [(x["when"], x["sub"]) for x in c] == [(first, "In cinemas"), (later, "To stream or buy")]          # from the 1st, not before
    other = f | {"key": "film:tmdb:4242", "title": "Only On The Calendar", "when": first, "what": "cinema"}
    d["calendar"].append(other); json.dump(d, open(f"{db.DATA}/discover.json", "w"))
    r = web.get("/api/discover").json(); assert [x["key"] for x in r["more"]] == ["film:tmdb:4242"]                 # its page can open
    assert web.post("/api/discover/watchlist", json={"key": "film:tmdb:4242", "on": True}).status_code == 200


def test_episode_pictures(web):
    show = {t["kind"]: t["id"] for t in web.get("/api/library").json()["titles"]}["show"]
    items = web.get(f"/api/title/{show}").json()["items"]; s, e = items[0]["season"], items[0]["ep"]
    assert "still" not in items[0]
    os.makedirs(f"{db.DATA}/art", exist_ok=True)
    open(f"{db.DATA}/art/{library.art_name('show:tvdb:2', f'e{s}x{e}')}", "wb").write(b"\xff\xd8\xff a picture")
    items = web.get(f"/api/title/{show}").json()["items"]
    assert items[0]["still"] == f"/api/art/{show}/e{s}x{e}" and web.get(items[0]["still"]).content == b"\xff\xd8\xff a picture"
    assert web.get(f"/api/art/{show}/e1x2x3").status_code == 404


def test_sports_library(web):
    lg = f"{library.MEDIA}/sports/FIFA World Cup/Season 2026"; os.makedirs(f"{lg}/Plex Versions")
    open(f"{lg}/FIFA World Cup - S2026E08 - Mexico vs England - WEBDL-1080p.mkv", "w").write("x")
    open(f"{lg}/Plex Versions/FIFA World Cup - S2026E08 - Mexico vs England - copy.mkv", "w").write("x")      # Plex's copy: not shown
    library.scan(); assert not library.state["error"], library.state
    t = [x for x in web.get("/api/library").json()["titles"] if x["title"] == "FIFA World Cup"]
    assert len(t) == 1 and t[0]["sport"] == 1 and t[0]["kind"] == "show"
    assert [x["sport"] for x in web.get("/api/library").json()["titles"] if x["title"] == "Show"] == [0]
    d = web.get(f"/api/title/{t[0]['id']}").json(); assert [(i["season"], i["ep"], len(i["files"])) for i in d["items"]] == [(2026, 8, 1)]
    assert "sports" in web.get("/api/library").json()["menu"]["order"]
    k = person("kid", "correct-horse2"); assert not [x for x in k.get("/api/library").json()["titles"] if x["title"] == "FIFA World Cup"]      # only once shared
