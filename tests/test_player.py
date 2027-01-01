import json, os, subprocess, threading, time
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
    json.dump({"key": "1", "photos": True}, open(f"{db.DATA}/sportsdb.json", "w"))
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
    assert tv.get("/api/sports/calendar").status_code == 200 and main.TV_MAY.fullmatch("/api/sports/where")                      # 0.61.4: the TV shows these two, but follows nothing itself
    for u in ("/api/sports/mine", "/api/sports/off", "/api/settings/sportsdb"): assert tv.post(u, json={}).status_code == 403, u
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
            c.execute("INSERT INTO live_prog(channel, start, stop, title, sub, descr) VALUES(?,?,?,?,?,'')", (ch, n + a, n + a + 1800, title, sub))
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
    with db.conn() as c: c.execute("INSERT INTO live_prog(channel, start, stop, title, sub, descr) VALUES(7,?,?,'Soap','Ep 1','')", (n + 5000, n + 6000))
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
    with db.conn() as c: c.execute("UPDATE titles SET collection='Shared', cert='18' WHERE title='Test Film'")
    os.makedirs(f"{db.DATA}/art", exist_ok=True); open(f"{db.DATA}/art/{library.set_art('Shared')}", "w").write("x"); pic = lambda w: w.get("/api/boxset", params={"name": "Shared"}).status_code
    assert (pic(web), pic(k), pic(TestClient(main.app))) == (200, 200, 401)                                    # its picture too
    web.post("/api/people/kid", json={"role": "viewer", "libs": ["tv"], "live": False, "streams": 1}); assert pic(k) == 404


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
    d = d.json(); assert d["people"] == 2 and sum(l["titles"] for l in d["libs"]) == 2 and d["watching"] == [] and d["free"] > 0 and d["disk"] >= d["free"] and d["next"] is None


def test_devices(web):
    k = TestClient(main.app, headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 26_0 like Mac OS X) AppleWebKit/605 (KHTML, like Gecko) Version/26.0 Mobile/15E Safari/604.1"}); k.post("/api/login", json={"username": "kid", "password": "correct-horse2"})
    l = web.get("/api/devices"); assert all(x not in l.text for x in (web.cookies[auth.COOKIE], k.cookies[auth.COOKIE])); l = l.json()
    mine, kid = next(d for d in l if d["this"]), next(d for d in l if d["user"] == "kid"); assert kid["name"] == "Safari on iPhone" and mine["user"] == "boss"
    # 0.70.1: Connected Devices: a name of your own, where it was used, and what it played
    assert "mark" not in kid and kid["playing"] is None and not kid["outside"] and k.post(f"/api/devices/{kid['id']}/name", json={"name": "x"}).status_code == 403
    assert web.post(f"/api/devices/{kid['id']}/name", json={"name": "x" * 41}).status_code == 400 and web.post("/api/devices/99999/name", json={"name": "x"}).status_code == 400
    look = lambda: next(d for d in web.get("/api/devices").json() if d["id"] == kid["id"])
    assert web.post(f"/api/devices/{kid['id']}/name", json={"name": " Kid's phone\n"}).status_code == 200 and look()["name"] == "Kid's phone" and look()["kind"] == "Safari on iPhone"
    assert k.get("/api/account/devices").json()[0]["name"] == "Kid's phone"
    fid = next(web.get(f"/api/title/{t['id']}").json()["items"][0]["files"][0]["id"] for t in web.get("/api/library").json()["titles"] if t["kind"] == "film")
    r = k.post(f"/api/play/{fid}", json={}); assert r.status_code == 200 and look()["playing"] and look()["watched"] == look()["playing"]
    k.post(f"/api/progress/{fid}", json={"pos": 7, "dur": 60, "sid": r.json()["sid"]})
    w = web.get("/api/dashboard").json()["watching"]; assert len(w) == 1 and w[0]["device"] == "Kid's phone" and w[0]["who"] == "kid" and w[0]["pos"] == 7 and w[0]["dur"] > 0 and w[0]["title_id"] and not w[0]["outside"] and w[0]["rate"] > 0, w
    k.post(f"/api/stop/{r.json()['sid']}"); assert look()["playing"] is None and look()["watched"]
    k.get("/api/library", headers={"x-tellynest-outside": "1"}); assert look()["outside"]
    k.get("/api/library"); assert not look()["outside"]
    assert web.post(f"/api/devices/{kid['id']}/name", json={"name": ""}).status_code == 200 and look()["name"] == "Safari on iPhone"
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
    # the invite's Plex user stays linked, so the nightly sync keeps following it
    with db.conn() as x: assert x.execute("SELECT plex FROM users WHERE username='pal'").fetchone()[0] == 3
    # people bring over their own linked history, and only that
    x = kid.get("/api/account/plex").json(); assert x["linked"] is None and x["ready"] and "pick" not in x and not x["owner"]           # the list of Plex users is for admins
    bell = lambda who: [n["text"] for n in who.get("/api/notices").json()["items"] if "Plex" in n["text"]]
    for on, n in ((True, 1), (True, 1), (False, 0), (True, 1)):                     # asking twice is one message, and cancelling takes it back
        assert kid.post("/api/account/plex", json={"what": "ask", "on": on}).status_code == 200 and len(bell(web)) == n and bool(kid.get("/api/account/plex").json()["asked"]) == on
    assert next(l for l in web.get("/api/settings/plex").json()["links"] if l["username"] == "kid")["asked"] and web.post("/api/account/plex", json={"what": "ask"}).status_code == 400
    assert kid.post("/api/account/plex", json={"what": "nightly", "on": False}).status_code == 400 and kid.post("/api/account/plex", json={"what": "x"}).status_code == 400
    x = web.get("/api/account/plex").json(); assert x["owner"] and [y["name"] for y in x["pick"]] == ["me", "Pal"]
    assert kid.post("/api/account/plex").status_code == 400
    assert kid.post("/api/account/plex", json={"plex_user": 1}).status_code == 400            # can't choose someone else's
    assert web.post("/api/settings/plex/link", json={"username": "kid", "plex_user": 3}).json()["added"] >= 1
    assert bell(web) == [] and len(bell(kid)) == 1 and not kid.get("/api/account/plex").json()["asked"]
    # they decide about the nightly one
    assert kid.post("/api/account/plex", json={"what": "nightly", "on": False}).status_code == 200 and not kid.get("/api/account/plex").json()["nightly"] and "kid" not in plex.sync_all()
    assert kid.post("/api/account/plex", json={"what": "nightly", "on": True}).status_code == 200 and "kid" in plex.sync_all()
    made = len(backup.listing())
    assert kid.get("/api/account/plex").json()["linked"] == "Pal" and kid.post("/api/account/plex").json() == {"added": 0}
    assert len(backup.listing()) == made            # people's own button never makes a backup (it would push real ones out)
    assert kid.post("/api/settings/plex/link", json={"username": "kid", "plex_user": 1}).status_code == 403
    # newer wins both ways: finished in Plex after starting here → watched; started here after Plex → left alone
    with db.conn() as x:
        x.execute("UPDATE progress SET done=0, pos=10, updated=? WHERE username='boss' AND key='show:tvdb:2' AND ep=1", (now - 5000,))
        x.execute("UPDATE progress SET done=0, pos=99, updated=? WHERE username='boss' AND key='show:tvdb:2' AND ep=2", (now,))
    web.post("/api/settings/plex/link", json={"username": "boss", "plex_user": 1})
    with db.conn() as x: got = {r["ep"]: (r["pos"], r["done"]) for r in x.execute("SELECT * FROM progress WHERE username='boss' AND key='show:tvdb:2'")}
    assert got[1] == (0, 1) and got[2] == (99, 0)
    # a profile can follow its own Plex user, and the nightly sync does everyone linked with one read of Plex
    kids = web.post("/api/profiles", json={"display": "Kids", "maxage": 18}).json()["name"]
    assert web.post("/api/settings/plex/link", json={"username": kids, "plex_user": 3}).status_code == 200
    links = {l["username"]: l for l in web.get("/api/settings/plex").json()["links"]}; assert links[kids]["plex"] == 3 and links[kids]["label"] == "boss › Kids"
    r = web.post("/api/settings/plex/sync").json(); assert r["people"] == 4
    # marked unwatched here (the row is removed): old Plex history doesn't bring it back at night, or with the own button
    ts, film = ids(web); web.post(f"/api/watched/{ts}", json={"done": False})
    with db.conn() as x: x.execute("DELETE FROM progress WHERE username='boss' AND key='show:tvdb:2'")
    plex.sync_all(); kid.post("/api/account/plex")
    with db.conn() as x: assert not x.execute("SELECT COUNT(*) FROM progress WHERE username='boss' AND key='show:tvdb:2'").fetchone()[0]
    # ...but something watched in Plex after the last catch-up does come over
    with db.conn() as x: x.execute("UPDATE users SET plex_at=? WHERE username='boss'", (now - 1000,))
    plex.sync_all()
    with db.conn() as x: assert x.execute("SELECT COUNT(*) FROM progress WHERE username='boss' AND key='show:tvdb:2'").fetchone()[0] == 2
    # links survive a backup and restore
    bk = backup.make(); assert web.post(f"/api/backups/{bk}/restore").status_code == 200
    with db.conn() as x: assert x.execute("SELECT plex FROM users WHERE username=?", (kids,)).fetchone()[0] == 3
    assert web.post("/api/settings/plex/link", json={"username": kids, "plex_user": None}).json() == {"added": 0}
    with db.conn() as x: assert x.execute("SELECT plex FROM users WHERE username=?", (kids,)).fetchone()[0] is None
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
        if path.startswith("/cast/"):           # a Chromecast has no account: the key in the address is checked instead
            assert c.request(m, path).status_code == 404, path; continue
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
        outside = False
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
    open(f"{db.DATA}/host-jobs", "w").close()          # a server with its own jobs and Seerr (0.76)
    d = web.get("/api/discover").json(); cards = {i["key"]: i for r in d["rows"] for i in r["items"]}
    assert d["may_request"] and [r["name"] for r in d["rows"]] == ["New in cinemas", "New series"]
    was = json.load(open(f"{db.DATA}/discover.json")); json.dump(was | {"rows": [{"slug": "home", "name": "New to stream or buy", "items": []}]}, open(f"{db.DATA}/discover.json", "w"))
    assert [r["name"] for r in web.get("/api/discover").json()["rows"]] == ["Latest releases"]                         # plainer name for the nightly list
    json.dump(was, open(f"{db.DATA}/discover.json", "w"))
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
    open(f"{db.DATA}/host-jobs", "w").close()                                                                            # Seerr's way is for a server with its own jobs (0.76)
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
    m = web.get("/api/library").json()["menu"]; assert {"order": m["order"], "hidden": m["hidden"]} == {"order": list(main.MENU), "hidden": ["night"]}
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


def test_cast_links_work_without_login_only_with_the_key(web, monkeypatch):
    import threading
    monkeypatch.setattr(main, "CAST_URL", "https://watch.example")
    f = web.get("/api/title/1").json()["items"][0]["files"][0]["id"]
    d = web.post(f"/api/play/{f}", json={"start": 20, "cast": True, "hevc": True, "hdr": True, "surround": True}).json()
    c = d["cast"]; assert c["url"].startswith(f"https://watch.example/cast/{d['sid']}/") and c["url"].endswith("/index.m3u8") and d["sound"] == "Stereo"
    path = c["url"][len("https://watch.example"):]
    anon = TestClient(main.app)                 # the Chromecast: no cookie, no key header, a Google page as the origin
    r = anon.get(path, headers={"Origin": "https://www.gstatic.com"})
    assert r.status_code == 200 and "#EXTM3U" in r.text and r.headers["access-control-allow-origin"] == "*"
    assert anon.get(path.replace("index.m3u8", "init.mp4")).content[4:8] == b"ftyp"
    assert anon.options(path, headers={"Origin": "https://www.gstatic.com", "Access-Control-Request-Method": "GET"}).status_code == 204
    wrong = path.split("/"); wrong[3] = "x" * len(wrong[3])
    assert anon.get("/".join(wrong)).status_code == 404 and anon.get(path.replace("index.m3u8", "log")).status_code == 404
    assert anon.get(f"/hls/{d['sid']}/index.m3u8").status_code == 401          # the normal address still needs the account
    vtt = anon.get(c["subs"][len("https://watch.example"):] + f"f0.vtt?offset={d['offset']}")
    assert vtt.status_code == 200 and "<i>Hello</i>" in vtt.text and vtt.headers["access-control-allow-origin"] == "*"
    assert c["poster"] is None and anon.get(path.replace("index.m3u8", "poster.jpg")).status_code == 404       # no poster in the test library
    assert "https://www.gstatic.com" in web.get("/").headers["content-security-policy"]
    # paused on the TV: kept for 10 minutes, not one
    media.sessions[d["sid"]].touched -= 61
    ev = threading.Event(); t = threading.Thread(target=media.tend_forever, args=(ev,)); t.start(); time.sleep(1.6); ev.set(); t.join()
    assert d["sid"] in media.sessions
    web.post(f"/api/stop/{d['sid']}")
    assert anon.get(path).status_code == 404                # stopping the video ends the link
    assert web.post(f"/api/play/{f}", json={}).json()["cast"] is None


def test_airplay_link_is_the_same_stream_and_only_a_tv_keeps_it_longer(web, monkeypatch):
    import threading
    monkeypatch.setattr(main, "CAST_URL", "https://watch.example"); monkeypatch.setattr(main, "CAST_SRC", " https://watch.example")
    f = web.get("/api/title/1").json()["items"][0]["files"][0]["id"]
    d = web.post(f"/api/play/{f}", json={"airplay": True}).json()
    assert d["cast"] is None and d["airplay"].startswith(f"https://watch.example/cast/{d['sid']}/") and d["airplay"].endswith("/index.m3u8")
    assert len(media.sessions) == 1 and d["mode"] == "copy"            # no second stream: the page and the TV share one
    assert "media-src 'self' blob: https://watch.example;" in web.get("/").headers["content-security-policy"]
    s = media.sessions[d["sid"]]; s.touched -= 61                     # nobody fetched it with the key: a normal idle stop
    ev = threading.Event(); t = threading.Thread(target=media.tend_forever, args=(ev,)); t.start(); time.sleep(1.6); ev.set(); t.join()
    assert not media.sessions
    d = web.post(f"/api/play/{f}", json={"airplay": True}).json()
    anon = TestClient(main.app); assert "#EXTM3U" in anon.get(d["airplay"][len("https://watch.example"):]).text
    assert media.sessions[d["sid"]].remote
    assert web.post(f"/api/play/{f}", json={}).json()["airplay"] is None


def test_live_airplay_link(web, tuner, monkeypatch):
    monkeypatch.setattr(main, "CAST_URL", "https://watch.example")
    a = web.post("/api/live/7/play", json={"quality": "480", "airplay": True}).json()
    assert a["airplay"].startswith(f"https://watch.example/cast/{a['sid']}/") and a["airplay"].endswith("/index.m3u8")
    anon = TestClient(main.app); end = time.time() + 15
    while time.time() < end and "s00000.m4s" not in (r := anon.get(a["airplay"][len("https://watch.example"):])).text: time.sleep(.3)
    assert r.status_code == 200 and "s00000.m4s" in r.text
    assert web.post("/api/live/8/play", json={"replaces": a["sid"]}).json()["airplay"] is None


def test_age_ratings():
    assert [auth.cert_age(x) for x in ("U", "pg", "12A", "PG-13", "TV-14", "15", "R", "TV-MA", "NC-17", "", "NR", "weird")] == [0, 8, 12, 12, 12, 15, 18, 18, 18, None, None, 18]
    assert auth.age_ok("PG", 8, False) and not auth.age_ok("12A", 8, False) and not auth.age_ok("", 8, False) and auth.age_ok("", 8, True) and auth.age_ok("18", None, False)


def test_kids_profile_with_pin(web):
    with db.conn() as c:
        c.execute("UPDATE titles SET cert='18' WHERE kind='film'"); c.execute("UPDATE titles SET cert='PG' WHERE kind='show'")
    film, show = next((t["id"], t["kind"]) for t in web.get("/api/library").json()["titles"] if t["kind"] == "film")[0], \
        next(t["id"] for t in web.get("/api/library").json()["titles"] if t["kind"] == "show")
    fid = web.get(f"/api/title/{film}").json()["items"][0]["files"][0]["id"]
    assert web.get("/api/library").json()["profile"] == {"name": "boss", "limit": None, "main": True, "others": 0}
    assert web.post("/api/profiles", json={"display": "Kids", "maxage": 8, "pin": "12"}).status_code == 400          # a PIN is 4 numbers
    name = web.post("/api/profiles", json={"display": "Kids", "maxage": 8}).json()["name"]; assert name == "boss~kids"
    assert web.post("/api/profiles", json={"display": "kids", "maxage": 8}).status_code == 400                       # same name
    assert web.post("/api/profiles/boss", json={"pin": "4321"}).status_code == 200                                   # the grown-up's own PIN
    p = web.get("/api/profiles").json()["profiles"]; assert [(x["display"], x["main"], x["pin"], x["maxage"]) for x in p] == [("boss", True, True, None), ("Kids", False, False, 8)]
    assert web.post("/api/login", json={"username": name, "password": "x" * 12}).status_code == 401                   # a profile never signs in by itself
    assert name not in [x["username"] for x in auth.people()] and auth.people()[0]["profiles"] == ["Kids"]
    # on the kids' profile
    assert web.post("/api/profiles/switch", json={"name": name}).json()["name"] == "Kids"
    lib = web.get("/api/library").json()
    assert [t["kind"] for t in lib["titles"]] == ["show"] and lib["profile"]["limit"] == 8 and not lib["profile"]["main"] and lib["role"] == "viewer"
    assert not lib["live"] and not lib["record"]
    assert web.get(f"/api/title/{film}").status_code == 404 and web.post(f"/api/play/{fid}", json={}).status_code == 404
    assert web.get(f"/api/art/{film}/poster").status_code == 404 and web.post(f"/api/watchlist/{film}", json={"on": True}).status_code == 404
    assert web.get(f"/api/title/{show}").status_code == 200
    for m, path in (("GET", "/api/discover"), ("GET", "/api/calendar"), ("GET", "/api/settings"), ("GET", "/api/people"), ("POST", "/api/profiles")):
        assert web.request(m, path, json={"display": "X"} if m == "POST" else None).status_code == 403, path
    assert web.post("/api/account/password", json={"current": "correct-horse", "new": "another-horse-1"}).status_code == 403
    assert web.post("/api/profiles/boss", json={"pin": ""}).status_code == 403                                      # can't take the PIN off from here
    # back to the grown-up: needs the PIN, and guessing locks it
    assert web.post("/api/profiles/switch", json={"name": "boss"}).status_code == 400
    for _ in range(4): assert web.post("/api/profiles/switch", json={"name": "boss", "pin": "0000"}).status_code == 400
    r = web.post("/api/profiles/switch", json={"name": "boss", "pin": "4321"}); assert r.status_code == 400 and "Wait" in r.json()["detail"]
    with db.conn() as c: c.execute("DELETE FROM login_fail")
    assert web.post("/api/profiles/switch", json={"name": "boss", "pin": "4321"}).status_code == 200
    assert web.get(f"/api/title/{film}").status_code == 200
    # history is each profile's own
    web.post(f"/api/progress/{fid}", json={"pos": 40, "dur": 60})
    with db.conn() as c: assert c.execute("SELECT username FROM progress").fetchall()[0][0] == "boss"
    # another account can't use this account's profiles
    k = person("kid", "correct-horse2"); assert k.post("/api/profiles/switch", json={"name": name}).status_code == 400
    # changing the account's password signs out devices that are on its profiles too
    kidsdev = person("boss", "correct-horse"); kidsdev.post("/api/profiles/switch", json={"name": name})
    assert web.post("/api/account/password", json={"current": "correct-horse", "new": "another-horse-1"}).status_code == 200
    assert kidsdev.get("/api/library").status_code == 401
    # removing the profile signs its devices out instead of moving them up to the grown-up
    d2 = person("boss", "another-horse-1"); d2.post("/api/profiles/switch", json={"name": name})
    assert web.post(f"/api/profiles/{name}/delete").status_code == 200 and d2.get("/api/library").status_code == 401
    assert web.post("/api/profiles/boss/delete").status_code == 400


def test_profiles_go_with_the_account_and_survive_a_backup(web):
    name = web.post("/api/profiles", json={"display": "Teen", "maxage": 15, "live": True, "pin": "1111"}).json()["name"]
    k = person("kid", "correct-horse2"); k.post("/api/profiles", json={"display": "Little", "maxage": 0})
    bk = web.post("/api/backups").json()["name"]
    b = backup.read(open(backup.path(bk), "rb").read())
    assert {u["username"] for u in b["users"]} >= {name, "kid~little"}
    web.post(f"/api/profiles/{name}/delete")
    assert web.post(f"/api/backups/{bk}/restore").status_code == 200
    assert [x["display"] for x in web.get("/api/profiles").json()["profiles"]] == ["boss", "Teen"]
    web.post("/api/profiles/switch", json={"name": name, "pin": "1111"}); lib = web.get("/api/library").json(); assert lib["profile"]["limit"] == 15
    web.post("/api/profiles/switch", json={"name": "boss"})
    assert web.post("/api/people/kid/delete").status_code == 200
    with db.conn() as c: assert not c.execute("SELECT 1 FROM users WHERE username LIKE 'kid%'").fetchone()



def test_audio_settings_and_own_devices(web, tuner):
    f = web.get("/api/title/1").json()["items"][0]["files"][0]["id"]
    assert web.post("/api/settings", json={"audio": {"surround": True, "lang": "xxx"}}).status_code == 400
    assert web.post("/api/settings", json={"audio": {"surround": False, "lang": "fre", "subs": "always", "sublang": "eng"}}).status_code == 200
    with db.conn() as c: c.execute("UPDATE files SET probe=NULL")
    d = web.post(f"/api/play/{f}", json={"surround": True}).json(); assert d["sound"] == "Stereo"            # surround off: stereo even when asked
    web.post(f"/api/stop/{d['sid']}")
    tok = web.post("/api/invites", json={"note": "N", "libs": ["movies"], "live": False, "streams": 1}).json()["token"]
    TestClient(main.app).post("/api/invite/accept", json={"token": tok, "username": "newbie", "password": "long-enough-1"})
    with db.conn() as c: assert tuple(c.execute("SELECT audio, subs, sublang FROM users WHERE username='newbie'").fetchone()) == ("fre", "always", "eng")
    # your own devices: this account's (on any of its profiles), not other people's
    other = person("boss", "correct-horse"); kidsdev = person("boss", "correct-horse")
    k = web.post("/api/profiles", json={"display": "Kids", "maxage": 8}).json()["name"]; kidsdev.post("/api/profiles/switch", json={"name": k})
    kid = person("kid", "correct-horse2")
    mine = web.get("/api/account/devices").json(); assert len(mine) == 3 and mine[0]["this"] and {m["profile"] for m in mine} == {"boss", "Kids"}
    theirs = kid.get("/api/account/devices").json(); assert len(theirs) == 1
    assert web.post(f"/api/account/devices/{theirs[0]['id']}/remove").status_code == 400 and kid.get("/api/library").status_code == 200
    assert kidsdev.get("/api/account/devices").status_code == 403                  # not from a kids' profile
    gone = next(m for m in mine if m["profile"] == "Kids"); assert web.post(f"/api/account/devices/{gone['id']}/remove").status_code == 200
    assert kidsdev.get("/api/library").status_code == 401 and other.get("/api/library").status_code == 200



def test_my_profile(web):
    ts, fid = ids(web); film, show = ts["film"], ts["show"]
    d = web.get("/api/me").json(); assert d["history"] == [] and d["stats"]["films"] == 0 and d["since"] > 0
    web.post(f"/api/progress/{fid}", json={"pos": 5, "dur": 600})                    # just a peek: not history
    assert web.get("/api/me").json()["history"] == []
    web.post(f"/api/watched/{show}", json={"season": 1, "ep": 1, "done": True})
    web.post(f"/api/progress/{fid}", json={"pos": 300, "dur": 600})
    web.post(f"/api/title/{show}/review", json={"stars": 4, "text": "Good"})
    d = web.get("/api/me").json(); h = d["history"]
    assert [(x["id"], x["done"]) for x in h] == [(film, False), (show, True)] and h[1]["season"] == 1 and h[1]["ep"] == 1
    assert d["stats"]["episodes"] == 1 and d["stats"]["films"] == 0 and d["reviews"][0]["stars"] == 4 and d["reviews"][0]["text"] == "Good"
    web.post(f"/api/watched/{film}", json={"done": True}); assert web.get("/api/me").json()["stats"]["films"] == 1
    # removing from history
    web.post(f"/api/watched/{show}", json={"season": 1, "ep": 1, "done": False}); assert [x["id"] for x in web.get("/api/me").json()["history"]] == [film]
    # a kids' profile has its own, and never sees titles above its age
    k = web.post("/api/profiles", json={"display": "Kids", "maxage": 0}).json()["name"]
    with db.conn() as c: c.execute("UPDATE titles SET cert='18' WHERE id=?", (film,)); c.execute("INSERT OR REPLACE INTO progress VALUES(?, (SELECT key FROM titles WHERE id=?), 0, 0, 0, 1, 1, 5)", (k, film))
    web.post("/api/profiles/switch", json={"name": k}); d = web.get("/api/me").json()
    assert d["history"] == [] and d["reviews"] == []


def test_title_logo(web):
    ts, fid = ids(web); film = ts["film"]
    assert web.get(f"/api/title/{film}").json()["logo"] is None and web.get(f"/api/art/{film}/logo").status_code == 404
    with db.conn() as c: key = c.execute("SELECT key FROM titles WHERE id=?", (film,)).fetchone()[0]
    os.makedirs(os.path.join(db.DATA, "art"), exist_ok=True)
    open(os.path.join(db.DATA, "art", library.art_name(key, "logo")[:-4] + ".png"), "wb").write(b"\x89PNG\r\n\x1a\n")
    assert web.get(f"/api/title/{film}").json()["logo"] == f"/api/art/{film}/logo"
    r = web.get(f"/api/art/{film}/logo"); assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert TestClient(main.app).get(f"/api/art/{film}/logo").status_code == 401


def test_home_rows_and_because(web):
    m = web.get("/api/library").json()["menu"]; assert m["rows"]["order"][0] == "banner" and m["rows"]["hidden"] == []
    r = web.post("/api/account/home", json={"order": ["continue", "banner"], "hidden": ["soon"]}).json()
    assert r["rows"]["order"][:5] == ["continue", "recent", "season", "night", "banner"] and len(r["rows"]["order"]) == len(main.ROWS) and r["rows"]["hidden"] == ["soon"]
    assert r["order"][0] == "home"                                              # the side menu is left as it was
    web.post("/api/account/menu", json={"order": ["films", "home"], "hidden": []})
    assert web.get("/api/library").json()["menu"]["rows"]["hidden"] == ["soon"]    # and the other way round
    assert web.post("/api/account/home", json={"order": ["nope"], "hidden": []}).status_code == 400
    # because you watched: titles like the last one finished, not already seen
    ts, fid = ids(web); film, show = ts["film"], ts["show"]
    assert web.get("/api/home/because").json() == []
    with db.conn() as c:
        fk, sk = (c.execute("SELECT key FROM titles WHERE id=?", (i,)).fetchone()[0] for i in (film, show))
        c.execute("INSERT OR REPLACE INTO details(key, directors, reviews, similar) VALUES(?, '[]', '[]', ?)", (fk, json.dumps([sk] * 4)))
    web.post(f"/api/watched/{film}", json={"done": True})
    assert web.get("/api/home/because").json() == []                        # needs at least 4 different titles
    with db.conn() as c:
        for n in range(4):
            c.execute("INSERT INTO titles(key, kind, title) VALUES(?, 'film', ?)", (f"film:tmdb:{900 + n}", f"Like {n}"))
            tid = c.execute("SELECT id FROM titles WHERE key=?", (f"film:tmdb:{900 + n}",)).fetchone()[0]
            c.execute("INSERT INTO files(title_id, root, path, size, mtime) VALUES(?, 'movies', ?, 1, 1)", (tid, f"/media/movies/like{n}.mkv"))
        c.execute("UPDATE details SET similar=? WHERE key=?", (json.dumps([f"film:tmdb:{900 + n}" for n in range(4)]), fk))
    b = web.get("/api/home/because").json(); assert len(b) == 1 and b[0]["id"] == film and len(b[0]["items"]) == 4


def test_activity_and_health(web):
    from types import SimpleNamespace as NS
    ts, fid = ids(web); show = ts["show"]
    req, s = NS(state=NS(user="boss", token="nobody")), NS(mode="copy", height=1080)
    main._played(req, "A film", ts["film"], None, None, False, s)
    main._played(req, "A film", ts["film"], None, None, False, NS(mode="hevc", height=720))     # a seek: the same sitting
    main._played(req, "BBC One", None, None, 1, True, s)
    d = web.get("/api/settings/activity").json()
    assert [p["what"] for p in d["plays"]] == ["BBC One", "A film"] and d["plays"][1]["height"] == 720 and d["plays"][1]["device"] == "A browser"
    assert d["people"][0]["who"] == "boss" and d["people"][0]["plays"] == 2 and d["people"][0]["live"] == 1
    k = person("kid", "correct-horse2")
    assert k.get("/api/settings/activity").status_code == 403 and k.get("/api/settings/health").status_code == 403
    h = web.get("/api/settings/health").json()
    assert set(h) == {"gaps", "dupes", "nopic"} and all(g["missing"] and g["id"] for g in h["gaps"])


def test_own_lists(web):
    ts, fid = ids(web); film, show = ts["film"], ts["show"]
    d = web.post("/api/lists", json={"name": "  Christmas   films ", "add": film}).json()
    lid = d["id"]; assert d["lists"] == [{"id": lid, "name": "Christmas films", "items": [film]}]
    assert web.post(f"/api/lists/{lid}", json={"add": show}).json()["lists"][0]["items"] == [show, film]
    assert web.post(f"/api/lists/{lid}", json={"add": show}).json()["lists"][0]["items"] == [show, film]          # once only
    assert web.post(f"/api/lists/{lid}", json={"order": [film, show]}).json()["lists"][0]["items"] == [film, show]
    assert web.post(f"/api/lists/{lid}", json={"drop": film, "name": "Xmas"}).json()["lists"] == [{"id": lid, "name": "Xmas", "items": [show]}]
    assert web.get("/api/library").json()["lists"][0]["name"] == "Xmas"
    k = person("kid", "correct-horse2")                         # someone else's list can't be seen or changed
    assert k.get("/api/lists").json() == [] and k.post(f"/api/lists/{lid}", json={"add": film}).status_code == 404
    assert web.post("/api/lists", json={"name": "   "}).status_code == 400
    assert web.post("/api/lists", json={"name": "xmas", "add": film}).json() == {"id": lid, "lists": [{"id": lid, "name": "Xmas", "items": [film, show]}]}
    web.post(f"/api/lists/{lid}", json={"drop": film})
    bk = backup.make(); web.post(f"/api/lists/{lid}", json={"remove": True})
    assert web.get("/api/lists").json() == []
    assert web.post(f"/api/backups/{bk}/restore").status_code == 200
    assert [x["name"] for x in web.get("/api/lists").json()] == ["Xmas"]


def test_two_step_sign_in(web):
    out = {auth_hdr: "1"} if (auth_hdr := main.OUTSIDE) else {}
    st = web.get("/api/account/twostep").json(); assert st["on"] is False
    assert web.post("/api/account/twostep", json={"current": "wrong", "on": True}).status_code == 400
    first = web.post("/api/account/twostep", json={"current": "correct-horse", "on": True}).json(); s = first["secret"]
    assert first["qr"].startswith("<svg") and "<script" not in first["qr"]
    assert web.post("/api/account/twostep", json={"current": "correct-horse", "on": True, "secret": s, "code": "000000"}).status_code == 400   # a wrong code: nothing saved
    assert web.get("/api/account/twostep").json()["on"] is False
    now = int(time.time() // 30)
    r = web.post("/api/account/twostep", json={"current": "correct-horse", "on": True, "secret": s, "code": auth._totp(s, now)}).json()
    codes = r["codes"]; assert r["on"] and r["codes_left"] == 8 and len(set(codes)) == 8
    home = TestClient(main.app)                                             # at home: no code asked for
    assert home.post("/api/login", json={"username": "boss", "password": "correct-horse"}).status_code == 200
    away = TestClient(main.app)
    r = away.post("/api/login", json={"username": "boss", "password": "correct-horse"}, headers=out)
    assert r.status_code == 401 and r.json()["code"] is True
    assert away.post("/api/login", json={"username": "boss", "password": "correct-horse", "code": auth._totp(s, now)}, headers=out).status_code == 401   # used already
    assert away.post("/api/login", json={"username": "boss", "password": "correct-horse", "code": "123456"}, headers=out).status_code == 401
    with db.conn() as c: c.execute("DELETE FROM login_fail")
    assert away.post("/api/login", json={"username": "boss", "password": "correct-horse", "code": auth._totp(s, now + 1)}, headers=out).status_code == 200
    with db.conn() as c: c.execute("DELETE FROM login_fail")
    lost = TestClient(main.app)                                             # phone lost: a backup code works, once
    assert lost.post("/api/login", json={"username": "boss", "password": "correct-horse", "code": codes[0].upper()}, headers=out).status_code == 200
    assert TestClient(main.app).post("/api/login", json={"username": "boss", "password": "correct-horse", "code": codes[0]}, headers=out).status_code == 401
    assert web.get("/api/account/twostep").json()["codes_left"] == 7
    with db.conn() as c: c.execute("DELETE FROM login_fail")
    # guessing codes with the right password still runs into the lock-out
    g = TestClient(main.app)
    for _ in range(5): g.post("/api/login", json={"username": "boss", "password": "correct-horse", "code": "999999"}, headers=out)
    assert "Too many" in g.post("/api/login", json={"username": "boss", "password": "correct-horse", "code": auth._totp(s, now + 2)}, headers=out).json()["detail"]
    with db.conn() as c: c.execute("DELETE FROM login_fail")
    k = person("kid", "correct-horse2"); assert k.post("/api/people/boss/twostep-off").status_code == 403
    assert web.post("/api/people/boss/twostep-off").status_code == 200 and web.get("/api/account/twostep").json()["on"] is False
    assert TestClient(main.app).post("/api/login", json={"username": "boss", "password": "correct-horse"}, headers=out).status_code == 200


def test_library_doctor_card(web, monkeypatch):
    from tellynest import ldoctor
    import urllib.error, io
    calls = []

    def fake(url, path, token=None, body=None, timeout=15):
        calls.append((url, path, token, body))
        if path == "/api/devices/claim":
            return {"ok": True, "token": "ldd_secretkey", "server": "Home"} if body["code"] == "ABCDE-12345" else {"ok": False, "error": "That code isn't right or has expired."}
        if token != "ldd_secretkey":
            raise urllib.error.HTTPError(url, 401, "no", {}, io.BytesIO(b""))
        return {"name": "Home", "score": 97.6, "open": 38, "by_chk": {"quality": 20, "missing": 4, "zzz_new": 1}, "running": False,
                "last_scan": {"finished": "2026-12-21T03:08:00", "files": 7917, "ok": 1}, "trash": {"count": 1, "size": 2_200_000_000}, "version": "0.4.13"}
    monkeypatch.setattr(ldoctor, "_call", fake)
    c = web
    assert c.get("/api/dashboard").json()["ldoctor"] is None
    assert c.post("/api/settings/ldoctor", json={"url": "ftp://x", "code": "A"}).status_code == 400
    r = c.post("/api/settings/ldoctor", json={"url": "https://ld.test/", "code": "WRONG-00000"})
    assert r.status_code == 400 and "expired" in r.json()["detail"]
    assert c.post("/api/settings/ldoctor", json={"url": "https://ld.test/", "code": "ABCDE-12345"}).json() == {"server": "Home"}
    assert oct(os.stat(os.path.join(db.DATA, "ldoctor.json")).st_mode & 0o777) == "0o600"
    d = c.get("/api/dashboard").json()["ldoctor"]
    assert d["ok"] and d["score"] == 97.6 and d["top"][0] == ["Picture or sound quality", 20] and d["top"][2] == ["Zzz new", 1]
    assert "ldd_secretkey" not in c.get("/api/dashboard").text and "ldd_secretkey" not in c.get("/api/settings/ldoctor").text
    ldoctor._save(ldoctor.saved() | {"token": "ldd_removed"}); ldoctor._cache.update(at=0)
    assert "Connect again" in c.get("/api/dashboard").json()["ldoctor"]["error"]
    c.post("/api/settings/ldoctor/unlink", json={})
    assert c.get("/api/dashboard").json()["ldoctor"] is None


def test_gotify_alerts(web, monkeypatch):
    from tellynest import alerts
    import logging, threading
    sent = []
    monkeypatch.setattr(alerts, "send", lambda title, text, priority=5: sent.append((title, text, priority)))
    monkeypatch.setattr(alerts, "_start", lambda fn: fn())
    alerts._sent.clear(); alerts._day.clear()
    logging.getLogger("tellynest.recorder").warning("recording of News on BBC One failed: The stream dropped out.")
    assert sent == []                                                       # not set up: nothing sent
    assert web.post("/api/settings/alerts", json={"url": "ftp://x", "token": "abcdefgh12"}).status_code == 400
    assert web.post("/api/settings/alerts", json={"url": "https://gotify.test", "token": "AbCdEf.123456"}).json() == {"on": True}
    assert "AbCdEf" not in web.get("/api/settings/alerts").text and oct(os.stat(os.path.join(db.DATA, "gotify.json")).st_mode & 0o777) == "0o600"
    sent.clear()
    for _ in range(3):
        logging.getLogger("tellynest.recorder").warning("recording of News on BBC One failed: The stream dropped out.")
    logging.getLogger("tellynest.media").warning("a quiet warning nobody needs on their phone")
    logging.getLogger("tellynest.media").error("something broke badly")
    assert [t[1] for t in sent] == ["recording of News on BBC One failed: The stream dropped out.", "something broke badly"]   # once, and only what matters
    assert sent[1][2] == 8
    web.post("/api/settings/alerts", json={"off": True}); assert web.get("/api/settings/alerts").json()["on"] is False


def test_chapters():
    raw = [{"start_time": "0.000000", "tags": {"title": "Chapter 1"}}, {"start_time": "312.5", "tags": {"title": "The heist"}}, {"start_time": "900", "tags": {"title": "00:15:00.000"}}]
    assert media._chapters(raw) == [{"t": 0.0, "title": ""}, {"t": 312.5, "title": "The heist"}, {"t": 900.0, "title": ""}]
    assert media._chapters(raw[:1]) == [] and media._chapters(None) == []


def test_chapters_from_file(env, tmp_path):
    src = tmp_path / "meta.txt"
    src.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=20000\ntitle=Opening\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=20000\nEND=60000\ntitle=Middle\n")
    film = f"{library.MEDIA}/movies/Test Film (2020) {{tmdb-1}}/Test Film (2020) [WEBDL-1080p][h264].mkv"
    out = str(tmp_path / "c.mkv")
    subprocess.run(["ffmpeg", "-v", "error", "-i", film, "-i", str(src), "-map_metadata", "1", "-map_chapters", "1", "-c", "copy", out], check=True)
    os.replace(out, film)
    with db.conn() as c:
        f = dict(c.execute("SELECT * FROM files WHERE path=?", (film,)).fetchone()); f["probe"] = None
    p = media.probe(f)
    assert [x["title"] for x in p["chapters"]] == ["Opening", "Middle"]
    old = {k: v for k, v in p.items() if k != "chapters"}                      # read before chapters were noted
    assert [x["t"] for x in media.chapters(f, old)] == [0.0, 20.0]


def test_picture_subtitles_burned_in(web, tmp_path):
    film = f"{library.MEDIA}/movies/Test Film (2020) {{tmdb-1}}/Test Film (2020) [WEBDL-1080p][h264].mkv"
    sup = tmp_path / "s.sup"; sup.write_bytes(_pgs_box(320, 180, 0.5, 50))
    out = str(tmp_path / "p.mkv")
    subprocess.run(["ffmpeg", "-v", "error", "-i", film, "-i", str(sup), "-map", "0", "-map", "1", "-c", "copy", out], check=True)
    os.replace(out, film)
    with db.conn() as c:
        c.execute("UPDATE files SET probe=NULL WHERE path=?", (film,)); fid = c.execute("SELECT id FROM files WHERE path=?", (film,)).fetchone()[0]
    d = web.post(f"/api/play/{fid}", json={"start": 0}).json()
    pic = [s for s in d["subs"] if s.get("pic")]
    assert len(pic) == 1 and pic[0]["id"].startswith("p") and "(burned in)" in pic[0]["name"] and d["sub"] != pic[0]["id"]     # never picked by itself
    web.post(f"/api/stop/{d['sid']}", json={})
    d2 = web.post(f"/api/play/{fid}", json={"start": 0, "burn": int(pic[0]["id"][1:])}).json()
    assert d2["mode"] == "convert" and d2["sub"] == pic[0]["id"]
    s = media.sessions[d2["sid"]]
    assert "overlay" in " ".join(s.args(s.engine)) and s.burn == int(pic[0]["id"][1:])
    for _ in range(60):
        if any(n.endswith(".m4s") for n in os.listdir(s.dir)): break
        time.sleep(0.5)
    assert any(n.endswith(".m4s") for n in os.listdir(s.dir)), open(os.path.join(s.dir, "log")).read()[-500:]
    web.post(f"/api/stop/{d2['sid']}", json={})
    assert web.post(f"/api/play/{fid}", json={"start": 0, "burn": 999}).json()["sub"] != "p999"          # a made-up track is ignored


def _pgs_box(vw, vh, on, off):
    """A tiny Blu-ray (PGS) subtitle: a white box from `on` to `off` seconds. ffmpeg can't make one, so it's written by hand."""
    import struct
    seg = lambda t, kind, body: b"PG" + struct.pack(">IIBH", int(t * 90000), 0, kind, len(body)) + body
    w, h, x, y = 100, 20, (vw - 100) // 2, vh - 40
    rle = bytes([0, 0xC0 | (w >> 8), w & 0xFF, 1, 0, 0]) * h
    pcs = lambda state, objs: struct.pack(">HHBHBBBB", vw, vh, 0x10, 0, state, 0, 0, len(objs)) + b"".join(objs)
    wds = struct.pack(">BBHHHH", 1, 0, x, y, w, h)
    show = (seg(on, 0x16, pcs(0x80, [struct.pack(">HBBHH", 0, 0, 0, x, y)])) + seg(on, 0x17, wds)
            + seg(on, 0x14, bytes([0, 0, 1, 235, 128, 128, 255]))
            + seg(on, 0x15, struct.pack(">HBB", 0, 0, 0xC0) + (len(rle) + 4).to_bytes(3, "big") + struct.pack(">HH", w, h) + rle)
            + seg(on, 0x80, b""))
    hide = seg(off, 0x16, pcs(0, [])) + seg(off, 0x17, wds) + seg(off, 0x80, b"")
    return show + hide


def test_tv_lists_because_and_profiles(web):
    _, film = ids(web); tv, d, key = pair(web)
    assert tv.get("/api/home/because").status_code == 200
    made = tv.post("/api/lists", json={"name": "Sofa", "add": film}).json()
    assert tv.get("/api/library").json()["lists"][0]["items"] == [film]
    assert tv.post(f"/api/lists/{made['id']}", json={"drop": film}).status_code == 200 and tv.get("/api/lists").json()[0]["items"] == []
    web.post("/api/profiles", json={"display": "Kid", "maxage": 12, "pin": "1234"})
    names = {p["display"]: p["name"] for p in tv.get("/api/profiles").json()["profiles"]}
    assert tv.post("/api/profiles/switch", json={"name": names["Kid"], "pin": "9999"}).status_code == 400
    assert tv.post("/api/profiles/switch", json={"name": names["Kid"], "pin": "1234"}).status_code == 200
    assert tv.get("/api/library").json()["user"] == names["Kid"]
    assert tv.get("/api/settings").status_code == 403                    # still only what a TV may do


def test_appearance_per_profile(web):
    assert web.get("/api/library").json()["menu"]["look"] == {"theme": "dark", "accent": "#f0a63a", "posters": "medium", "text": "normal", "subs": "box",
                                                              "calm": False, "icons": True, "ratings": True}
    got = web.post("/api/account/look", json={"look": {"theme": "light", "accent": "#3fd0b6", "calm": True}}).json()["look"]
    assert got["theme"] == "light" and got["accent"] == "#3fd0b6" and got["calm"] is True and got["posters"] == "medium"
    for bad in ({"theme": "pink"}, {"accent": "#123456"}, {"calm": 1}, {"nope": True}, {"accent": "url(x)"}):
        assert web.post("/api/account/look", json={"look": bad}).status_code == 400
    assert web.get("/api/library").json()["menu"]["look"]["theme"] == "light"
    web.post("/api/account/menu", json={"order": [], "hidden": []})          # other menu changes keep the look
    assert web.get("/api/library").json()["menu"]["look"]["accent"] == "#3fd0b6"
    web.post("/api/profiles", json={"display": "Kid", "maxage": 12})
    kid = next(p["name"] for p in web.get("/api/profiles").json()["profiles"] if p["display"] == "Kid")
    web.post("/api/profiles/switch", json={"name": kid})
    assert web.get("/api/library").json()["menu"]["look"]["theme"] == "dark"     # each profile has its own


def test_seasons_dates():
    from datetime import date
    from tellynest import seasons
    assert seasons.easter(2027) == date(2027, 3, 28) and seasons.easter(2026) == date(2026, 4, 5) and seasons.easter(2030) == date(2030, 4, 21)
    assert seasons.now(date(2026, 12, 21)) == "christmas" and seasons.now(date(2027, 1, 6)) == "christmas" and seasons.now(date(2027, 1, 7)) == "awards"
    assert seasons.now(date(2027, 10, 31)) == "halloween" and seasons.now(date(2027, 11, 1)) == "bonfire" and seasons.now(date(2027, 11, 6)) is None
    assert seasons.now(date(2027, 3, 19)) == "easter" and seasons.now(date(2027, 4, 5)) == "easter" and seasons.now(date(2027, 4, 6)) is None
    assert seasons.now(date(2027, 7, 20)) == "summer" and seasons.now(date(2027, 9, 1)) is None
    # the rules: horror stays out of summer; "eastern" isn't Easter
    assert seasons.auto("christmas", "Elf", ["Comedy"], ["christmas", "elf"]) and seasons.auto("christmas", "A Christmas Horror Story", ["Horror"], [])
    assert not seasons.auto("summer", "I Know What You Did Last Summer", ["Horror", "Thriller"], ["summer"])
    assert seasons.auto("summer", "Holiday", ["Comedy"], ["beach"]) and seasons.auto("easter", "Paddington", ["Family", "Comedy"], [])
    assert not seasons.auto("easter", "Octopussy", ["Action"], ["eastern europe"])
    assert not seasons.auto("easter", "South Park: Bigger, Longer & Uncut", ["Animation", "Comedy"], [], "15")
    assert not seasons.auto("summer", "Dunkirk", ["War", "History"], ["beach"], "12A")


def test_seasonal_rows(web):
    ts, _ = ids(web)
    with db.conn() as c:
        c.execute("UPDATE titles SET title='Test Christmas Film', genres='[\"Comedy\"]', cert='PG' WHERE id=?", (ts["film"],))
        c.execute("INSERT OR REPLACE INTO episodes VALUES((SELECT key FROM titles WHERE id=?),1,3,'Merry Christmas, Mr. Bean','')", (ts["show"],))
    r = web.get("/api/home/season?day=2026-12-21").json()
    assert r["season"] == "christmas" and r["films"] == [ts["film"]] and [(e["id"], e["season"], e["ep"]) for e in r["episodes"]] == [(ts["show"], 1, 3)]
    assert web.get("/api/home/season?day=2027-06-01").json() == {"season": None}
    assert web.get("/api/home/season?day=nope").status_code == 400
    assert web.get("/api/home/season?day=2027-08-01").json()["films"] == []          # a comedy without beach words isn't summer
    assert [s["season"] for s in web.get(f"/api/title/{ts['film']}").json()["seasons"] if s["on"]] == ["christmas"]
    got = web.post(f"/api/title/{ts['film']}/season", json={"season": "summer", "on": True}).json()["seasons"]
    assert next(s for s in got if s["season"] == "summer") == {"season": "summer", "name": "Summer", "on": True, "hand": True}
    assert web.get("/api/home/season?day=2027-08-01").json()["films"] == [ts["film"]]
    web.post(f"/api/title/{ts['film']}/season", json={"season": "christmas", "on": False})
    assert web.get("/api/home/season?day=2026-12-21").json()["films"] == []
    web.post(f"/api/title/{ts['film']}/season", json={"season": "christmas", "on": None})
    assert web.get("/api/home/season?day=2026-12-21").json()["films"] == [ts["film"]]
    assert web.post(f"/api/title/{ts['film']}/season", json={"season": "may-day", "on": True}).status_code == 400
    assert "season" in web.get("/api/library").json()["menu"]["rows"]["order"][:4]
    # a viewer gets the row but can't change it, and can't look at other days
    kid = TestClient(main.app); kid.post("/api/login", json={"username": "kid", "password": "correct-horse2"})
    assert kid.post(f"/api/title/{ts['film']}/season", json={"season": "summer", "on": False}).status_code == 403
    assert "seasons" not in kid.get(f"/api/title/{ts['film']}").json()
    assert kid.get("/api/home/season?day=2027-06-01").json().get("season") in (None, "christmas")


def test_new_home_row_goes_in_its_usual_place(web):
    web.post("/api/account/home", json={"order": ["continue", "banner", "because"], "hidden": []})
    with db.conn() as c:                     # as saved before "season" existed
        v = json.loads(c.execute("SELECT value FROM menus WHERE username='boss'").fetchone()["value"])
        v["rows"]["order"] = [x for x in v["rows"]["order"] if x != "season"]
        c.execute("UPDATE menus SET value=? WHERE username='boss'", (json.dumps(v),))
    order = web.get("/api/library").json()["menu"]["rows"]["order"]
    assert order[:6] == ["continue", "recent", "season", "night", "banner", "because"]


# ---------- 0.49: download progress and "Ready to watch" ----------
def _queue(items=(), missing=(), made=None):
    json.dump({"made": int(time.time()) if made is None else made, "items": list(items), "missing": list(missing)}, open(f"{db.DATA}/queue.json", "w"))
    from tellynest import downloads
    downloads._cache["at"] = None


def _q(key, lib, state="downloading", size=1000, left=250, secs=600, s=None, e=None, dl="a"):
    return {"key": key, "lib": lib, "s": s, "e": e, "state": state, "id": dl, "size": size, "left": left, "secs": secs}


def test_download_badges(web, disc):
    ts, _ = ids(web)
    assert web.get("/api/downloads").json()["by_id"] == {}                                                      # no queue.json: no badges, no error
    _queue([_q("film:tmdb:77", "movies"), _q("film:tmdb:1", "movie4k", "waiting"), _q("show:tvdb:2", "tv", s=1, e=4, size=2000, left=1000, dl="pack"),
            _q("show:tvdb:2", "tv", s=1, e=5, size=2000, left=1000, dl="pack"), _q("show:tvdb:2", "tv", "stuck", s=1, e=6, dl="other")],
           [{"key": "film:tmdb:1", "lib": "movies", "n": 1}, {"key": "film:tmdb:99", "lib": "movies", "n": 1}])
    d = web.get("/api/downloads").json()
    b = d["by_key"]["film:tmdb:77"]; assert (b["state"], b["pct"], b["short"]) == ("downloading", 75, "75%") and b["said"] == "Downloading · 75% · about 10 min"
    show = d["by_id"][str(ts["show"])]; assert show["pct"] == 50 and show["n"] == 2 and show["said"].startswith("Downloading 2 episodes · 50%")     # a season pack counts once
    assert [x["e"] for x in show["eps"]] == [4, 5]
    assert d["by_id"][str(ts["film"])]["state"] == "waiting"                                                      # in the library, a 4K copy on its way
    assert d["by_key"]["film:tmdb:99"]["said"] == "Not found yet, still looking"
    k = person("kid", "correct-horse2"); web.post("/api/people/kid", json={"role": "viewer", "libs": ["movies"], "live": False, "streams": 1})
    kd = k.get("/api/downloads").json()
    assert str(ts["film"]) not in kd["by_id"] and "film:tmdb:1" not in kd["by_key"] and "show:tvdb:2" not in kd["by_key"]   # 4K and TV aren't theirs
    assert "film:tmdb:77" in kd["by_key"]
    name = web.post("/api/profiles", json={"display": "Kids", "maxage": 8}).json()["name"]; web.post("/api/profiles/switch", json={"name": name})
    pd = web.get("/api/downloads").json(); assert "film:tmdb:77" not in pd["by_key"] and "film:tmdb:99" not in pd["by_key"]     # only Discover's: grown-ups only
    web.post("/api/profiles/switch", json={"name": "boss"})
    _queue([_q("film:tmdb:77", "movies")], made=int(time.time()) - 3600); assert web.get("/api/downloads").json()["by_key"] == {}   # the NAS job stopped: old news isn't shown
    open(f"{db.DATA}/queue.json", "w").write("{broken"); from tellynest import downloads; downloads._cache["at"] = None
    assert web.get("/api/downloads").status_code == 200 and web.get("/api/downloads").json()["by_key"] == {}


def test_ready_to_watch_notice(web, disc):
    ts, _ = ids(web); k = person("kid", "correct-horse2")
    assert web.post("/api/discover/watchlist", json={"key": "film:tmdb:77", "on": True}).status_code == 200
    web.post(f"/api/watchlist/{ts['film']}", json={"on": True})                                                  # already here: nothing to wait for
    k.post("/api/discover/watchlist", json={"key": "film:tmdb:77", "on": True}); k.post("/api/discover/watchlist", json={"key": "film:tmdb:77", "on": False})
    with db.conn() as c: assert {(r["username"], r["key"], r["done"]) for r in c.execute("SELECT * FROM wants")} == {("boss", "film:tmdb:77", 0), ("boss", "film:tmdb:1", 1)}
    library.scan(); assert web.get("/api/notices").json() == {"items": [], "unread": 0}
    os.makedirs(f"{library.MEDIA}/movies/Brand New (2026) {{tmdb-77}}"); open(f"{library.MEDIA}/movies/Brand New (2026) {{tmdb-77}}/Brand New (2026) [WEBDL-1080p].mkv", "w").write("x")
    library.scan()
    n = web.get("/api/notices").json(); assert n["unread"] == 1 and n["items"][0]["text"] == "Ready to watch: Brand New" and n["items"][0]["title_id"]
    assert k.get("/api/notices").json()["items"] == []                                                          # only the person who asked
    assert web.post("/api/notices/seen", json={}).status_code == 200 and web.get("/api/notices").json()["unread"] == 0
    library.scan(); assert len(web.get("/api/notices").json()["items"]) == 1                                   # told once
    with db.conn() as c: c.execute("UPDATE notices SET at=at-31*86400")
    library.scan(); assert web.get("/api/notices").json()["items"] == []                                       # kept 30 days


def test_request_makes_a_want_and_seed_skips_old_arrivals(web, disc):
    open(f"{db.DATA}/host-jobs", "w").close()          # a server with its own jobs and Seerr (0.76)
    from tellynest import downloads
    web.post("/api/discover/request", json={"key": "show:tvdb:88"})
    with db.conn() as c:
        assert c.execute("SELECT done FROM wants WHERE key='show:tvdb:88'").fetchone()["done"] == 0
        c.execute("DELETE FROM wants"); c.execute("INSERT INTO watchlist VALUES('boss','film:tmdb:1',1)"); c.execute("INSERT OR IGNORE INTO watchlist VALUES('kid','film:tmdb:77',1)")
    downloads.seed()
    with db.conn() as c: assert {(r["username"], r["key"], r["done"]) for r in c.execute("SELECT * FROM wants")} == {
        ("boss", "film:tmdb:1", 1), ("kid", "film:tmdb:77", 0), ("boss", "show:tvdb:88", 0)}
    library.scan(); assert web.get("/api/notices").json()["items"] == []                                       # what was already here isn't news
    web.post("/api/people/kid/delete")
    with db.conn() as c: assert not c.execute("SELECT 1 FROM wants WHERE username='kid'").fetchone()


def test_watcher_scans_when_a_download_finishes(env, monkeypatch):
    import threading
    from tellynest import downloads
    _queue([_q("film:tmdb:5", "movies", "importing")])
    calls = []; monkeypatch.setattr(library, "scan", lambda: calls.append(1) or True)
    ev = threading.Event(); t = threading.Thread(target=downloads.watch_forever, args=(ev, 0.05)); t.start()
    time.sleep(0.3); assert calls == []
    time.sleep(0.05); _queue([]); time.sleep(0.4); ev.set(); t.join()
    assert calls == [1]


def test_backup_keeps_wants_and_notices(web, disc):
    web.post("/api/discover/watchlist", json={"key": "film:tmdb:77", "on": True})
    with db.conn() as c: c.execute("INSERT INTO notices(username, key, title_id, text, at) VALUES('boss','film:tmdb:1',1,'Ready to watch: Test Film',?)", (int(time.time()),))
    name = web.post("/api/backups", json={}).json()["name"]
    with db.conn() as c: c.execute("DELETE FROM wants"); c.execute("DELETE FROM notices")
    assert web.post(f"/api/backups/{name}/restore", json={}).status_code == 200
    with db.conn() as c: assert c.execute("SELECT count(*) FROM wants").fetchone()[0] == 1 and c.execute("SELECT count(*) FROM notices").fetchone()[0] == 1


# ---------- 0.50: "Something's wrong" ----------
def _wait_check(path, secs=60):
    for _ in range(secs * 10):
        with db.conn() as c: r = c.execute("SELECT checked FROM reports WHERE path=? ORDER BY id LIMIT 1", (path,)).fetchone()
        if r and r["checked"] and "checking" not in r["checked"]: return json.loads(r["checked"])
        time.sleep(0.1)
    raise AssertionError("check didn't finish")


def test_report_check_and_dismiss(web, monkeypatch):
    from tellynest import reports, alerts
    sent = []; monkeypatch.setattr(alerts, "saved", lambda: {"token": "t"}); monkeypatch.setattr(alerts, "send", lambda *a: sent.append(a))
    ts, film = ids(web); k = person("kid", "correct-horse2")
    assert k.post("/api/report", json={"file": film, "reason": "other"}).status_code == 400                    # "something else" needs words
    assert k.post("/api/report", json={"file": film, "reason": "nope"}).status_code == 400
    with db.conn() as c: trailer = c.execute("SELECT id FROM files WHERE root LIKE 'extra:%'").fetchone()["id"]
    assert k.post("/api/report", json={"file": trailer, "reason": "noplay"}).status_code in (400, 404)
    assert k.post("/api/report", json={"file": film, "reason": "noplay", "note": "  stops   at the start "}).status_code == 200
    assert k.post("/api/report", json={"file": film, "reason": "sync"}).status_code == 200                      # same person again: one report
    with db.conn() as c:
        rows = c.execute("SELECT * FROM reports").fetchall(); assert len(rows) == 1 and rows[0]["reason"] == "sync" and rows[0]["note"] == ""
        path = rows[0]["path"]
    res = _wait_check(path); assert res["ok"] and "decoded cleanly" in res["lines"][-1]                         # "won't play" checks the file by itself
    time.sleep(0.2); assert len(sent) == 1 and "kid" in sent[0][1] and "Test Film" in sent[0][1]
    assert web.post("/api/report", json={"file": film, "reason": "picture"}).status_code == 200
    time.sleep(0.2); assert len(sent) == 1                                                                      # Gotify once per file
    assert k.get("/api/settings/reports").status_code == 403 and k.post(f"/api/reports/{rows[0]['id']}/act", json={"what": "dismiss"}).status_code == 403
    l = web.get("/api/settings/reports").json()["open"]; assert len(l) == 1 and len(l[0]["people"]) == 2 and l[0]["can_fix"] and l[0]["fixer"] == "Radarr"
    assert l[0]["here"] and l[0]["check"]["lines"][0].startswith("H264 180p · ") and "1 min" in l[0]["check"]["lines"][0]
    assert [r["state"] for r in k.get(f"/api/reports/mine/{ts['film']}").json()["items"]] == ["open"]
    assert web.post(f"/api/reports/{l[0]['id']}/act", json={"what": "dismiss", "reply": "It plays fine here."}).status_code == 200
    assert [n["text"] for n in k.get("/api/notices").json()["items"]] == ["About Test Film: It plays fine here."]
    assert web.get("/api/settings/reports").json()["open"] == [] and len(web.get("/api/settings/reports").json()["done"]) == 2
    assert k.get(f"/api/reports/mine/{ts['film']}").json()["items"][0]["state"] == "dismissed"


def test_report_fix_goes_to_the_nas_and_a_new_file_closes_it(web):
    from tellynest import reports
    ts, film = ids(web); k = person("kid", "correct-horse2")
    ep = next(i for i in web.get(f"/api/title/{ts['show']}").json()["items"] if i["ep"] == 3)["files"][0]["id"]
    assert k.post("/api/report", json={"file": ep, "reason": "wrong"}).status_code == 200
    rid = web.get("/api/settings/reports").json()["open"][0]["id"]
    assert web.post(f"/api/reports/{rid}/act", json={"what": "explode"}).status_code == 400
    assert web.post(f"/api/reports/{rid}/act", json={"what": "replace"}).status_code == 200
    assert web.post(f"/api/reports/{rid}/act", json={"what": "search"}).status_code == 400                      # already on its way
    assert [n["text"] for n in k.get("/api/notices").json()["items"]] == ["Being fixed: Show S1 E3"]
    jobs = reports.pending(); assert [(j["key"], j["root"], j["season"], j["ep"], j["what"]) for j in jobs] == [("show:tvdb:2", "tv", 1, 3, "replace")]
    assert reports.pending() == []                                                                               # handed out once
    reports.done([{"id": jobs[0]["id"], "ok": False, "note": "Sonarr said 500 to command"}])
    g = web.get("/api/settings/reports").json()["open"][0]; assert g["state"] == "open" and g["job"].startswith("Didn't work")
    web.post(f"/api/reports/{rid}/act", json={"what": "replace"}); j = reports.pending()[0]
    reports.done([{"id": j["id"], "ok": True, "note": "Removed the old file, blocked X, Sonarr is searching."}])
    assert web.get("/api/settings/reports").json()["open"][0]["job"].startswith("Removed")
    folder = f"{library.MEDIA}/tv/Show (2021) {{tvdb-2}}/Season 01"
    os.remove(f"{folder}/Show (2021) - S01E03 - Three [HDTV-720p].mkv"); library.scan()
    assert web.get("/api/settings/reports").json()["open"][0]["state"] == "fixing"                             # gone, but nothing new yet
    open(f"{folder}/Show (2021) - S01E03 - Three [WEBDL-1080p].mkv", "w").write("xx"); library.scan()
    assert web.get("/api/settings/reports").json()["open"] == []
    assert k.get("/api/notices").json()["items"][0]["text"] == "Fixed, play it again: Show S1 E3"
    with db.conn() as c: c.execute("UPDATE fixjobs SET state='claimed', at=0")
    reports.pending()
    with db.conn() as c: assert {r["state"] for r in c.execute("SELECT state FROM fixjobs")} == {"failed"}               # a job that never came back


def test_tv_key_can_report_but_not_manage(web):
    _, film = ids(web); tv, _, _ = pair(web)
    assert tv.post("/api/report", json={"file": film, "reason": "language"}).status_code == 200
    rid = web.get("/api/settings/reports").json()["open"][0]["id"]
    assert tv.get("/api/settings/reports").status_code == 403
    for u in (f"/api/reports/{rid}/act", f"/api/reports/{rid}/check"): assert tv.post(u, json={"what": "dismiss"}).status_code == 403, u
    assert "reports" in backup.TABLES and "reports" in auth.OWN_TABLES


# ---------- 0.51: live sport from the guide ----------
def test_live_sport_from_the_guide(web, tuner):
    n = int(time.time())
    with db.conn() as c:
        c.executemany("INSERT INTO live_channels VALUES(?,?,?,?,?,?)", [(20, 20, "401", "Sky Sports Main Event", "Sky Sports", ""), (21, 21, "402", "Sky Sports Cricket", "Sky Sports", ""),
                      (22, 22, "403", "TNT Sports 1", "TNT Sports", ""), (23, 23, "404", "Sky Sports News", "Sky Sports", ""), (24, 24, "405", "Dave", "Other", ""), (25, 25, "406", "Eurosport 1", "", "")])
        P = lambda ch, a, b, t, sub="", icon="", cat="": c.execute("INSERT INTO live_prog(channel, start, stop, title, sub, descr, icon, cat) VALUES(?,?,?,?,?,?,?,?)", (ch, n + a, n + b, t, sub, "", icon, cat))
        P(20, -600, 3000, "Live World Darts Championship"); P(21, 3600, 9000, "Live BBL Sydney.S v Melbourne.R"); P(20, 3600, 9000, "Live BBL Sydney.S v Melbourne.R")
        P(22, 100, 900, "Serie A: Lecce v Inter"); P(20, 9000, 9900, "Live NFL Fantasy"); P(23, 0, 600, "Live: Transfer news"); P(24, 0, 600, "Live at the Apollo")
        P(25, 8 * 86400, 8 * 86400 + 60, "Live Tennis"); P(22, 4000, 5000, "Live Italian Supercup", "Inter Milan v Lazio")
        P(22, 6000, 7000, "Live Cyclo-cross: Hofstade"); P(22, 7300, 8000, "Live Cyclo-cross: Hofstade"); P(25, 7900, 9000, "Live Cyclo-cross: Hofstade")       # parts and a hand-over: one event
    ev = web.get("/api/live/sport").json()["events"]
    assert [(e["name"], e["kind"], [x["name"] for x in e["channels"]]) for e in ev] == [
        ("World Darts Championship", "Darts", ["Sky Sports Main Event"]),
        ("BBL Sydney.S v Melbourne.R", "Cricket", ["Sky Sports Main Event", "Sky Sports Cricket"]),           # one event, both channels
        ("Italian Supercup", "Football", ["TNT Sports 1"]),                                                   # no repeats, studio shows, news or other channels
        ("Cyclo-cross: Hofstade", "Cycling", ["TNT Sports 1", "Eurosport 1"])]
    assert (ev[3]["start"], ev[3]["stop"], ev[3]["channels"][0]["stop"]) == (n + 6000, n + 9000, n + 8000)
    assert ev[2]["sub"] == "Inter Milan v Lazio"
    web.post("/api/settings", json={"hidden": [21]})
    assert [x["name"] for x in web.get("/api/live/sport").json()["events"][1]["channels"]] == ["Sky Sports Main Event"]       # hidden channels left out
    with db.conn() as c:
        c.execute("INSERT INTO recordings(username, channel, chname, title, sub, descr, start, stop, status) VALUES('boss',20,'Sky Sports Main Event','Live NBA: Knicks @ Cavaliers','','',1,2,'done')")
        c.execute("INSERT INTO recordings(username, channel, chname, title, sub, descr, start, stop, status) VALUES('boss',24,'Dave','Live at the Apollo','','',1,2,'done')")
    assert [(r["name"], r["kind"]) for r in web.get("/api/live/sport").json()["recorded"]] == [("NBA: Knicks @ Cavaliers", "NBA")]
    k = person("kid", "correct-horse2"); assert k.get("/api/live/sport").status_code == k.get("/api/live").status_code
    with db.conn() as c: c.execute("UPDATE users SET live=0 WHERE username='kid'")
    assert person("kid", "correct-horse2").get("/api/live/sport").status_code == 403                              # no Live TV, no sport
    assert "sport" in web.get("/api/library").json()["menu"]["rows"]["order"]


def test_saved_home_rows_get_live_sport_after_on_now(web):
    with db.conn() as c: c.execute("INSERT OR REPLACE INTO menus VALUES('boss', ?)", (json.dumps({"rows": {"order": ["onnow", "banner", "continue"], "hidden": []}}),))
    o = web.get("/api/library").json()["menu"]["rows"]["order"]; assert o[:2] == ["onnow", "sport"] and o.index("recent") == o.index("continue") + 1 and o.index("season") == o.index("recent") + 1 and o.index("night") == o.index("season") + 1


# ---------- 0.52: screen time + Movie night ----------
def _kid_profile(web, pin=True):
    name = web.post("/api/profiles", json={"display": "Tom", "maxage": 12}).json()["name"]
    if pin: assert web.post("/api/profiles/boss", json={"pin": "1234"}).status_code == 200
    tom = person("boss", "correct-horse"); assert tom.post("/api/profiles/switch", json={"name": name}).status_code == 200
    return name, tom


def test_screen_time_is_off_until_a_parent_sets_it(web):
    name = web.post("/api/profiles", json={"display": "Tom", "maxage": 12}).json()["name"]
    tom = person("boss", "correct-horse"); tom.post("/api/profiles/switch", json={"name": name})
    assert tom.get("/api/screen").json()["limited"] is False
    assert web.post(f"/api/profiles/{name}/screen", json={"weekday": 30}).status_code == 400                     # the account needs a PIN first
    web.post("/api/profiles/boss", json={"pin": "1234"})
    assert web.post(f"/api/profiles/{name}/screen", json={"weekday": 31}).status_code == 400
    assert web.post(f"/api/profiles/{name}/screen", json={"bed_from": "19:30"}).status_code == 400                # needs both ends
    assert web.post(f"/api/profiles/boss/screen", json={"weekday": 30}).status_code == 400                         # not on the account itself
    assert tom.post(f"/api/profiles/{name}/screen", json={}).status_code == 403                                    # not from the child's profile
    assert web.post(f"/api/profiles/{name}/screen", json={"weekday": 30, "weekend": 60, "bed_from": "19:30", "bed_to": "07:00"}).status_code == 200
    assert web.post("/api/profiles/boss", json={"pin": ""}).status_code == 400                                     # the PIN has to stay
    tv, _, _ = pair(web); assert tv.post(f"/api/profiles/{name}/screen", json={}).status_code == 403
    p = next(x for x in web.get("/api/profiles").json()["profiles"] if x["name"] == name)
    assert p["screen"] == {"weekday": 30, "weekend": 60, "bed_from": "19:30", "bed_to": "07:00"} and p["today"]["used"] == 0
    assert web.post(f"/api/profiles/{name}/screen", json={}).status_code == 200 and tom.get("/api/screen").json()["limited"] is False


def test_screen_time_counts_once_stops_and_a_pin_adds_more(web, monkeypatch):
    from tellynest import screen
    _, film = ids(web); name, tom = _kid_profile(web)
    with db.conn() as c: c.execute("UPDATE titles SET cert='PG'")
    web.post(f"/api/profiles/{name}/screen", json={"weekday": 15, "weekend": 15})
    a = tom.post(f"/api/play/{film}", json={}).json(); b = tom.post(f"/api/play/{film}", json={"cast": True}).json()
    assert a["sid"] and b["sid"]
    boss_s = web.post(f"/api/play/{film}", json={}).json()
    now = time.time()
    for s in media.sessions.values(): s.fed = now
    screen.tick(now, now - 10); screen.tick(now + 10, now)
    assert round(tom.get("/api/screen").json()["used"]) == 20                                                     # two screens, counted once
    with db.conn() as c: c.execute("UPDATE screen_time SET secs=900")
    screen.tick(now + 20, now + 10)
    assert {s.user for s in media.sessions.values()} == {"boss"}                                                  # both of Tom's streams, the cast one too
    r = tom.post(f"/api/play/{film}", json={}); assert r.status_code == 403 and r.json()["detail"] == "Time's up for today."
    assert tom.get("/api/library").status_code == 200                                                              # still signed in
    assert tom.post("/api/screen/more", json={"pin": "0000"}).status_code == 400
    d = tom.post("/api/screen/more", json={"pin": "1234"}).json(); assert d["reason"] is None and 1700 < d["left"] <= 1800
    assert tom.post(f"/api/play/{film}", json={}).status_code == 200
    for _ in range(6): r = tom.post("/api/screen/more", json={"pin": "9999"})
    assert "Too many" in r.json()["detail"]
    assert web.post(f"/api/profiles/{name}/more", json={}).json()["extra"] == 60                                 # the parent, no PIN
    assert tom.post(f"/api/beat/{a['sid']}", json={}).json()["left"] is not None


def test_bedtime_goes_past_midnight():
    from tellynest import screen
    at = lambda hh, mm: time.mktime((2026, 12, 21, hh, mm, 0, 0, 0, -1))
    assert screen.in_bedtime("19:30", "07:00", at(22, 0)) and screen.in_bedtime("19:30", "07:00", at(6, 59)) and not screen.in_bedtime("19:30", "07:00", at(7, 0))
    assert not screen.in_bedtime("19:30", "07:00", at(12, 0)) and screen.in_bedtime("13:00", "15:00", at(14, 0)) and not screen.in_bedtime("", "", at(14, 0))


def test_movie_night(web):
    folder = f"{library.MEDIA}/movies/Grown Up (2020) {{tmdb-9}}"; os.makedirs(folder); open(f"{folder}/Grown Up (2020) [WEBDL-1080p].mkv", "w").write("x")
    library.scan()
    with db.conn() as c:
        c.execute("UPDATE titles SET cert='PG', rating=8, genres='[\"Comedy\"]' WHERE key='film:tmdb:1'"); c.execute("UPDATE titles SET cert='18', rating=8.5, genres='[\"Drama\"]' WHERE key='film:tmdb:9'")
        ids_ = {r["key"]: r["id"] for r in c.execute("SELECT id, key FROM titles")}
    a, b = ids_["film:tmdb:1"], ids_["film:tmdb:9"]
    name, tom = _kid_profile(web)
    d = web.get("/api/nights").json(); assert [x["name"] for x in d["choices"]] == ["boss", name, "kid"] and "Comedy" in d["genres"]          # admin: other accounts too
    assert [x["name"] for x in tom.get("/api/nights").json()["choices"]] == ["boss", name]                       # not an admin: own account only
    assert web.post("/api/nights", json={"people": []}).status_code == 400
    nid = web.post("/api/nights", json={"people": [name]}).json()["id"]
    n = web.get(f"/api/nights/{nid}").json(); assert [x["id"] for x in n["items"]] == [a]                          # the 18 film isn't for Tom
    assert [x["id"] for x in web.get(f"/api/nights/{web.post('/api/nights', json={'people': ['kid']}).json()['id']}").json()["items"]] in ([a, b], [b, a])
    assert web.post("/api/nights", json={"people": ["kid"], "genre": "Western"}).status_code == 400
    k = person("kid", "correct-horse2"); assert k.get(f"/api/nights/{nid}").status_code == 404 and k.post(f"/api/nights/{nid}/vote", json={"title": a, "yes": True}).status_code == 404
    assert tom.post(f"/api/nights/{nid}/vote", json={"title": b, "yes": True}).status_code == 404               # not in this night
    tom.post(f"/api/nights/{nid}/vote", json={"title": a, "yes": True}); web.post(f"/api/nights/{nid}/vote", json={"title": a, "yes": True})
    n = tom.get(f"/api/nights/{nid}").json(); assert n["everyone"] == [a] and n["most"][0]["yes"] == ["boss", "Tom"] and n["mine"] == {str(a): True}
    out = {"X-Tellynest-Outside": "1"}
    assert web.get(f"/api/nights/{nid}", headers=out).status_code == 404 and web.post("/api/nights", json={"people": [name]}, headers=out).status_code == 404
    tv, _, _ = pair(web); assert tv.get(f"/api/nights/{nid}").status_code == 403
    with db.conn() as c: c.execute("UPDATE nights SET made=made-90000")
    assert web.get(f"/api/nights/{nid}").status_code == 404                                                       # gone after 24 hours
    assert "night" in web.get("/api/library").json()["menu"]["order"]


# ---------- 0.53: first-run setup and Radarr/Sonarr from inside the container ----------
def _vid(path):
    os.makedirs(os.path.dirname(path), exist_ok=True); open(path, "w").write("x")


@pytest.fixture
def fresh(tmp_path, monkeypatch):
    from tellynest import setup
    monkeypatch.setattr(db, "DATA", str(tmp_path / "config")); monkeypatch.setattr(library, "MEDIA", str(tmp_path / "media")); os.makedirs(db.DATA)
    _vid(f"{library.MEDIA}/Movies/Alpha (2020)/Alpha (2020).mkv"); _vid(f"{library.MEDIA}/Movies/Beta (2019)/Beta (2019).mp4")
    _vid(f"{library.MEDIA}/TV Shows/Gamma (2018)/Season 01/Gamma (2018) - S01E01 - Pilot.mkv")
    _vid(f"{library.MEDIA}/Films 4K/Alpha (2020)/Alpha (2020) [2160p].mkv"); _vid(f"{library.MEDIA}/loose.mkv")
    db.init(); setup.start(); yield setup
    setup._forget()


def test_setup_makes_the_first_admin_once(fresh):
    setup = fresh; c = TestClient(main.app); assert setup.CODE
    assert c.get("/api/setup").json() == {"needed": True} and c.get("/api/setup", headers={"X-Tellynest-Outside": "1"}).status_code == 404
    assert c.post("/api/setup/admin", json={"code": setup.CODE, "username": "mum", "password": "x"}, headers={"X-Tellynest-Outside": "1"}).status_code == 404
    assert c.post("/api/setup/admin", json={"code": "AAAA-AAAA", "username": "mum", "password": "long-enough-1"}).status_code == 400
    assert c.post("/api/setup/admin", json={"code": setup.CODE, "username": "mum", "password": "short"}).status_code == 400
    assert c.get("/api/library").status_code == 401
    r = c.post("/api/setup/admin", json={"code": setup.CODE.lower(), "username": "mum", "password": "long-enough-1"}); assert r.status_code == 200
    assert c.get("/api/library").json()["role"] == "admin" and setup.CODE is None
    assert c.get("/api/setup").json() == {"needed": False}
    # 0.71: a new install gets a list of what's left, and each can be put away
    todo = lambda: {x["id"]: x["done"] for x in c.get("/api/dashboard").json()["todo"] or []}
    assert todo() == {"folders": False, "live": False, "family": False, "away": bool(main.CAST_URL), "apps": False, "info": False}
    assert c.post("/api/setup/checklist", json={"skip": "live"}).status_code == 200 and "live" not in todo() and c.post("/api/setup/checklist", json={"skip": "x"}).status_code == 400
    assert c.post("/api/setup/checklist", json={"skip": "all"}).status_code == 200 and c.get("/api/dashboard").json()["todo"] is None
    assert not c.get("/api/library").json()["menu"]["advanced"] and c.post("/api/account/advanced", json={"on": True}).status_code == 200 and c.get("/api/library").json()["menu"]["advanced"]
    assert TestClient(main.app).post("/api/setup/admin", json={"code": "AAAA-AAAA", "username": "x2x", "password": "long-enough-1"}).status_code == 404
    with db.conn() as d: assert [r["username"] for r in d.execute("SELECT username FROM users")] == ["mum"]
    f = c.get("/api/setup/folders").json()
    assert f["pick"] == {"movies": "Movies", "tv": "TV Shows", "movie4k": "Films 4K"} and f["loose"] == 1
    assert {x["folder"]: (x["films"], x["shows"]) for x in f["found"]} == {"Movies": (2, 0), "TV Shows": (0, 1), "Films 4K": (1, 0)}
    assert c.post("/api/setup/folders", json={"pick": {"movies": "Nope"}}).status_code == 400
    assert c.post("/api/setup/folders", json={"pick": {"movies": "Movies", "tv": "Movies"}}).status_code == 400
    assert c.post("/api/setup/folders", json={"pick": {"movies": "../etc"}}).status_code == 400
    assert c.post("/api/setup/folders", json={"pick": {"movies": "Movies", "tv": "TV Shows", "movie4k": "", "tv4k": ""}}).status_code == 200
    for _ in range(100):                     # the page started a scan of its own
        if library.scan(): break
        time.sleep(0.05)
    t = c.get("/api/library").json()["titles"]; assert sorted(x["title"] for x in t) == ["Alpha", "Beta", "Gamma"]
    assert settings.libs_on() == ["movies", "tv"] and settings.get("folders") == {"movies": "Movies", "tv": "TV Shows"}
    from tellynest import plex
    assert plex.where(f"{library.MEDIA}/Movies/Alpha (2020)/Alpha (2020).mkv") == [("film:name:alpha:2020", 0, 0)]


def test_setup_code_tries_are_limited(fresh):
    c = TestClient(main.app)
    for _ in range(5): c.post("/api/setup/admin", json={"code": "AAAA-AAAA", "username": "mum", "password": "long-enough-1"})
    r = c.post("/api/setup/admin", json={"code": fresh.CODE, "username": "mum", "password": "long-enough-1"}); assert r.status_code == 400 and "Too many" in r.json()["detail"]


def test_no_setup_on_a_server_with_people(web):
    from tellynest import setup
    setup.start(); assert setup.CODE is None and web.get("/api/setup").json() == {"needed": False}
    assert TestClient(main.app).post("/api/setup/admin", json={"code": "", "username": "evil", "password": "long-enough-1"}).status_code == 404
    assert web.get("/api/dashboard").json()["todo"] is None                      # a server from before 0.71 never gets the list
    k = person("kid", "correct-horse2"); assert k.post("/api/account/advanced", json={"on": True}).status_code == 403 and k.post("/api/setup/checklist", json={"skip": "all"}).status_code == 403
    k = person("kid", "correct-horse2"); assert k.get("/api/setup/folders").status_code == 403 and k.get("/api/settings/arrs").status_code == 403
    tv, _, _ = pair(web); assert tv.get("/api/settings/arrs").status_code == 403
    assert web.get("/api/settings/arrs", headers={"X-Tellynest-Outside": "1"}).status_code == 404


@pytest.fixture
def fake_arr():
    import http.server, threading
    seen = []
    film = {"id": 5, "title": "Test Film", "year": 2020, "tmdbId": 1, "hasFile": True, "path": "/data/movies/Test Film (2020) {tmdb-1}", "overview": "A film for tests.",
            "genres": ["Drama"], "ratings": {"imdb": {"value": 7.25}}, "certification": "PG", "runtime": 1, "images": [],
            "movieFile": {"id": 9, "path": "/data/movies/Test Film (2020) {tmdb-1}/Test Film (2020) [WEBDL-1080p][h264].mkv"}}
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def answer(self, body, code=200):
            b = json.dumps(body).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(b)
        def do_GET(self):
            seen.append(("GET", self.path))
            if self.headers.get("X-Api-Key") != "k" * 32: return self.answer({}, 401)
            p = self.path.split("?")[0]
            if p == "/api/v3/system/status": return self.answer({"appName": "Radarr", "version": "6.0"})
            if p == "/api/v3/queue": return self.answer({"records": [{"movie": film, "status": "downloading", "size": 100, "sizeleft": 25, "timeleft": "00:05:00", "downloadId": "d1"}]})
            if p == "/api/v3/wanted/missing": return self.answer({"records": []})
            if p == "/api/v3/movie": return self.answer([film])
            if p == "/api/v3/history/movie": return self.answer([{"id": 3, "eventType": "grabbed", "downloadId": "d0", "date": "2026-01-01", "sourceTitle": "Bad.Release"},
                                                                 {"id": 4, "eventType": "downloadFolderImported", "downloadId": "d0", "date": "2026-01-02"}])
            self.answer({}, 404)
        def do_POST(self):
            seen.append(("POST", self.path, self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode())); self.answer({})
        def do_DELETE(self):
            seen.append(("DELETE", self.path)); self.answer({})
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}", seen
    s.shutdown()


def test_radarr_from_inside_the_container(web, fake_arr):
    from tellynest import arrs, reports
    url, seen = fake_arr
    assert web.post("/api/settings/arrs/test", json={"kind": "movies", "url": url, "key": "k" * 32}).json()["ok"] is True
    assert web.post("/api/settings/arrs/test", json={"kind": "tv", "url": url, "key": "k" * 32}).json() == {"ok": False, "said": "That's Radarr, not Sonarr."}
    assert web.post("/api/settings/arrs/test", json={"kind": "movies", "url": url, "key": "j" * 32}).json()["ok"] is False
    assert web.post("/api/settings/arrs/test", json={"kind": "movies", "url": "file:///etc/passwd", "key": "k" * 32}).status_code == 400
    assert web.post("/api/settings/arrs", json={"change": {"movies": {"url": url, "key": "short"}}}).status_code == 400
    d = web.post("/api/settings/arrs", json={"change": {"movies": {"url": url, "key": "k" * 32}}}).json()
    assert d["arrs"]["movies"] == {"name": "Radarr", "app": "radarr", "url": url, "key": True} and "k" * 32 not in json.dumps(web.get("/api/settings/arrs").json())
    assert os.stat(os.path.join(db.DATA, "arrs.json")).st_mode & 0o777 == 0o600
    web.post("/api/settings/arrs", json={"change": {"movies": {"url": url, "key": ""}}}); assert arrs.load()["movies"]["key"] == "k" * 32       # empty key keeps it
    arrs.queue_once(arrs._arrs())
    q = json.load(open(os.path.join(db.DATA, "queue.json"))); assert q["items"][0]["key"] == "film:tmdb:1" and q["items"][0]["left"] == 25
    assert arrs.details_once(arrs._arrs()) == 1
    _, film = ids(web); assert web.get(f"/api/title/{film}").json()["overview"] == "A film for tests."
    with db.conn() as c: fid = c.execute("SELECT id FROM files WHERE root='movies' AND path LIKE '%h264].mkv'").fetchone()["id"]
    rid = web.post("/api/report", json={"file": fid, "reason": "picture"}).json()["id"]
    assert web.post(f"/api/reports/{rid}/act", json={"what": "replace"}).status_code == 200
    seen.clear(); arrs.fixes_once(arrs._arrs())
    assert ("DELETE", "/api/v3/moviefile/9") in seen and any(x[:2] == ("POST", "/api/v3/history/failed/3") for x in seen) and any('"MoviesSearch"' in x[2] for x in seen if x[0] == "POST" and x[1] == "/api/v3/command")
    with db.conn() as c: assert c.execute("SELECT state FROM fixjobs").fetchone()["state"] == "done"


def test_the_uk_age_rating_wins_over_radarrs(web, fake_arr):
    from tellynest import arrs
    url, _ = fake_arr
    web.post("/api/settings/arrs", json={"change": {"movies": {"url": url, "key": "k" * 32}}})
    _, film = ids(web); uk = os.path.join(db.DATA, "tmdb.json")
    def rated():
        arrs.details_once(arrs._arrs()); d = web.get(f"/api/title/{film}").json(); return d["cert"], d["overview"], d["rating"]
    try:
        assert rated() == ("PG", "A film for tests.", 7.2)                                # no server job: Radarr's own
        with open(uk, "w") as f: json.dump({"film:tmdb:1": {"cert": "15", "overview": "", "runtime": None, "rating": 9.9}, "film:tmdb:2": {"cert": "18"}, "x": None}, f)
        assert rated() == ("15", "A film for tests.", 7.2)                                # the UK one, and nothing emptied
        assert "film:tmdb:2" not in json.load(open(os.path.join(db.DATA, "metadata.json")))["titles"]
        with open(uk, "w") as f: f.write("{half")
        assert rated()[0] == "PG"                                                         # a broken file never stops the rest
    finally:
        if os.path.exists(uk): os.remove(uk)


def test_the_next_episode_of_a_series():
    from tellynest import arrs
    ep = lambda season, when: {"seasonNumber": season, "airDateUtc": when}
    assert arrs._next([ep(1, "2001-01-01T20:00:00Z"), ep(2, "2999-05-02T20:00:00Z"), ep(2, "2999-04-25T20:00:00Z"), ep(0, "2998-01-01T20:00:00Z"), ep(3, None), {}]) == "2999-04-25"
    assert arrs._next([ep(1, "2001-01-01T20:00:00Z")]) is None and arrs._next([]) is None


def test_server_jobs_and_container_jobs_never_both_run(web, fake_arr):
    from tellynest import arrs
    url, seen = fake_arr
    open(os.path.join(db.DATA, "host-jobs"), "w").close()
    assert web.post("/api/settings/arrs", json={"change": {"movies": {"url": url, "key": "k" * 32}}}).status_code == 403
    assert web.post("/api/settings/arrs/test", json={"kind": "movies", "url": url, "key": "k" * 32}).status_code == 403
    assert web.get("/api/settings/arrs").json()["host"] is True and not os.path.exists(os.path.join(db.DATA, "arrs.json"))
    stop = threading.Event(); t = threading.Thread(target=arrs.run_forever, args=(stop,)); t.start(); t.join(2)
    assert not t.is_alive() and seen == []                       # returned at once, asked nothing
    os.remove(os.path.join(db.DATA, "host-jobs"))
    stop = threading.Event(); t = threading.Thread(target=arrs.run_forever, args=(stop,)); t.start(); time.sleep(0.5)
    assert t.is_alive() and seen == [] and not os.path.exists(os.path.join(db.DATA, "queue.json"))       # no arrs.json: waits, asks nothing
    stop.set(); arrs._soon.set(); t.join(2); assert not t.is_alive()


# ---------- 0.54: boxing and UFC, and pictures on live sport cards ----------
def test_which_guide_entries_are_fights():
    yes = {"Live Boxing: Joshua v Fury": "Boxing: Joshua v Fury", "UFC 326: Holloway vs Oliveira 2": "UFC 326: Holloway vs Oliveira 2", "🥊 [MMA] Bellator MMA": "Bellator MMA",
           "ONE Fight Night 42: Mann vs. Dzhabrailov": "ONE Fight Night 42: Mann vs. Dzhabrailov", "BKFC: Knuckle Up": "BKFC: Knuckle Up", "PFL": "PFL"}
    for t, want in yes.items(): assert live.fight_title(t) == want, t
    for t in ("Unboxing Things", "UFC Unfiltered", "UFC Year of the Fighter", "Boxing Day", "Pre-Boxing Day Sale", "UFC Channel", "Boxing TV", "The Great Christmas Light Fight",
              "Emma: Natural Relief", "UFC Fight Flashback", "Pfl Vault", "Boxing News", "UFC 326 Weigh-ins", "Fight Network", "Fightland"):
        assert live.fight_title(t) is None, t
    assert live.fight_title("Usyk v Dubois", "Sports, Boxing") == "Usyk v Dubois" and live.fight_title("Usyk v Dubois", "Sports") is None
    assert live.is_live("Live Boxing") and not live.is_live("UFC 326") and live.is_live("UFC 326", "Live from Las Vegas")


def test_fights_and_pictures_on_live_sport(web, tuner, monkeypatch):
    from tellynest import livepics
    n = int(time.time())
    with db.conn() as c:
        c.executemany("INSERT INTO live_channels VALUES(?,?,?,?,?,?)", [(20, 20, "401", "Sky Sports Main Event", "Sky Sports", "https://logo/sky.png"), (24, 24, "405", "Dave", "Other", ""),
                                                                          (26, 26, "407", "DAZN 1", "", "https://logo/dazn.png")])
        P = lambda ch, a, b, t, sub="", icon="", cat="": c.execute("INSERT INTO live_prog(channel, start, stop, title, sub, descr, icon, cat) VALUES(?,?,?,?,?,?,?,?)", (ch, n + a, n + b, t, sub, "", icon, cat))
        P(20, -600, 3000, "Live World Darts Championship", icon="https://img/darts.jpg"); P(26, 3600, 9000, "Live Boxing: Usyk v Dubois", cat="Sports, Boxing", icon="file:///etc/passwd")
        P(24, 86400, 90000, "UFC 326: Holloway vs Oliveira 2", cat="Sports"); P(24, 90000, 93600, "UFC Unfiltered"); P(24, 2 * 86400, 2 * 86400 + 600, "Usyk v Dubois", cat="Sports, Boxing")
    ev = web.get("/api/live/sport").json()["events"]
    got = {e["name"]: (e["kind"], e["fight"], e["live"]) for e in ev}
    assert got == {"World Darts Championship": ("Darts", False, True), "Boxing: Usyk v Dubois": ("Boxing and UFC", True, True),
                   "UFC 326: Holloway vs Oliveira 2": ("Boxing and UFC", True, False), "Usyk v Dubois": ("Boxing and UFC", True, False)}   # any channel, live or a replay
    assert all(e["pic"] is None for e in ev) and ev[0]["logo"] == "https://logo/sky.png"         # nothing made yet: the channel's logo meanwhile
    with db.conn() as c: assert [r["url"] for r in c.execute("SELECT url FROM live_pics")] == ["https://img/darts.jpg"]       # only http(s) addresses are fetched
    # the small copy: a real picture, made smaller; anything else is refused
    big = os.path.join(db.DATA, "big.png"); subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720", "-frames:v", "1", big], check=True)
    monkeypatch.setattr(livepics, "_get", lambda url: open(big, "rb").read() if url.endswith("darts.jpg") else (_ for _ in ()).throw(ValueError("not a picture")))
    assert livepics.once() == 1
    ev = web.get("/api/live/sport").json()["events"]; assert ev[0]["pic"].startswith("/api/live/pic/")
    r = web.get(ev[0]["pic"]); assert r.status_code == 200 and r.content[:3] == b"\xff\xd8\xff"
    w = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width", "-of", "csv=p=0", livepics.path(ev[0]["pic"].rsplit("/", 1)[1])], capture_output=True, text=True).stdout.strip()
    assert w == "320"
    assert web.get("/api/live/pic/../../etc").status_code == 404 and web.get("/api/live/pic/" + "0" * 20).status_code == 404
    with db.conn() as c: c.execute("UPDATE users SET live=0 WHERE username='kid'")
    assert person("kid", "correct-horse2").get(ev[0]["pic"]).status_code == 403
    # Sportarr's picture comes first, then the guide's; a league poster when there's none
    json.dump({"events": [{"name": "Usyk v Dubois", "date": time.strftime("%Y-%m-%d", time.localtime(n + 2 * 86400)), "pic": "https://sportarr/usyk.jpg"}],
               "leagues": {"UFC": "https://sportarr/ufc.jpg"}}, open(os.path.join(db.DATA, "sport_events.json"), "w"))
    web.get("/api/live/sport")
    with db.conn() as c: urls = {r["url"] for r in c.execute("SELECT url FROM live_pics")}
    assert {"https://sportarr/usyk.jpg", "https://sportarr/ufc.jpg"} <= urls
    # not asked for in 30 days: removed
    p = livepics.path(ev[0]["pic"].rsplit("/", 1)[1])
    with db.conn() as c: c.execute("UPDATE live_pics SET used=used-31*86400")
    livepics.once(); assert not os.path.exists(p)
    with db.conn() as c: assert c.execute("SELECT COUNT(*) FROM live_pics").fetchone()[0] == 0


def test_guide_pictures_and_categories_are_read():
    import io
    xml = ('<tv><programme start="20990101100000 +0000" stop="20990101110000 +0000" channel="tk7"><title>Live Boxing</title><category>Sports</category>'
           '<category>Boxing</category><icon src="https://img/x.jpg"/></programme><programme start="20990101110000 +0000" stop="20990101120000 +0000" channel="tk7">'
           '<title>Other</title><icon src="javascript:alert(1)"/></programme></tv>')
    got = list(live.parse_guide(io.BytesIO(xml.encode()), {7: "Seven"}, __import__("calendar").timegm((2099, 1, 1, 9, 0, 0, 0, 0, 0))))
    assert [(g[3], g[6], g[7]) for g in got] == [("Live Boxing", "https://img/x.jpg", "Sports, Boxing"), ("Other", "", "")]


# ---------- 0.55: sport recordings go after a while ----------
def test_sport_recordings_go_after_a_while(web, rec):
    n = int(time.time()); day = 86400
    rows = ((1, "Sky Sports Main Event", "Live Premier League: Arsenal v Spurs", "done", 31), (2, "Sky Sports Main Event", "Live Premier League: Leeds v Hull", "done", 31),
            (3, "BBC One", "EastEnders", "done", 400), (4, "DAZN 1", "UFC 326: Holloway vs Oliveira 2", "done", 31), (5, "Sky Sports Arena", "Live Darts", "recording", 31),
            (6, "Sky Sports Main Event", "Live Darts Final", "done", 31), (7, "Sky Sports Mix", "Live Snooker: UK Championship", "done", 28), (8, "Sky Sports Golf", "Live Golf", "done", 31))
    with db.conn() as c:
        for i, ch, title, status, age in rows:
            if i != 8: (rec / f"{i}.mkv").write_text("x")
            c.execute("INSERT INTO recordings(id,username,channel,chname,title,sub,descr,start,stop,status,path,size) VALUES(?,'boss',?,?,?,'','',?,?,?,?,1000)",
                      (i, i, ch, title, n - age * day - 60, n - age * day, status, f"{i}.mkv" if i != 8 else "../outside.mkv"))
    (rec.parent / "outside.mkv").write_text("x")
    recorder.flag_old()
    with db.conn() as c: assert [r["id"] for r in c.execute("SELECT id FROM recordings WHERE sport=1 ORDER BY id")] == [1, 2, 4, 5, 6, 7, 8]      # not EastEnders
    assert recorder.is_sport("Usyk v Dubois", "Channel 5", "Sports, Boxing") and not recorder.is_sport("Live at the Apollo", "Dave")
    assert web.post("/api/settings", json={"sport_keep": 45}).status_code == 400
    items = {r["id"]: r for r in web.get("/api/recordings").json()["items"]}
    assert items[7]["deletes"] == n - 28 * day + 30 * day and items[3]["deletes"] is None and items[5]["deletes"] is None and items[1]["sport"] is True
    k = person("kid", "correct-horse2"); assert k.post("/api/recordings/2/keep", json={"keep": True}).status_code in (403, 404)
    assert web.post("/api/recordings/2/keep", json={"keep": True}).json()["kept"] is True
    assert recorder.warn() == 5 and recorder.warn() == 0                                                     # once each: not the kept one, the non-sport one or the one recording
    with db.conn() as c: t = c.execute("SELECT text FROM notices WHERE key='rec:7'").fetchone()["text"]
    assert "Snooker" in t and "Keep" in t
    s = media.Session("boss", {"id": -6}, None, "copy", 0, 0, None, 0); media.sessions["x"] = s
    try: assert recorder.sport_tidy() == 2
    finally: media.sessions.pop("x")
    assert sorted(os.listdir(rec)) == ["2.mkv", "3.mkv", "5.mkv", "6.mkv", "7.mkv"] and (rec.parent / "outside.mkv").exists()     # kept, not sport, recording, playing, not yet, outside
    gone = web.get("/api/settings/activity").json()["deleted"]; assert sorted(r["rid"] for r in gone) == [1, 4] and gone[0]["who"] == "boss"
    web.post("/api/settings", json={"sport_keep": 0}); assert recorder.sport_tidy() == 0 and (rec / "6.mkv").exists()
    web.post("/api/settings", json={"sport_keep": 7}); assert recorder.sport_tidy() == 2 and sorted(os.listdir(rec)) == ["2.mkv", "3.mkv", "5.mkv"]
    web.post("/api/recordings/2/keep", json={"keep": False}); assert recorder.sport_tidy() == 1 and not (rec / "2.mkv").exists()
    settings.save({"dvr": {"keep": 30, "late": 0}}); web.post("/api/recordings/3/keep", json={"keep": True}); recorder.tidy(); assert (rec / "3.mkv").exists()    # Keep holds against the old setting too


# ---------- 0.56: search every IPTV channel from the Sports page ----------
def test_event_channel_names_are_read():
    from tellynest import chansearch as cs
    from datetime import datetime
    from zoneinfo import ZoneInfo
    assert cs.event_name("(UK) (Dazn 004) | NHL.TV | Blues @ Capitals (2026 12 20 00:00:15)") == "Blues @ Capitals"
    assert cs.event_name("EPL 01: Chelsea vs Aston Villa (12.21 3:00PM ET)") == "Chelsea vs Aston Villa"
    assert cs.event_name("NHL: Dallas vs Winnipeg @ Dec 20 5:00 PM :Sportsnet+ 18") == "Dallas vs Winnipeg"
    assert cs.event_name("DAZN CA 17: UFC 335: Weigh In (12.11 8:00PM ET)").startswith("UFC 335")
    now = datetime(2026, 12, 20, 12, tzinfo=ZoneInfo("Europe/London")).timestamp()
    uk = lambda *a: datetime(*a, tzinfo=ZoneInfo("Europe/London")).timestamp()
    assert cs._when("(UK) (Dazn 004) | NHL.TV | Blues @ Capitals (2026 12 20 00:00:15)", now) == uk(2026, 12, 20, 0, 0)
    assert cs._when("EPL 08: Coventry City FC vs. Aston Villa | Sunday, 13 December 2026 16:30", now) == uk(2026, 12, 13, 16, 30) and cs._when("X | 31 February 2026 15:00", now) is None
    assert cs._when("EPL 01: Chelsea vs Aston Villa (12.21 3:00PM ET)", now) == uk(2026, 12, 21, 20, 0)          # 3 pm Eastern = 8 pm here
    assert cs._when("NHL: Dallas vs Winnipeg @ Dec 20 5:00 PM :Sportsnet+ 18", now) == uk(2026, 12, 20, 22, 0) and cs._when("Sky Sports Main Event", now) is None
    assert [cs.country(n) for n in ("(UK) (Dazn 004) | x", "US (ESPN+ 338) | NBA", "UK: Sky Sports Main Event FHD", "Chelsea")] == ["UK", "US", "UK", ""]
    assert [cs.quality(n) for n in ("Sky Sports 4K", "TNT Sports 1 FHD", "BBC One HD", "Dave SD", "Chelsea")] == ["4K", "FHD", "HD", "SD", ""]
    n = cs._norm; assert cs._same(n("Knicks vs. Cavaliers"), n("Live NBA: Knicks @ Cavaliers")) and cs._same(n("New York Knicks at Cleveland Cavaliers - NBA Basketball"), n("Knicks v Cavaliers"))
    assert not cs._same(n("Chelsea v Aston Villa"), n("Retro EFL Cup 15: Chelsea v Spurs")) and not cs._same(n("Chelsea"), n("Chelsea v Spurs")) and cs.country("MSG", "USA | Sports") == "US"
    assert cs._when("US (Peacock 056) | Knicks vs. Cavaliers (2026 12 21 18:30:10)", now, "US") == uk(2026, 12, 21, 23, 30) and cs.EMPTY.search("EPL 10: No Event Scheduled")


@pytest.fixture
def addon_db(web, tmp_path, monkeypatch):
    """A small Live TV add-on database: 4 channels for one match (2 switched off, one an event channel) and an unrelated one"""
    from tnlive import config as tconf, db as tdb
    monkeypatch.setattr(tconf, "DATA", tmp_path); monkeypatch.setattr(tconf, "DB_PATH", tmp_path / "tuner.db"); tdb.init()
    monkeypatch.setattr(live, "builtin", lambda: True); monkeypatch.setattr(live, "playlist_url", lambda: "http://127.0.0.1:1/o/K/playlist.m3u")
    n = int(time.time()); n -= n % 60
    from datetime import datetime
    from zoneinfo import ZoneInfo
    et = datetime.fromtimestamp(n + 3600, ZoneInfo("America/New_York")); when = f"({et.month}.{et.day} {et.hour % 12 or 12}:{et.minute:02d}{'PM' if et.hour >= 12 else 'AM'} ET)"
    with tdb.conn() as c:
        c.execute("INSERT INTO sources(id,name,kind,url,username,password) VALUES(1,'MyProvider','xtream','http://prov.example','LOGINUSER','LOGINPASS')")
        c.execute("INSERT INTO epg_sources(id,name,url) VALUES(1,'Guide','http://g')")
        chans = ((11, "US: NBC Sports HD", 1, "nbc"), (12, "UK: Sky Sports Premier League FHD", 1, "skypl"), (13, "UK: Sky Sports Premier League SD", 0, "skypl2"),
                 (14, "EPL 01: Chelsea vs Aston Villa " + when, 0, None), (15, "UK: BBC One HD", 1, "bbc1"), (16, "No streams: Chelsea TV", 0, None))
        for cid, name, on, xml in chans:
            c.execute("INSERT INTO channels(id,name,enabled,epg_source_id,epg_xml_id,created) VALUES(?,?,?,?,?,0)", (cid, name, on, 1 if xml else None, xml))
            if cid != 16:
                c.execute("INSERT INTO streams(id,source_id,ext_id,name,url) VALUES(?,1,?,?,?)", (cid, str(cid), name, f"http://prov.example/live/LOGINUSER/LOGINPASS/{cid}.ts"))
                c.execute("INSERT INTO channel_streams(channel_id,stream_id) VALUES(?,?)", (cid, cid))
        for xml in ("nbc", "skypl", "skypl2"):
            c.execute("INSERT INTO programmes(source_id,xml_id,start,stop,title,sub_title,category) VALUES(1,?,?,?,?,'Premier League','Sport')", (xml, n + 3600, n + 9000, "Live: Chelsea v Aston Villa"))
        c.execute("INSERT INTO programmes(source_id,xml_id,start,stop,title) VALUES(1,'bbc1',?,?,'Chelsea Flower Show')", (n + 8 * 86400, n + 8 * 86400 + 3600))     # too far ahead
        c.execute("INSERT INTO programmes(source_id,xml_id,start,stop,title) VALUES(1,'bbc1',?,?,'Match of the Day: Chelsea')", (n - 7200, n - 3600))                 # finished
    with db.conn() as c:                                  # the player's own list: the switched-on ones, one hidden by the admin
        for cid, name, *_ in chans[:2] + chans[4:5]:
            c.execute("INSERT OR REPLACE INTO live_channels(id, ord, num, name, grp, logo) VALUES(?,?,?,?,'Sport','')", (cid, cid, str(cid), name))
    settings.save({"hidden": [11]})
    yield n
    from tellynest import chansearch; chansearch._last.clear(); chansearch._grants.clear()


def test_search_every_channel(web, addon_db):
    from tellynest import chansearch
    n = addon_db
    r = web.get("/api/live/search", params={"q": "chelsea"}); d = r.json()
    assert r.status_code == 200 and d["all"] is True and "LOGIN" not in r.text and "prov.example" not in r.text
    names = [e["name"] for e in d["events"]]; assert names == ["Live: Chelsea v Aston Villa"], names          # guide + event channel in one; not too far ahead, not finished, not without streams
    e = d["events"][0]; assert e["start"] == n + 3600
    assert [(c["id"], c["country"], c["quality"], c["guide"], c["mine"]) for c in e["channels"]] == [
        (12, "UK", "FHD", True, True), (13, "UK", "SD", True, False), (11, "US", "HD", True, False), (14, "", "", False, False)]       # your list, then UK, then the best picture
    assert web.get("/api/live/search", params={"q": "chelsea"}).status_code == 429                         # one a second
    chansearch._last.clear(); assert web.get("/api/live/search", params={"q": "ch"}).status_code == 400
    # someone else: only the channels in the list
    p = person("kid", "correct-horse2"); d = p.get("/api/live/search", params={"q": "chelsea"}).json()
    assert d["all"] is False and [c["id"] for e in d["events"] for c in e["channels"]] == [12]
    # switched off: only an admin may open one, and only then (or with a booked recording) will the add-on stream it
    from tnlive import addon
    assert addon.EXTRA is chansearch.extra_ok and not chansearch.extra_ok(13)
    assert p.post("/api/live/13/play", json={}).status_code == 415
    ch = chansearch.addon_channel(13); assert ch["name"] == "UK: Sky Sports Premier League SD" and "url" not in ch
    with pytest.raises(media.CantPlay): live.start("kid", 13, "auto")
    chansearch.grant(13); assert chansearch.extra_ok(13) and addon._visible(addon._profile()["id"], 13) and not addon._visible(addon._profile()["id"], 16)
    chansearch._grants.clear(); assert not addon._visible(addon._profile()["id"], 13)
    p = chansearch.addon_programme(13, n + 3600); assert p["title"] == "Live: Chelsea v Aston Villa" and p["name"].startswith("UK: Sky")


# ---------- 0.57: My sports ----------
def _league_files():
    L = [("lg-000001", "English Premier League", "Soccer", True), ("lg-000188", "PDC Darts", "Darts", False), ("lg-000079", "UFC", "Combat", False), ("lg-000081", "Boxing", "Combat", False), ("lg-000030", "NBA", "Basketball", True),
         ("lg-000097", "Australian Big Bash League", "Cricket", True), ("lg-000096", "Indian Premier League", "Cricket", True), ("lg-000003", "Scottish Premier League", "Soccer", True), ("lg-000486", "English Womens Super League", "Soccer", True),
         ("lg-000700", "Zambia Super League", "Soccer", True), ("bad", "Nope", "Soccer", True)]
    json.dump({"at": 1, "leagues": [{"id": a, "name": b, "sport": c, "badge": "https://sportarr.net/x.png" if a != "lg-000079" else "javascript:1", "teams": d} for a, b, c, d in L]}, open(os.path.join(db.DATA, "leagues.json"), "w"))
    T = {"lg-000001": ["Arsenal", "Manchester City", "Manchester United", "Leeds United", "Tottenham Hotspur", "Wolverhampton Wanderers", "West Ham United", "Reading"], "lg-000030": ["Detroit Pistons", "Oklahoma City Thunder"],
         "lg-000097": ["Sydney Sixers", "Sydney Thunder", "Melbourne Renegades"]}
    json.dump({k: {"at": 1, "teams": [{"name": t, "badge": ""} for t in v]} for k, v in T.items()}, open(os.path.join(db.DATA, "league_teams.json"), "w"))


def test_my_sports_matching(web):
    from tellynest import mysports
    _league_files()
    def who(follows, name, kind, sub="", descr=""): return mysports.matcher(follows)({"name": name, "sub": sub, "descr": descr, "kind": kind})
    f = lambda i, *t: mysports.follow([], i, list(t))
    pl, ars = f("lg-000001"), f("lg-000001", "Arsenal")
    for t in ("Premier League: Leeds v Arsenal", "PL: Leeds v Arsenal", "MNF: Leeds v Spurs", "EPL Football"): assert who(pl, t, "Football") == ["English Premier League"], t
    for t, k in (("Premier League Darts", "Darts"), ("Scottish Premier League: Hearts v Celtic", "Football"), ("Indian Premier League", "Cricket"), ("EFL: Hull v Derby", "Football"), ("Women's Premier League", "Football")): assert not who(pl, t, k), t
    assert who(ars, "FA Cup: Arsenal v Hull", "Football") and who(ars, "Premier League", "Football", "Leeds United v Arsenal")                 # the team, in any competition
    assert not who(ars, "Premier League: Leeds v Spurs", "Football", "", "Arsenal could go top if Spurs lose") and not who(ars, "WSL: Arsenal v Chelsea", "Football")
    assert who(ars, "Premier League", "Football", "", "Arsenal face Leeds at the Emirates") and not who(ars, "Premier League", "Football", "", "Leeds face Spurs in London")
    assert who(ars, "Premier League Football", "Football")                                         # it doesn't say who's playing: better shown than missed
    assert not who(ars, "Arsenal v Leeds", "Darts")
    for team, ok, no in (("Manchester United", "PL: Man Utd v Spurs", "PL: Man City v Spurs"), ("Leeds United", "PL: Leeds v Spurs", "PL: Newcastle United v Spurs"), ("Tottenham Hotspur", "PL: Spurs v Leeds", "PL: Leeds v Hull"),
                         ("Wolverhampton Wanderers", "PL: Wolves v Leeds", "PL: Bolton Wanderers v Hull"), ("West Ham United", "PL: West Ham v Leeds", "PL: West Brom v Leeds"), ("Manchester City", "PL: Manchester City v Hull", "PL: Manchester Derby v Hull")):
        assert who(f("lg-000001", team), ok, "Football"), team
        assert not who(f("lg-000001", team), no, "Football"), team
    assert who(f("lg-000030", "Detroit Pistons"), "NBA: Pistons @ Thunder", "NBA") and not who(f("lg-000030", "Detroit Pistons"), "NBA: Mavericks @ Warriors", "NBA")
    assert who(f("lg-000097", "Sydney Sixers"), "BBL Sydney.S v Melbourne.R", "Cricket") and not who(f("lg-000097", "Sydney Sixers"), "BBL Hobart.H v Sydney.T", "Cricket") and who(f("lg-000097"), "Big Bash", "Cricket")
    assert who(f("lg-000081"), "Usyk v Dubois", "Boxing and UFC") and not who(f("lg-000081"), "UFC 326: Holloway vs Oliveira", "Boxing and UFC") and who(f("lg-000079"), "UFC 326", "Boxing and UFC")
    assert who(f("lg-000188"), "World Darts Championship", "Darts") and who(f("lg-000700"), "Zambia Super League", "Football") and not who(f("lg-000700"), "Super League: Basel v Zurich", "Football")
    assert who(f("lg-000486"), "WSL: Arsenal v Chelsea", "Football") and live.sport_title("Live Big Bash [NEW]") == "Big Bash"
    assert mysports.matcher([])({"name": "x", "kind": "Football"}) == [] and mysports.clean([{"id": "x"}, 3, {"id": "lg-000001"}]) == []


def test_following_leagues(web, tuner, monkeypatch):
    from tellynest import mysports as _ms; monkeypatch.setattr(_ms, "_own", {"leagues": [], "teams": {}})        # without the built-in list (0.61)
    from tellynest import mysports
    assert web.get("/api/sports/leagues").json()["ready"] is False                                  # no Sportarr list: no Add league button
    assert web.get("/api/live/sport").json()["leagues"] is False
    _league_files(); n = int(time.time())
    with db.conn() as c:
        c.execute("INSERT INTO live_channels VALUES(20,20,'401','Sky Sports Main Event','Sky Sports','')")
        for a, t in ((-600, "Live World Darts Championship"), (3600, "Live PL: Leeds v Arsenal"), (9000, "Live PL: Hull v Derby")):
            c.execute("INSERT INTO live_prog(channel, start, stop, title, sub, descr) VALUES(20,?,?,?,'','')", (n + a, n + a + 1800, t))
    d = web.get("/api/sports/leagues").json(); assert d["leagues"][0]["name"] == "English Premier League" and "Zambia Super League" not in [x["name"] for x in d["leagues"]] and d["total"] == 10
    assert [x["name"] for x in web.get("/api/sports/leagues?q=zambia").json()["leagues"]] == ["Zambia Super League"] and len(web.get("/api/sports/leagues?sport=Cricket").json()["leagues"]) == 2
    assert next(x for x in d["leagues"] if x["name"] == "UFC")["badge"] == ""                       # only https pictures
    assert len(web.get("/api/sports/leagues/lg-000001/teams").json()["teams"]) == 8 and web.get("/api/sports/leagues/lg-999999/teams").status_code == 404
    assert web.get("/api/sports/leagues/lg-000003/teams").json() == {"ready": False, "teams": []}    # not fetched yet: the server is asked, once
    web.get("/api/sports/leagues/lg-000003/teams"); assert json.load(open(os.path.join(db.DATA, "teams-wanted.json"))) == ["lg-000003"]
    assert all(e["mine"] == [] for e in web.get("/api/live/sport").json()["events"])
    r = web.post("/api/sports/mine", json={"id": "lg-000001", "teams": ["Arsenal"]}); assert r.json()["following"][0]["teams"] == ["Arsenal"]
    web.post("/api/account/home", json={"order": [], "hidden": ["soon"]})                             # other choices don't wipe it, and it doesn't wipe them
    d = web.get("/api/live/sport").json(); assert [e["mine"] for e in d["events"]] == [[], ["English Premier League"], []] and d["following"][0]["name"] == "English Premier League" and d["leagues"] is True
    web.post("/api/sports/mine", json={"id": "lg-000001"}); assert [bool(e["mine"]) for e in web.get("/api/live/sport").json()["events"]] == [False, True, True]          # the whole league now
    assert "soon" in web.get("/api/library").json()["menu"]["rows"]["hidden"]
    for bad in ({"id": "lg-999999"}, {"id": "lg-000001", "teams": ["Real Madrid"]}): assert web.post("/api/sports/mine", json=bad).status_code == 400
    k = person("kid", "correct-horse2"); assert k.get("/api/live/sport").json()["following"] == []    # each person has their own
    with db.conn() as c:
        assert c.execute("SELECT COUNT(*) FROM recordings").fetchone()[0] == 0                       # following never books anything
        c.execute("UPDATE users SET live=0 WHERE username='kid'")
    k = person("kid", "correct-horse2")
    for r in (k.get("/api/sports/leagues"), k.get("/api/sports/leagues/lg-000001/teams"), k.post("/api/sports/mine", json={"id": "lg-000001"})): assert r.status_code == 403
    web.post("/api/sports/mine", json={"id": "lg-000001", "remove": True}); assert web.get("/api/live/sport").json()["following"] == []


def test_guide_titles_lose_the_new_mark():
    import io
    from datetime import datetime, timezone
    n = int(time.time()); ts = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime("%Y%m%d%H%M%S +0000")
    x = "<tv>" + "".join(f'<programme channel="tk1" start="{ts(n + i * 60)}" stop="{ts(n + i * 60 + 60)}"><title>{t}</title></programme>' for i, t in enumerate(("Morning Live [NEW]", "[NEW]", "A New Life"))) + "</tv>"
    assert [r[3] for r in live.parse_guide(io.BytesIO(x.encode()), {1: "BBC One"}, n)] == ["Morning Live", "A New Life"]


def test_sports_switched_off(web, tuner):
    d = web.get("/api/live/sport").json(); assert d["off"] == [] and "Cricket" in d["kinds"] and "Boxing and UFC" in d["kinds"]
    assert web.post("/api/sports/off", json={"off": ["Golf", "Cricket", "Golf"]}).json() == {"off": ["Cricket", "Golf"]}
    web.post("/api/account/home", json={"order": [], "hidden": []}); assert web.get("/api/live/sport").json()["off"] == ["Cricket", "Golf"]      # other choices leave it alone
    assert web.post("/api/sports/off", json={"off": ["Tiddlywinks"]}).status_code == 400
    k = person("kid", "correct-horse2"); assert k.get("/api/live/sport").json()["off"] == []                      # just for that person
    with db.conn() as c: c.execute("UPDATE users SET live=0 WHERE username='kid'")
    assert person("kid", "correct-horse2").post("/api/sports/off", json={"off": []}).status_code == 403
    assert web.post("/api/sports/off", json={"off": []}).json() == {"off": []}


# ---------- 0.58: a sports folder for each account ----------
def _sport_guide(n, rows):
    with db.conn() as c:
        c.execute("INSERT OR IGNORE INTO live_channels VALUES(20,20,'401','Sky Sports Main Event','Sky Sports','')")
        for a, b, t in rows: c.execute("INSERT INTO live_prog(channel, start, stop, title, sub, descr) VALUES(20,?,?,?,'','')", (n + a, n + b, t))


def _done(i, user, gb, title="Live PL: Leeds v Hull", hours=2, path=None, sport=1, ch="Sky Sports Main Event"):
    n = int(time.time()) - 86400 - i * 8000
    with db.conn() as c:
        c.execute("INSERT INTO recordings(id,username,channel,chname,title,sub,descr,start,stop,status,path,size,dur,sport) VALUES(?,?,20,?,?,'','',?,?,'done',?,?,?,?)",
                  (i, user, ch, title, n, n + int(hours * 3600), path or f"{i}.mkv", int(gb * 1e9), hours * 3600, sport))


def test_sports_folder_limit(web, rec):
    H = 3600; n = int(time.time()); _sport_guide(n, [(H, 3 * H, "Live PL: Leeds v Arsenal"), (4 * H, 6 * H, "Live PL: Hull v Derby"), (7 * H, 8 * H, "EFL"), (9 * H, 11 * H, "Live PL: Spurs v Hull")])
    settings.save({"dvr": {"early": 0, "late": 0}})
    f = web.get("/api/live/sport").json()["folder"]; assert (f["used"], f["booked"], f["limit"]) == (0, 0, 100 * 10**9) and f["hours"] == 28.6
    assert web.post("/api/people/boss/sport-folder", json={"gb": 10}).status_code == 200
    book = lambda a: web.post("/api/recordings", json={"channel": 20, "start": n + a})
    assert book(H).status_code == 200                                                              # 7 GB of 10
    f = web.get("/api/live/sport").json()["folder"]; assert f["booked"] == 7 * 10**9 and f["items"][0]["status"] == "scheduled"
    r = book(4 * H); assert r.status_code == 400 and "3 GB left of 10" in r.json()["detail"]           # booked games count, so nobody books ten at once
    assert book(7 * H).status_code == 400                                                         # a replay on a sports channel counts too, without "Live" in its name
    _done(499, "boss", 50, title="EastEnders", sport=0, ch="BBC One"); assert web.get("/api/live/sport").json()["folder"]["used"] == 0     # not sport: not in this folder
    web.post(f"/api/recordings/{f['items'][0]['id']}/remove", json={}); assert book(4 * H).status_code == 200         # cancelled: room again
    _done(5000, "boss", 9.5); r = book(9 * H); assert r.status_code == 400 and "full (10 GB)" in r.json()["detail"]
    web.post("/api/people/boss/sport-folder", json={"gb": 0}); assert book(9 * H).status_code == 200 and web.get("/api/live/sport").json()["folder"]["hours"] is None      # no limit
    assert web.get("/api/people").json()["people"][0]["sport"]["used"] == int(9.5e9)
    for bad in (-1, 10001): assert web.post("/api/people/boss/sport-folder", json={"gb": bad}).status_code == 422
    assert web.post("/api/people/nobody/sport-folder", json={"gb": 5}).status_code == 404
    k = person("kid", "correct-horse2"); assert k.post("/api/people/kid/sport-folder", json={"gb": 0}).status_code == 403       # only admins change it
    assert k.get("/api/live/sport").json()["folder"] is None                                        # can't record: no folder shown
    with db.conn() as c: c.execute("UPDATE users SET record=1 WHERE username='kid'")
    f = person("kid", "correct-horse2").get("/api/live/sport").json()["folder"]; assert f["used"] == 0 and f["items"] == [] and f["limit"] == 100 * 10**9         # their own, not anyone else's


def test_sports_folder_size_is_measured(web, rec):
    for i in range(3): _done(600 + i, "boss", 12, hours=2)
    with db.conn() as c: assert recorder._rate(c) == 6e9
    for i in range(3): _done(700 + i, "boss", .1, title="EastEnders", sport=0, ch="BBC One")
    with db.conn() as c: assert recorder._rate(c) == 6e9


def test_series_waits_for_room(web, rec):
    H = 3600; n = int(time.time()); _sport_guide(n, [(H, 3 * H, "Live World Darts Championship"), (20 * H, 22 * H, "Live World Darts Championship")])
    settings.save({"dvr": {"early": 0, "late": 0}}); web.post("/api/people/boss/sport-folder", json={"gb": 10})
    assert web.post("/api/recordings", json={"channel": 20, "start": n + H, "series": True}).status_code == 200; recorder.match_rules()
    q = lambda: [r["status"] for r in web.get("/api/recordings").json()["items"]]
    assert q() == ["scheduled"] and sum("isn't booked" in x["text"] for x in web.get("/api/notices").json()["items"]) == 1        # said once
    web.post("/api/people/boss/sport-folder", json={"gb": 50}); recorder.match_rules(); assert q() == ["scheduled", "scheduled"]


def test_sport_goes_in_its_own_folder(web, rec):
    recorder.make_folders(); assert sorted(os.listdir(rec / "Sport")) == ["boss", "kid"]
    for bad, good in (("../x", "_x"), ("a/b", "a_b"), ("..", "_"), ("sam.b99", "sam.b99")): assert recorder.folder(bad) == "Sport/" + good
    p = on_now(web)[0]; assert web.post("/api/recordings", json={"channel": 7, "start": p["start"]}).status_code == 200
    with db.conn() as c: c.execute("UPDATE recordings SET sport=1")
    ends_in(7); r = wait(web, "done"); assert r["size"] > 0
    files = os.listdir(rec / "Sport" / "boss"); assert len(files) == 1 and files[0].endswith(".mkv") and not [x for x in os.listdir(rec) if x.endswith(".mkv")]
    f = web.get("/api/live/sport").json()["folder"]; assert f["used"] == r["size"] and f["items"][0]["id"] == r["id"]
    assert web.post(f"/api/recordings/{r['id']}/remove", json={}).status_code == 200 and os.listdir(rec / "Sport" / "boss") == [] and web.get("/api/live/sport").json()["folder"]["used"] == 0


def test_full_folder_does_not_start_a_game(web, rec):
    _done(800, "boss", 20); web.post("/api/people/boss/sport-folder", json={"gb": 20}); p = on_now(web)[0]
    web.post("/api/recordings", json={"channel": 7, "start": p["start"]})
    with db.conn() as c: c.execute("UPDATE recordings SET sport=1")
    end = time.time() + 20
    while time.time() < end:
        recorder.tick(); l = [r for r in web.get("/api/recordings").json()["items"] if r["id"] != 800]
        if l and l[0]["status"] == "failed": break
        time.sleep(.1)
    assert l[0]["status"] == "failed" and "full" in l[0]["error"] and any("wasn't recorded" in x["text"] for x in web.get("/api/notices").json()["items"])
    with db.conn() as c: assert c.execute("SELECT status FROM recordings WHERE id=800").fetchone()[0] == "done"         # nothing is deleted to make room


def test_sports_folder_finds_every_recording(web, rec):
    _done(900, "BOSS", 3); _done(901, "boss", 2, title="NFL Football", sport=0); _done(902, "boss", 4, title="UFC 326", ch="Channel 5"); _done(903, "kid", 9)
    with db.conn() as c: c.execute("INSERT INTO users(username, salt, hash, iterations, role, created, parent, display) SELECT 'boss~a', salt, hash, iterations, 'viewer', 0, 'boss', 'A' FROM users WHERE username='boss'")
    _done(904, "Boss~A", 1); f = web.get("/api/live/sport").json()["folder"]
    assert f["used"] == 10 * 10**9 and sorted(x["id"] for x in f["items"]) == [900, 901, 902, 904]      # any capitals, replays, fights anywhere, the account's profiles; nobody else's
    nfl = next(x for x in f["items"] if x["id"] == 901); assert nfl["sport"] is False and nfl["deletes"] is None      # counted, but the daily job still leaves it alone


# ---------- 0.59: two people, one recording ----------
def _recorder(name):
    with db.conn() as c:        # an account like kid's, with the same password
        c.execute("INSERT INTO users(username, salt, hash, iterations, role, created) SELECT ?, salt, hash, iterations, role, 0 FROM users WHERE username='kid' AND NOT EXISTS(SELECT 1 FROM users WHERE username=?)", (name, name))
    person(name, "correct-horse2")
    with db.conn() as c: c.execute("UPDATE users SET record=1, live=1 WHERE username=?", (name,))
    return person(name, "correct-horse2")


def _recs(w): return [r for r in w.get("/api/recordings").json()["items"]]


def test_same_programme_is_recorded_once_and_shared(web, rec):
    k = _recorder("kid"); p = on_now(web)[0]; b = {"channel": 7, "start": p["start"]}
    assert web.post("/api/recordings", json=b).json()["shared"] is None and not on_now(k)[0]["rec"] and _recs(k) == []       # someone else's booking doesn't show...
    r = k.post("/api/recordings", json=b); assert r.status_code == 200 and r.json()["shared"] == "boss" and on_now(k)[0]["rec"]       # ...pressing Record joins it
    assert k.post("/api/recordings", json=b).status_code == 400 and web.post("/api/recordings", json=b).status_code == 400
    with db.conn() as c: assert c.execute("SELECT COUNT(*) FROM recordings").fetchone()[0] == 1
    ends_in(7); r = wait(web, "done"); m = _recs(k)[0]; assert m["id"] == r["id"] and m["with"] == ["boss"] and r["with"] == ["kid"] and r["mine"]
    files = lambda: [f for d, _, l in os.walk(rec) for f in l if f.endswith(".mkv")]; assert len(files()) == 1
    d = k.post(f"/api/play/{-r['id']}", json={"quality": "480"}); assert d.status_code == 200, d.text
    k.post(f"/api/progress/{-r['id']}", json={"pos": 40, "dur": 100}); k.post(f"/api/stop/{d.json()['sid']}"); assert _recs(k)[0]["pos"] == 40 and _recs(web)[0]["pos"] == 0       # each their own place
    assert web.post(f"/api/recordings/{r['id']}/remove", json={}).json()["still"] == ["kid"] and len(files()) == 1            # the owner deletes: the other still has it
    m = _recs(k)[0]; assert m["with"] == [] and m["pos"] == 40 and not _recs(web)[0]["mine"]                                  # the admin still sees it, as kid's
    assert k.post(f"/api/recordings/{r['id']}/remove", json={}).json()["still"] == [] and files() == [] and _recs(k) == []     # the last one: the file goes


def test_shared_sport_counts_for_both_and_needs_room(web, rec):
    H = 3600; n = int(time.time()); _sport_guide(n, [(H, 3 * H, "Live PL: Leeds v Arsenal"), (4 * H, 6 * H, "Live PL: Hull v Derby")]); settings.save({"dvr": {"early": 0, "late": 0}})
    k = _recorder("kid"); use = lambda w: w.get("/api/live/sport").json()["folder"]; web.post("/api/people/kid/sport-folder", json={"gb": 10})
    for a in (H, 4 * H): assert web.post("/api/recordings", json={"channel": 20, "start": n + a}).status_code == 200
    assert k.post("/api/recordings", json={"channel": 20, "start": n + H}).json()["shared"] == "boss"
    assert use(k)["booked"] == 7 * 10**9 and use(web)["booked"] == 14 * 10**9 and use(k)["items"][0]["with"] == ["boss"]
    r = k.post("/api/recordings", json={"channel": 20, "start": n + 4 * H}); assert r.status_code == 400 and "left of 10" in r.json()["detail"]       # sharing isn't a way round the limit
    i = use(k)["items"][0]["id"]; assert web.post(f"/api/recordings/{i}/remove", json={}).json()["still"] == ["kid"]
    assert use(k)["booked"] == 7 * 10**9 and use(web)["booked"] == 7 * 10**9
    with db.conn() as c: assert c.execute("SELECT status, username FROM recordings WHERE id=?", (i,)).fetchone()[:] == ("scheduled", "kid")
    assert k.post(f"/api/recordings/{i}/remove", json={}).json()["still"] == [] and use(k)["booked"] == 0
    assert web.post("/api/recordings", json={"channel": 20, "start": n + H}).status_code == 200 and _recs(k) == []            # booked again: not back on kid's list


def test_two_people_follow_the_same_series(web, rec):
    H = 3600; n = int(time.time()); k = _recorder("kid")
    with db.conn() as c:
        for i in range(3): c.execute("INSERT INTO live_prog(channel, start, stop, title, sub, descr) VALUES(7,?,?,'Come Dancing',?,'')", (n + (200 + i) * H, n + (201 + i) * H, f"Week {i}"))
    ask = lambda w: w.post("/api/recordings", json={"channel": 7, "start": n + 200 * H, "series": True}); weeks = lambda w: sorted(r["sub"] for r in _recs(w) if r["mine"] and r["status"] == "scheduled")
    assert ask(web).status_code == 200 and ask(k).status_code == 200
    with db.conn() as c: assert c.execute("SELECT COUNT(*) FROM recordings").fetchone()[0] == 3 and c.execute("SELECT COUNT(*) FROM rec_rules").fetchone()[0] == 2
    assert weeks(web) == weeks(k) == ["Week 0", "Week 1", "Week 2"]
    w1 = next(r["id"] for r in _recs(k) if r["sub"] == "Week 1"); k.post(f"/api/recordings/{w1}/remove", json={}); recorder.match_rules()
    assert weeks(k) == ["Week 0", "Week 2"] and len(weeks(web)) == 3                                    # taken off one list: the series doesn't put it back
    rule = web.get("/api/recordings").json()["rules"]; mine = next(r["id"] for r in rule if r["username"] == "boss")
    assert web.post(f"/api/rules/{mine}/remove", json={}).status_code == 200; recorder.match_rules()
    assert weeks(web) == [] and weeks(k) == ["Week 0", "Week 2"]                                      # boss stops the series: kid's carries on
    assert web.post("/api/people/kid/delete", json={}).status_code == 200
    with db.conn() as c: assert c.execute("SELECT COUNT(*) FROM recordings WHERE status='scheduled'").fetchone()[0] == 0 and c.execute("SELECT COUNT(*) FROM rec_shares WHERE username='kid'").fetchone()[0] == 0


def test_shared_keep_full_folder_and_strangers(web, rec):
    k = _recorder("kid"); s = _recorder("stranger"); _done(950, "boss", 2); (rec / "950.mkv").write_text("x")
    with db.conn() as c: c.execute("INSERT INTO rec_shares VALUES(950,'kid',0)"); c.execute("UPDATE recordings SET start=start-40*86400, stop=stop-40*86400 WHERE id=950")
    for path, body in (("recordings/950/keep", {"keep": True}), ("recordings/950/remove", {}), ("play/-950", {"quality": "480"})): assert s.post("/api/" + path, json=body).status_code == 404
    k.post("/api/recordings/950/keep", json={"keep": True}); web.post("/api/recordings/950/keep", json={"keep": True}); web.post("/api/recordings/950/keep", json={"keep": False})
    b = _recs(web)[0]; assert not b["kept"] and b["held"] and b["deletes"] is None and _recs(k)[0]["kept"]
    recorder.sport_tidy(); assert (rec / "950.mkv").exists()                                          # one of them keeps it: it stays
    k.post("/api/recordings/950/remove", json={}); assert _recs(web)[0]["deletes"]; recorder.sport_tidy(); assert not (rec / "950.mkv").exists()


def test_full_folder_only_drops_that_person(web, rec):
    k = _recorder("kid"); _done(960, "boss", 20); p = on_now(web)[0]; b = {"channel": 7, "start": p["start"]}
    assert web.post("/api/recordings", json=b).status_code == 200 and k.post("/api/recordings", json=b).status_code == 200
    web.post("/api/people/boss/sport-folder", json={"gb": 20})
    with db.conn() as c: c.execute("UPDATE recordings SET sport=1"); c.execute("UPDATE recordings SET stop=? WHERE id<>960", (int(time.time()) + 7,))
    end = time.time() + 40
    while time.time() < end and [r["status"] for r in _recs(k)] != ["done"]: recorder.tick(); time.sleep(.1)
    r = _recs(k)[0]; assert r["status"] == "done" and r["with"] == [] and any("wasn't recorded" in x["text"] for x in web.get("/api/notices").json()["items"])


def test_old_series_table_is_upgraded(web):
    with db.conn() as c:
        c.execute("DROP TABLE rec_rules"); c.execute("CREATE TABLE rec_rules(id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE, channel INTEGER NOT NULL, chname TEXT NOT NULL, title TEXT NOT NULL,\n  UNIQUE(channel, title))")
        c.execute("INSERT INTO rec_rules VALUES(5,'boss',7,'One','Come Dancing')")
    db.init(); db.init()
    with db.conn() as c:
        c.execute("INSERT INTO rec_rules(username,channel,chname,title) VALUES('kid',7,'One','Come Dancing')")
        assert [tuple(r)[:3] for r in c.execute("SELECT * FROM rec_rules")] == [(5, "boss", 7), (6, "kid", 7)]


# ---------- 0.60: the Sports page's banner ----------
def test_sports_banner(web, rec, monkeypatch):
    from tellynest import livepics, sportart
    H = 3600; n = int(time.time()); at = lambda s: {"dateEvent": time.strftime("%Y-%m-%d", time.gmtime(n + s)), "strTime": time.strftime("%H:%M:%S", time.gmtime(n + s))}
    json.dump({"leagues": [{"id": "lg-000081", "name": "Boxing", "sport": "Combat", "badge": "https://b/b.png", "teams": False}, {"id": "lg-000079", "name": "UFC", "sport": "Combat", "badge": "", "teams": False},
                           {"id": "lg-000202", "name": "EFL Cup", "sport": "Soccer", "badge": "", "teams": True}, {"id": "lg-000999", "name": "Marbles", "sport": "Other", "badge": "", "teams": False}]}, open(f"{db.DATA}/leagues.json", "w"))
    json.dump({"lg-000202": {"at": n, "teams": [{"name": "Sheffield Wednesday", "badge": "", "tsdb": "133837"}, {"name": "Hull City", "badge": "", "tsdb": "1"}]}}, open(f"{db.DATA}/league_teams.json", "w"))
    asked, img = [], "https://r2.thesportsdb.com/images/media/"
    def get(path):
        asked.append(path)
        return {"lookupleague.php?id=4445": {"leagues": [{"strLeague": "Boxing", "strFanart1": img + "league/box1.jpg", "strFanart2": "http://192.168.0.1/x.jpg"}]}, "lookupleague.php?id=4443": {"leagues": [{"strLeague": "Cricket", "strFanart1": img + "league/cricket.jpg"}]},
                "eventsnextleague.php?id=4445": {"events": [{"strEvent": "Jake Paul vs C\u00e9dric Doumb\u00e9", "strThumb": img + "event/paul.jpg"} | at(50 * H), {"strEvent": "Old v Gone"} | at(-50 * H), {"strEvent": "Bad"}]},
                "lookupteam.php?id=133837": {"teams": [{"strFanart1": img + "team/sw.jpg"}]}, "eventsnext.php?id=133837": {"events": [{"strEvent": "Burton Albion vs Sheffield Wednesday"} | at(90 * H) | {"strTime": "00:00:00"}]}}.get(path, {})
    monkeypatch.setattr(sportart, "_get", get)
    assert web.get("/api/live/sport").json()["banner"] == [] and sportart.due(n) == ("UFC", "photos")       # follows nothing: no banner, only the stock photos for fights
    for lid, t in (("lg-000202", ["Sheffield Wednesday"]), ("lg-000081", []), ("lg-000079", []), ("lg-000999", [])): assert web.post("/api/sports/mine", json={"id": lid, "teams": t}).status_code == 200
    while (job := sportart.due(n)) and len(asked) < 20: sportart.fetch(*job, n)
    assert len(asked) == len(set(asked)) and "eventsnextleague.php?id=4443" not in asked and sportart.due(n) is None and sportart.due(n + 13 * H)[1] == "next"
    b = web.get("/api/live/sport").json()["banner"]
    assert [(x["title"], x["league"]) for x in b] == [("Burton Albion vs Sheffield Wednesday", "Sheffield Wednesday"), ("Jake Paul vs C\u00e9dric Doumb\u00e9", "Boxing"), ("UFC", "UFC"), ("Marbles", "Marbles")]
    assert not b[0]["timed"] and b[1]["timed"] and b[1]["channels"] == [] and b[2]["start"] == 0 and all(x["pic"] is None for x in b)
    with db.conn() as c: assert {r["url"] for r in c.execute("SELECT url FROM live_pics WHERE wide=1")} == {img + x for x in ("team/sw.jpg", "event/paul.jpg", "league/box1.jpg")}      # not the cricket photo (another league's number), nor an address elsewhere
    big = os.path.join(db.DATA, "big.png"); subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1920x1080", "-frames:v", "1", big], check=True)
    monkeypatch.setattr(livepics, "_get", lambda url: open(big, "rb").read()); livepics.once()
    # once it's in the TV guide, it has its channel and can be recorded
    with db.conn() as c:
        c.execute("INSERT INTO live_channels VALUES(26,26,'407','DAZN 1','','')")
        c.execute("INSERT INTO live_prog(channel,start,stop,title,sub,descr,cat) VALUES(26,?,?,'Live Boxing: Paul v Doumb\u00e9','','','Sports, Boxing')", (n + 50 * H, n + 54 * H))
        c.execute("INSERT INTO live_prog(channel,start,stop,title,sub,descr,cat) VALUES(26,?,?,'UFC','Max Holloway v Charles Oliveira','','Sports')", (n - H, n + H))
    b = web.get("/api/live/sport").json()["banner"]; assert [x["title"] for x in b] == ["Burton Albion vs Sheffield Wednesday", "Jake Paul vs C\u00e9dric Doumb\u00e9", "Max Holloway v Charles Oliveira", "Marbles"]
    assert b[1]["channels"][0]["name"] == "DAZN 1" and b[1]["poster"] and b[1]["live"] and b[0]["pic"] and not b[0]["poster"]
    r = web.get(b[1]["pic"]); assert r.status_code == 200
    w = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width", "-of", "csv=p=0", livepics.path(b[1]["pic"].rsplit("/", 1)[1])], capture_output=True, text=True).stdout.strip(); assert w == "1280"
    # the list: a stock photo until the event has a picture of its own
    ev = {e["name"]: e for e in web.get("/api/live/sport").json()["events"]}; livepics.once(); ev = {e["name"]: e for e in web.get("/api/live/sport").json()["events"]}
    assert ev["Boxing: Paul v Doumb\u00e9"]["pic"].startswith("/api/live/pic/") and ev["UFC"]["pic"] is None               # boxing has a photo; UFC's number was wrong here, so none
    with db.conn() as c: c.execute("UPDATE live_prog SET icon='https://img/own.jpg' WHERE title LIKE 'Live Boxing%'")
    was = ev["Boxing: Paul v Doumb\u00e9"]["pic"]; web.get("/api/live/sport"); livepics.once()
    assert next(e for e in web.get("/api/live/sport").json()["events"] if e["name"].startswith("Boxing"))["pic"] not in (None, was)       # its own takes over


def test_keep_before_it_is_recorded(web, rec):
    p = on_now(web)[0]; assert web.post("/api/recordings", json={"channel": 7, "start": p["start"]}).status_code == 200
    with db.conn() as c: c.execute("UPDATE recordings SET sport=1")
    r = web.get("/api/recordings").json()["items"][0]; assert r["status"] == "scheduled" and r["sport"] and not r["kept"]
    assert web.post(f"/api/recordings/{r['id']}/keep", json={"keep": True}).json()["kept"] is True
    ends_in(7); r = wait(web, "done"); assert r["kept"] and r["deletes"] is None                     # still kept once it's recorded
    with db.conn() as c: c.execute("UPDATE recordings SET start=start-40*86400, stop=stop-40*86400")
    assert recorder.warn() == 0 and recorder.sport_tidy() == 0 and web.get("/api/recordings").json()["items"]
    web.post(f"/api/recordings/{r['id']}/keep", json={"keep": False}); assert recorder.sport_tidy() == 1


def test_iptv_login_stays_out_of_the_log(web, caplog):
    import httpx, logging
    for n in ("httpx", "httpcore"): assert not logging.getLogger(n).isEnabledFor(logging.INFO)
    root = logging.getLogger(); old = root.level; root.setLevel(logging.INFO); root.addHandler(caplog.handler)
    try: httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200))).get("http://iptv.example/live/someone/secretpass/1.ts")
    finally: root.removeHandler(caplog.handler); root.setLevel(old)
    assert "secretpass" not in caplog.text


# ---------- 0.61: Connect Sportarr, the Sports calendar, where to watch, sports only ----------
def test_same_game_never_a_near_miss():
    from tellynest import mysports as m
    g = lambda name, title, descr="", fight=False: m.same_game(name, m.sides(name, fight), title, descr)
    assert g("Burton Albion vs Sheffield Wednesday", "Live EFL Burton v Sheff Wed") and g("Burton Albion vs Sheffield Wednesday", "(UK) (Dazn 074) | League One | Burton vs. Sheffield Wednesday (2026 12 26 15:00:05)")
    assert g("Manchester United vs Leeds United", "Live: Man Utd v Leeds") and g("Aston Villa vs Leeds United", "Live Premier League", "Aston Villa host Leeds at Villa Park.")
    for name, title in (("Leeds United vs Manchester City", "Live: Newcastle United v Hull City"), ("Manchester United vs Leeds United", "Live: Manchester City v Leeds"), ("Manchester United vs Leeds United", "Manchester v Leeds"),
                        ("Sheffield United vs Burton Albion", "Live: Sheffield Wednesday v Burton"), ("Chelsea vs Arsenal", "Live WSL: Chelsea Women v Arsenal Women"), ("Chelsea vs Arsenal", "Chelsea U21 v Arsenal U21"),
                        ("Chelsea vs Arsenal", "Chelsea v Spurs"), ("Bristol City vs Leeds United", "Bristol v Leeds"), ("Unknown Rovers vs Leeds United", "Bristol Rovers v Leeds United")):
        assert not g(name, title), (name, title)
    assert not g("Aston Villa vs Leeds United", "Live: Chelsea v Spurs", "After Aston Villa beat Leeds, two more meet.")        # the title names another game
    assert g("Jake Paul vs Cédric Doumbé", "Live Boxing: Paul v Doumbe", fight=True) and not g("Jake Paul vs Cédric Doumbé", "Live Boxing: Logan Paul v Mayweather", fight=True) and m.sides("PDC World Championship") is None


def _follow(user, *rows):
    with db.conn() as c: c.execute("INSERT OR REPLACE INTO menus(username, value) VALUES(?,?)", (user, json.dumps({"sports": [dict(id=i, name=n, sport=s, badge="", teams=t, sides=True) for i, n, s, t in rows]})))


def test_builtin_leagues_need_live_tv(web, tuner):
    from tellynest import mysports
    d = web.get("/api/sports/leagues").json(); assert d["ready"] and any(x["name"] == "English Premier League" for x in d["leagues"]) and web.get("/api/library").json()["leagues"] is True
    epl = next(x["id"] for x in d["leagues"] if x["name"] == "English Premier League"); t = web.get(f"/api/sports/leagues/{epl}/teams").json(); assert t["ready"] and any(x["name"] == "Arsenal" for x in t["teams"])
    assert web.post("/api/sports/mine", json={"id": epl, "teams": ["Arsenal"]}).status_code == 200
    json.dump({"leagues": [{"id": "lg-000777", "name": "Sportarr's own", "sport": "Other", "badge": "", "teams": False}]}, open(f"{db.DATA}/leagues.json", "w"))
    assert [x["name"] for x in mysports.leagues()] == ["Sportarr's own"]; os.unlink(f"{db.DATA}/leagues.json")
    os.unlink(f"{db.DATA}/livetv.json"); assert mysports.leagues() == [] and web.get("/api/library").json()["leagues"] is False


def test_recordings_stay_without_live_tv(web, tmp_path, monkeypatch):
    monkeypatch.setattr(recorder, "DIR", str(tmp_path / "rec")); os.makedirs(tmp_path / "rec")
    kid = TestClient(main.app); kid.post("/api/login", json={"username": "kid", "password": "correct-horse2"})
    with db.conn() as c: c.execute("UPDATE users SET record=1, live=1")
    assert web.get("/api/library").json()["recs"] is False
    subprocess.run(["cp", f"{library.MEDIA}/movies/Test Film (2020) {{tmdb-1}}/Test Film (2020) [WEBDL-1080p][h264].mkv", str(tmp_path / "rec/a.mkv")], check=True)
    with db.conn() as c: c.execute("INSERT INTO recordings(id,username,channel,chname,title,sub,descr,start,stop,status,path,size,dur,sport) VALUES(5,'boss',-1,'TV','Final','','',1,2,'done','a.mkv',10,60,1)")
    L = web.get("/api/library").json(); assert L["recs"] is True and L["record"] is False and L["live"] is False and kid.get("/api/library").json()["recs"] is False
    assert [i["title"] for i in web.get("/api/recordings").json()["items"]] == ["Final"] and kid.get("/api/recordings").json()["items"] == []
    p = web.post("/api/play/-5", json={"quality": "auto", "caps": {}}); assert p.status_code == 200, p.text
    assert web.post("/api/recordings", json={"channel": 7, "start": 1}).status_code == 503


def test_sports_calendar(web, tuner, monkeypatch):
    from tellynest import fixtures, mysports, sportart
    n = int(time.time()); n -= n % 3600; H = 3600; epl = next(x["id"] for x in mysports.leagues() if x["name"] == "English Premier League")
    assert web.get("/api/sports/calendar").json()["games"] == []
    _follow("boss", (epl, "English Premier League", "Soccer", [])); asked = []
    ev = lambda name, at, r, lid=4328, ids=("1", "2"), t=None, **k: {"strEvent": name, "dateEvent": time.strftime("%Y-%m-%d", time.gmtime(at)), "strTime": t or time.strftime("%H:%M:%S", time.gmtime(at)), "intRound": str(r), "strSeason": "2026-2027",
                                                                     "idLeague": str(lid), "idHomeTeam": ids[0], "idAwayTeam": ids[1], "strHomeTeam": name.split(" vs ")[0], "strAwayTeam": name.split(" vs ")[1], "strLeague": "x"} | k
    at = n + 30 * H + (H if time.gmtime(n + 30 * H).tm_hour == 0 else 0)
    def get(path):
        asked.append(path)
        if path == "lookupleague.php?id=4328": return {"leagues": [{"strLeague": "English Premier League"}]}
        if path.startswith("eventsnextleague"): return {"events": [ev("Aston Villa vs Leeds United", at, 17)]}
        if "eventsround" in path and "&r=17" in path: return {"events": [ev("Aston Villa vs Leeds United", at, 17), ev("Chelsea vs Arsenal", at, 17), ev("Fulham vs Everton", at, 17, strStatus="Match Postponed")]}
        if "eventsround" in path and "&r=18" in path: return {"events": [ev("Everton vs Fulham", at + 7 * 86400, 18, t="00:00:00")]}
        return {}
    monkeypatch.setattr(sportart, "_get", get); assert "English Premier League" in fixtures.looking(mysports.clean([{"id": epl, "name": "English Premier League", "sport": "Soccer", "teams": []}]))
    while (job := sportart.due(n)) and len(asked) < 60: sportart.fetch(*job, n)
    assert len(asked) < 60 and len(asked) == len(set(asked)) and sum("eventsround" in a for a in asked) == sportart.ROUNDS and sportart.due(n) is None
    with db.conn() as c:
        c.execute("INSERT INTO live_channels(id, ord, num, name, grp, logo) VALUES(70,1,'1','Sky Sports Main Event','Sport','')"); c.execute("INSERT INTO live_channels(id, ord, num, name, grp, logo) VALUES(71,2,'2','Sky Sports Football','Sport','')")
        for ch, a, b, t in ((70, at - 1800, at + 2 * H, "Live Premier League: Aston Villa v Leeds"), (71, at - 4 * H, at - 2 * H, "Live Premier League: Chelsea v Arsenal"), (71, at + 5 * H, at + 7 * H, "Live Premier League: Spurs v Wolves")):
            c.execute("INSERT INTO live_prog(channel,start,stop,title,sub,descr,cat,icon) VALUES(?,?,?,?,'','','','')", (ch, a, b, t))
    d = web.get("/api/sports/calendar").json(); g = {x["name"]: x for x in d["games"]}
    assert set(g) >= {"Aston Villa vs Leeds United", "Chelsea vs Arsenal", "Everton vs Fulham"} and "Fulham vs Everton" not in g and d["looking"] == []
    assert [c["id"] for c in g["Aston Villa vs Leeds United"]["channels"]] == [70] and g["Aston Villa vs Leeds United"]["start"] == at
    assert g["Chelsea vs Arsenal"]["channels"] == [] and g["Everton vs Fulham"]["timed"] is False                      # on at another time: never offered to record
    assert any("Spurs" in x and g[x]["from"] == "guide" for x in g)                                                     # in the guide, not in the fixtures: still there
    assert len([x for x in d["games"] if "Villa" in x["name"]]) == 1 and [x["start"] for x in d["games"]] == sorted(x["start"] for x in d["games"])



def test_live_sport_on_ordinary_channels(web, tuner):
    """0.61.5: with only an aerial, sport is on BBC and ITV. It's listed, but never filed as a sports recording (those are deleted after a while)."""
    from tellynest import live, recorder
    f = live.free_sport
    for a, want in ((("FA Cup Football", "Live: Leeds v Hull", "", "Sports, Football"), "FA Cup Football: Leeds v Hull"), (("Live Carabao Cup: Leeds v Hull", "", "", ""), "Carabao Cup: Leeds v Hull"),
                    (("Six Nations Rugby", "", "Live coverage of England v France.", "Sport"), "Six Nations Rugby"), (("International Football: England v Spain", "", "", "Football"), "International Football: England v Spain")):
        assert f(*a) == want, a
    for a in (("Waitrose vs M&S: Who Does Christmas Better", "", "", "Entertainment, Factual"), ("Boxing Day", "", "A romcom", "Movie, Romance"), ("Goodwood Festival of Speed Highlights", "", "", "Sports, Motor Sports"),
              ("Live at the Apollo", "", "", "Entertainment, Comedy"), ("Morning Live", "", "", "Newsmagazine"), ("Gallagher PREM Unleashed", "", "Action from Round Seven, featuring Newcastle v Bath", "Sports, Rugby"),
              ("World Cup Final 1966: England v West Germany", "", "", "Sports, Football"), ("Clwb Rygbi", "", "Uchafbwyntiau gemau. Highlights of Super Rygbi Cymru.", "Sports, Rugby"), ("Match of the Day", "", "Action from Leeds v Hull", "Sports, Football"),
              ("AEW: Collision", "", "Live wrestling", "Sports, Wrestling"), ("Kramer vs Kramer", "", "", ""), ("Oven vs. Air Fryer Taste Test", "", "", ""), ("Leeds Post Game", "Leeds v Hull", "", "Sports, Football"), ("PL Greatest: Leeds v Hull '96", "", "", "Sports, Football")):
        assert f(*a) is None, a
    assert f("FA Cup: Leeds v Hull", "", "", "Football", "ITV1 +1") is None
    n = int(time.time())
    with db.conn() as c:
        c.executemany("INSERT INTO live_channels VALUES(?,?,?,?,?,?)", [(80, 80, "1", "BBC One", "", ""), (81, 81, "2", "BBC Two", "", ""), (82, 82, "3", "BBC One Wales", "", "")])
        for ch, t, sub, cat in ((80, "FA Cup", "Leeds v Hull", "Football"), (82, "FA Cup", "Leeds v Hull", "Football"), (81, "FA Cup", "Derby v Stoke", "Football"), (81, "Kitchen Quiz", "Reds v Blues", "Entertainment")):
            c.execute("INSERT INTO live_prog(channel, start, stop, title, sub, descr, icon, cat) VALUES(?,?,?,?,?,'','',?)", (ch, n - 60 + ("Quiz" in t), n + 6000, t, sub, cat))
    ev = web.get("/api/live/sport").json()["events"]
    assert [(e["name"], e["sub"], e["kind"], e["live"], [x["name"] for x in e["channels"]]) for e in ev] == [
        ("FA Cup: Leeds v Hull", "", "Football", True, ["BBC One", "BBC One Wales"]), ("FA Cup: Derby v Stoke", "", "Football", True, ["BBC Two"])]
    assert not recorder.is_sport("Live FA Cup: Leeds v Hull", "BBC One", "Football") and not recorder.in_folder({"sport": 0, "chname": "BBC One"})


def test_calendar_knows_games_on_ordinary_channels(web, tuner):
    from tellynest import fixtures
    at = int(time.time()) + 7200; f = [{"id": "lg-900001", "name": "Test Cup", "sport": "Soccer", "badge": "", "teams": [], "sides": True}]
    with open(os.path.join(db.DATA, "sportarr_events.json"), "w") as o: json.dump({"at": at, "events": [{"league": "Test Cup", "name": "Leeds v Hull", "start": at, "timed": True, "home": "Leeds", "away": "Hull"}]}, o)
    try:
        with db.conn() as c:
            c.execute("INSERT INTO live_channels VALUES(85,85,'3','ITV1','','')"); c.execute("INSERT INTO live_prog(channel, start, stop, title, sub, descr, icon, cat) VALUES(85,?,?,'Test Cup: Leeds v Hull','','','','')", (at - 600, at + 7000))
        g = fixtures.games(f, live_events(f)); assert [(x["name"], [c["name"] for c in x["channels"]]) for x in g] == [("Leeds v Hull", ["ITV1"])]          # the day's list said "not in the TV guide yet"
    finally:
        os.unlink(os.path.join(db.DATA, "sportarr_events.json"))


def live_events(follows):
    from tellynest import live
    return live.sport("boss", True, follows=follows)["events"]


def test_team_follow_gets_its_whole_season(web, tuner, monkeypatch):
    from tellynest import mysports, sportart
    n = int(time.time()); cup = next(x for x in mysports.leagues() if x["name"] == "EFL Cup"); sw = next(t for t in mysports.known()[cup["id"]] if t["name"] == "Sheffield Wednesday")
    _follow("boss", (cup["id"], "EFL Cup", "Soccer", ["Sheffield Wednesday"])); T = sw["tsdb"]
    def ev(a, b, r, d): at = n + d * 86400; return {"strEvent": f"{a} vs {b}", "dateEvent": time.strftime("%Y-%m-%d", time.gmtime(at)), "strTime": "15:00:00", "intRound": str(r), "strSeason": "2026-2027", "idLeague": "4396", "idHomeTeam": "9" if a != sw["name"] else T, "idAwayTeam": T if b == sw["name"] else "8", "strHomeTeam": a, "strAwayTeam": b}
    def get(path):
        if path == f"eventsnext.php?id={T}": return {"events": [ev("Burton Albion", sw["name"], 21, 4)]}
        if "eventsround.php?id=4396" in path and "r=22" in path: return {"events": [ev(sw["name"], "Bolton Wanderers", 22, 8), ev("Reading", "Barnsley", 22, 8)]}
        return {}
    monkeypatch.setattr(sportart, "_get", get)
    for _ in range(40):
        if not (job := sportart.due(n)): break
        sportart.fetch(*job, n)
    assert [x["name"] for x in web.get("/api/sports/calendar").json()["games"]] == ["Burton Albion vs Sheffield Wednesday", "Sheffield Wednesday vs Bolton Wanderers"]


def test_where_to_watch(web, addon_db):
    from tellynest import chansearch
    n = addon_db; q = {"name": "Chelsea vs Aston Villa", "at": n + 3600}
    d = web.get("/api/sports/where", params=q); assert d.status_code == 200, d.text
    assert [c["id"] for c in d.json()["channels"]] == [12, 13, 11, 14] and "LOGIN" not in d.text and web.get("/api/sports/where", params=q).status_code == 429      # his list first, then UK; the event channel by its name
    chansearch._last.clear(); assert web.get("/api/sports/where", params={**q, "at": n + 30 * 3600}).json()["channels"] == []                                          # the same two, another day
    chansearch._last.clear(); assert web.get("/api/sports/where", params={**q, "name": "Chelsea vs Everton"}).json()["channels"] == []
    kid = TestClient(main.app); kid.post("/api/login", json={"username": "kid", "password": "correct-horse2"})
    with db.conn() as c: c.execute("UPDATE users SET live=1 WHERE username='kid'")
    assert [c["id"] for c in kid.get("/api/sports/where", params=q).json()["channels"]] == [12]                                                                       # only the list everyone has
    assert kid.post("/api/live/13/check").status_code == 404 and kid.post("/api/live/11/check").status_code == 404
    with db.conn() as c: c.execute("UPDATE users SET live=0 WHERE username='kid'")
    chansearch._last.clear(); assert kid.get("/api/sports/where", params=q).status_code == 403 and kid.post("/api/live/12/check").status_code == 403 and web.get("/api/sports/where", params={**q, "at": 5}).status_code == 400


def test_channel_check_leaves_a_connection_free(web, tuner, monkeypatch):
    from tellynest import chancheck
    chancheck._known.clear(); settings.save({"streams": 4}); waits = []; real = time.sleep; monkeypatch.setattr(chancheck.time, "sleep", lambda s: (waits.append(s), real(.01)))
    r = web.post("/api/live/7/check").json(); assert r["state"] == "ok" and r["height"] == 180, r
    opened = []; real_open = chancheck.urllib.request.urlopen; monkeypatch.setattr(chancheck.urllib.request, "urlopen", lambda *a, **k: (opened.append(1), real_open(*a, **k))[1])
    assert web.post("/api/live/7/check").json()["state"] == "ok" and not opened                         # believed for a few minutes
    chancheck._known.clear(); monkeypatch.setattr(chancheck.time, "time", (lambda t0: (lambda: t0() + 1.0 * len(waits)))(time.time))
    settings.save({"streams": 1}); assert web.post("/api/live/7/check").json()["state"] == "busy" and not opened       # it would be the last one
    settings.save({"streams": 4}); now = int(chancheck.time.time())
    with db.conn() as c: c.execute("INSERT INTO recordings(username,channel,chname,title,sub,descr,start,stop,status,path,size,dur,sport) VALUES('boss',8,'x','x','','',?,?,'scheduled','',0,0,0)", (now + 60, now + 600))
    assert web.post("/api/live/7/check").json()["state"] == "busy" and not opened                       # a recording is about to start
    with db.conn() as c: c.execute("DELETE FROM recordings")
    monkeypatch.setattr(live, "stream_url", lambda cid: "http://127.0.0.1:9/none.ts"); assert web.post("/api/live/8/check").json() == {"state": "bad"} and opened


def test_sports_only_is_wider_but_deletes_nothing_more():
    for n in ("Sky Sports News", "ESPN 2 HD", "DAZN 1", "beIN SPORTS 3", "TSN 4", "UK: TNT Sports 1", "MUTV", "NFL Network"): assert live.sporty(n), n
    for n, g in (("BBC One", "News & Sport"), ("HBO 2", ""), ("24/7 Rocky Movies", "Sports"), ("Sky Cinema Action", "Movies"), ("Transport TV", ""), ("Sky News", "News")): assert not live.sporty(n, g), n
    assert live.sporty("Racecourse 3", "UK Sports") and not live.is_sport_channel("ESPN 2 HD") and not recorder.is_sport("Live Baseball", "ESPN 2 HD")       # still never auto-deleted


@pytest.fixture
def sportarr(web):
    """A pretend Sportarr with made-up logins, and a pretend IPTV provider"""
    import http.server
    from urllib.parse import urlsplit, parse_qs
    st = {"auth": 1, "leagues": 60, "asked": [], "key": "k" * 32}
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            u = urlsplit(self.path); st["asked"].append(u.path); me = f"http://127.0.0.1:{srv.server_port}"
            if u.path == "/player_api.php": d = {"user_info": {"auth": st["auth"] if parse_qs(u.query) == {"username": ["us er@x"], "password": ["pa/ss+1"]} else 0, "status": "Active", "max_connections": "4"}}
            elif self.headers.get("X-Api-Key") != st["key"]: self.send_response(401); self.end_headers(); return
            else: d = {"/api/system/status": {"appName": "Sportarr", "version": "4.1"}, "/api/leagues/all": [{"idLeague": f"lg-{i:06d}", "strLeague": f"League {i}", "strSport": "Soccer", "strBadge": "javascript:1" if i == 1 else "https://b/x.png", "strSportFormat": "TeamvsTeam"} for i in range(1, st["leagues"] + 1)],
                       "/api/leagues/external/lg-000005/teams": [{"strTeam": "Reds", "tsdbId": 77, "strTeamBadge": None}, {"strTeam": "Blues", "tsdbId": None}],
                       "/api/events": [{"title": "Reds vs Blues", "leagueName": "League 5", "homeTeamName": "Reds", "awayTeamName": "Blues", "eventDate": time.strftime("%Y-%m-%dT%H:%M:00Z", time.gmtime(time.time() + 86400 + 61))}, {"title": "Old", "leagueName": "League 5", "eventDate": "1966-07-30T14:00:00Z"}, {"title": None}],
                       "/api/iptv/sources": [{"id": 6, "name": "Mine", "type": "Xtream", "url": me, "username": "us er@x", "hasPassword": True, "maxStreams": 2}, {"id": 7, "name": "List", "type": "M3U", "url": me + "/list.m3u?token=zzz", "username": None, "maxStreams": 1}],
                       "/api/epg/sources": [{"id": 1, "iptvSourceId": 7, "url": me + "/guide.xml?token=yyy"}, {"id": 2, "iptvSourceId": 6, "url": me + "/xmltv.php?username=x&password=***"}],
                       "/api/iptv/channels": [{"sourceId": 7, "streamUrl": me + "/live/us%20er%40x/WRONG/1.ts"}, {"sourceId": 6, "streamUrl": me + "/live/us%20er%40x/pa%2Fss%2B1/2.ts"}]}.get(u.path)
            b = json.dumps(d).encode(); self.send_response(200 if d is not None else 404); self.end_headers(); self.wfile.write(b)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); srv.daemon_threads = True; threading.Thread(target=srv.serve_forever, daemon=True).start()
    st["url"] = f"http://127.0.0.1:{srv.server_port}"; yield st; srv.shutdown()


def test_connect_sportarr(web, sportarr, caplog, monkeypatch):
    from tellynest import mysports, sportarr as sa
    monkeypatch.setattr(mysports, "_own", {"leagues": [], "teams": {}}); P = "/api/settings/sportarr"; kid = TestClient(main.app); kid.post("/api/login", json={"username": "kid", "password": "correct-horse2"})
    assert all(r.status_code == 403 for r in (kid.get(P), kid.post(P, json={"url": "", "key": ""}), kid.post(P + "/test", json={"url": "http://x"}), kid.get(P + "/iptv"), kid.post(P + "/iptv", json={"id": 6})))
    assert web.get(P, headers={main.OUTSIDE: "1"}).status_code in (403, 404)                             # only at home
    assert web.post(P + "/test", json={"url": sportarr["url"], "key": "w" * 32}).json()["ok"] is False and web.post(P, json={"url": sportarr["url"], "key": "w" * 32}).status_code == 400 and not os.path.exists(f"{db.DATA}/sportarr.json")
    r = web.post(P, json={"url": sportarr["url"], "key": sportarr["key"]}); assert r.status_code == 200 and r.json()["leagues"] == 60 and sportarr["key"] not in r.text + web.get(P).text
    assert oct(os.stat(f"{db.DATA}/sportarr.json").st_mode)[-3:] == "600" and next(x for x in mysports.leagues() if x["id"] == "lg-000001")["badge"] == ""
    assert mysports.teams("lg-000005") is None and sa.wanted_once() == 1 and [t["name"] for t in mysports.teams("lg-000005")] == ["Blues", "Reds"]
    e = json.load(open(f"{db.DATA}/sportarr_events.json"))["events"]; assert [x["name"] for x in e] == ["Reds vs Blues"]
    from tellynest import fixtures; assert [g["name"] for g in fixtures.games(mysports.clean([{"id": "lg-000005", "name": "League 5", "sport": "Soccer", "teams": ["Reds"]}]), [])] == ["Reds vs Blues"]
    sportarr["leagues"] = 3; assert "old list" in web.post(P, json={"url": sportarr["url"], "key": ""}).json()["error"] and len(mysports.leagues()) == 60
    n = backup.make(); import gzip; assert sportarr["key"] not in gzip.open(backup.path(n if isinstance(n, str) else n["name"]), "rt").read()
    open(f"{db.DATA}/host-jobs", "w").close(); assert web.post(P, json={"url": sportarr["url"], "key": ""}).status_code == 403 and web.get(P).json()["host"]; os.unlink(f"{db.DATA}/host-jobs")
    assert web.post(P, json={"url": "", "key": ""}).json()["key"] is False and not os.path.exists(f"{db.DATA}/sportarr.json") and sportarr["key"] not in caplog.text


def test_bring_iptv_over_from_sportarr(web, sportarr, addon_db, monkeypatch, caplog):
    import logging; caplog.set_level(logging.DEBUG)
    from tnlive import addon, db as tdb
    P = "/api/settings/sportarr"; assert web.get(P + "/iptv").status_code == 409                         # the tuner isn't running
    monkeypatch.setitem(addon.state, "started", True); assert web.get(P + "/iptv").status_code == 400     # not connected yet
    web.post(P, json={"url": sportarr["url"], "key": sportarr["key"]}); l = web.get(P + "/iptv"); assert [(x["name"], x["kind"], x["have"]) for x in l.json()] == [("Mine", "xtream", None), ("List", "m3u", None)] and "us er" not in l.text and "zzz" not in l.text
    def count():
        with tdb.conn() as c: return c.execute("SELECT count(*) FROM sources").fetchone()[0]
    sportarr["auth"] = 0; r = web.post(P + "/iptv", json={"id": 6}); assert r.status_code == 400 and "isn't active" in r.json()["detail"] and count() == 1
    sportarr["auth"] = 1; r = web.post(P + "/iptv", json={"id": 6}); assert r.status_code == 200 and r.json() == {"name": "Mine", "max": 4, "guides": 1, "on": False}, r.text
    with tdb.conn() as c: s = dict(c.execute("SELECT * FROM sources WHERE name='Mine'").fetchone())
    assert (s["username"], s["password"], s["max_streams"], s["kind"]) == ("us er@x", "pa/ss+1", 4, "xtream")
    assert web.post(P + "/iptv", json={"id": 6}).status_code == 400 and count() == 2 and web.get(P + "/iptv").json()[0]["have"] == "Mine"          # never twice
    assert web.post(P + "/iptv", json={"id": 7}).status_code == 200 and web.post(P + "/iptv", json={"id": 99}).status_code == 400
    with tdb.conn() as c: g = [r["url"] for r in c.execute("SELECT url FROM epg_sources WHERE id>1 ORDER BY id")]
    assert [x.split("/", 3)[3] for x in g] == ["xmltv.php?username=us+er%40x&password=pa%2Fss%2B1", "guide.xml?token=yyy"]
    assert not any(x in caplog.text for x in ("pa/ss", "pa%2Fss", "zzz", "yyy", sportarr["key"]))


def test_channel_check_knows_a_4k_channel(web, tuner, tmp_path, monkeypatch):
    """A strong 4K stream, joined just after a full frame, 5 seconds from the next one: a second of it isn't enough to see a picture"""
    import http.server
    from tellynest import chancheck
    f = tmp_path / "uhd.ts"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=3840x2160:r=25:d=7", "-vf", "noise=alls=60:allf=t", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-g", "125", "-keyint_min", "125", "-sc_threshold", "0",
                    "-x264-params", "repeat-headers=1", "-b:v", "25M", "-maxrate", "25M", "-bufsize", "25M", "-f", "mpegts", str(f)], check=True)
    d = f.read_bytes(); cut = len(d) // 12 // 188 * 188
    assert chancheck._look(d[cut:cut + 2_500_000]) is None                                    # what the first version looked at
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            self.send_response(200); self.end_headers()
            try:
                for i in range(cut, len(d), 65536): self.wfile.write(d[i:i + 65536])
            except OSError: pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    chancheck._known.clear(); settings.save({"streams": 4}); monkeypatch.setattr(live, "stream_url", lambda cid: f"http://127.0.0.1:{srv.server_port}/x.ts")
    r = web.post("/api/live/7/check").json(); srv.shutdown(); assert r == {"state": "ok", "height": 2160, "fps": 25}


def test_says_when_a_folder_cannot_be_written(env, monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DATA", str(tmp_path)); monkeypatch.setattr(media, "WORK", str(tmp_path)); main.can_write()
    monkeypatch.setattr(db, "DATA", str(tmp_path / "gone"))
    with pytest.raises(RuntimeError, match="can't write to .*gone.*chown"): main.can_write()


def test_no_card_goes_straight_to_the_processor(env, monkeypatch, tmp_path):
    """Trying a card that isn't there took 11 seconds at every channel change"""
    e = live.LiveSession.engines
    monkeypatch.setattr(media, "CARD", (str(tmp_path / "none"),)); assert e(None) == ["cpu"]
    monkeypatch.setattr(media, "CARD", (str(tmp_path),)); assert e(None) == ["gpu", "nvenc", "cpu"]


def test_sports_data_needs_the_owners_key(web, tuner, monkeypatch, caplog):
    """0.61.3: no key comes with Tellynest. Without one nothing is asked, and photos are a separate choice"""
    import urllib.error
    from tellynest import mysports, sportart
    P, asked, n = "/api/settings/sportsdb", [], int(time.time()); os.unlink(f"{db.DATA}/sportsdb.json")
    def get(path, key=None):
        asked.append((path, key))
        if key == "wrongkey": raise urllib.error.HTTPError("https://x/wrongkey/", 404, "no", {}, None)
        return {"leagues": [{"idLeague": "4328"}]}
    monkeypatch.setattr(sportart, "_get", get)
    epl = next(x for x in mysports.leagues() if x["name"] == "English Premier League"); assert not epl.get("badge") and "http" not in open(os.path.join(os.path.dirname(mysports.__file__), "leagues_builtin.json")).read()
    assert web.get(P).json() == {"key": False, "photos": False} and sportart.due(n) is None and not asked
    assert web.get("/api/sports/calendar").json()["nokey"] is True
    assert web.post(P, json={"key": "", "photos": True}).status_code == 400 and web.post(P, json={"key": "a/../b"}).status_code == 400 and not asked
    r = web.post(P, json={"key": "wrongkey"}); assert r.status_code == 400 and "wrongkey" not in r.text and not os.path.exists(f"{db.DATA}/sportsdb.json")
    assert web.post(P, json={"key": "goodkey77"}).json() == {"key": True, "photos": False} and oct(os.stat(f"{db.DATA}/sportsdb.json").st_mode)[-3:] == "600"
    assert sportart.due(n)[1] == "photos" and "goodkey77" not in web.get(P).text + caplog.text and web.get("/api/sports/calendar").json()["nokey"] is False
    sportart._save("Boxing", {"photos": ["https://r2.thesportsdb.com/images/media/x.jpg"], "photos_at": n})
    ev = lambda: [{"name": "A v B", "sub": "", "fight": True, "mine": [], "pic": None, "channels": [{"name": "Sky"}]}]
    e = ev(); sportart.stock(e, n); assert e[0]["pic"] is None                               # photos off: none, even one fetched before
    assert web.post(P, json={"photos": True}).json() == {"key": True, "photos": True}        # an empty key keeps the one there is
    kid = TestClient(main.app); kid.post("/api/login", json={"username": "kid", "password": "correct-horse2"}); assert kid.get(P).status_code == 403
    assert web.get(P, headers={"X-Tellynest-Outside": "1"}).status_code in (401, 403, 404)
    assert web.post(P, json={"forget": True}).json() == {"key": False, "photos": False} and sportart.due(n) is None


# ---- 0.62: the Transcoding page
APPLE = {"hevc": True, "hevc10": True, "hdr": True, "dv": True, "surround": True}
def _pic(**k): return {"index": 0, "codec": "hevc", "pix": "yuv420p10le", "w": 3840, "h": 2160, "hdr": True, "range": "pq", "interlaced": False, "dv": None, "setup": True, "fps": 24} | k


def test_encode_settings(web):
    usual = {"rate": "normal", "look": "natural", "ahead": 60, "cpu_most": 0, "never": 0, "away": 1080}
    assert settings.get("encode") == usual and web.get("/api/settings").json()["encode"] == usual
    for bad in ({"rate": "best"}, {"look": 1}, {"ahead": 45}, {"cpu_most": 4}, {"never": True}, {"away": 0}, {"x": 1}, []): assert web.post("/api/settings", json={"encode": bad}).status_code == 400, bad
    assert web.post("/api/settings", json={"encode": {"rate": "high"}}).status_code == 200 and settings.get("encode") == usual | {"rate": "high"}
    lib = web.get("/api/library").json(); assert lib["rate"] == 1.5 and lib["never"] is False


def test_apple_tv_original_is_never_touched(web, monkeypatch, tmp_path):
    """4K HDR, HLG, Dolby Vision and Dolby sound go out the same whatever is chosen on the page"""
    import itertools
    monkeypatch.setattr(media, "admit", lambda s, full, limit=0: s); monkeypatch.setattr(media, "keyframe_before", lambda *a: 10.0)
    audio = [{"index": 1, "codec": "eac3", "ch": 6, "lang": "eng", "title": "", "default": True}]; f = {"id": 1, "path": "/x.mkv", "size": 9 ** 9}
    def go(v):
        s = media.start("boss", f, {"video": v, "audio": audio, "duration": 5000, "start": 0}, "auto", APPLE, None, 30)
        return s.mode, s.height, s.kbps, s.ahead, s.dv, s.surround, [a.replace(s.id, "SID") for a in s.args("copy")]
    kinds = [_pic(), _pic(range="hlg"), _pic(dv=8, dvok=True), _pic(dv=5, dvok=True, range=""), _pic(setup=False)]; first = [go(v) for v in kinds]
    assert all(x[0] == "copy" and x[3] == media.AHEAD_SEGS for x in first)
    for rate, look, ahead, never in itertools.product(("low", "high"), ("bright", "rich"), (30, 300), (0, 1)):
        settings.save({"encode": {"rate": rate, "look": look, "ahead": ahead, "never": never, "away": 480, "cpu_most": 1}})
        assert [go(v) for v in kinds] == first


def test_converting_uses_the_choices(web, monkeypatch):
    monkeypatch.setattr(media, "admit", lambda s, full, limit=0: s)
    p = {"video": _pic(), "audio": [], "duration": 5000, "start": 0}; f = {"id": 1, "path": "/x.mkv", "size": 9 ** 9}
    go = lambda q="auto", caps={}: media.start("boss", f, p, q, caps, None, 0)
    s = go(); a = " ".join(s.args("cpu")); assert (s.kbps, s.ahead, s.why) == (8000, 15, "This device can't play HEVC video") and "npl=100" in a and "tonemap=hable" in a
    settings.save({"encode": {"rate": "high", "look": "rich", "ahead": 300}}); s = go("720")
    assert (s.kbps, s.ahead) == (6000, 75) and s.why.startswith("720p was picked") and "tonemap=mobius" in " ".join(s.args("gpu")) and "-b:v 6000k" in " ".join(s.args("cpu"))
    assert go("auto", {"hevc": True, "hevc10": True, "hdr": False}).why == "This screen doesn't show HDR"


def test_never_convert(web, env):
    t = web.get("/api/title/1").json()["items"][0]["files"][0]["id"]
    settings.save({"encode": {"never": 1}})
    d = web.post(f"/api/play/{t}", json={"quality": "480"}).json(); assert d["mode"] == "copy" and web.get("/api/library").json()["never"] is True       # a smaller size gets the original
    assert not any(x.get("pic") for x in d["subs"])
    with pytest.raises(media.CantPlay, match="switched off"): media.decide({"video": _pic()}, "best", {}, 0, True)
    with pytest.raises(media.CantPlay, match="switched off"): media.decide({"video": _pic()}, "best", APPLE, 1080, True)          # bigger than allowed
    folder = f"{library.MEDIA}/movie4k/Test Film (2020) {{tmdb-1}}"; os.makedirs(folder, exist_ok=True); big = f"{folder}/Test Film (2020) [WEBDL-2160p].mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=2560x1440:r=5:d=60", "-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=none", "-pix_fmt", "yuv420p", big], check=True)
    library.scan()
    with db.conn() as c: fid = c.execute("SELECT id FROM files WHERE path=?", (big,)).fetchone()[0]
    r = web.post(f"/api/play/{fid}", json={"quality": "720", "replaces": d["sid"]})         # the 1080p copy plays instead
    if r.status_code == 200: assert r.json()["mode"] == "copy" and media.sessions[r.json()["sid"]].file["id"] != fid
    else: assert "switched off" in r.json()["detail"]
    settings.save({"encode": {"never": 0}}); assert web.post(f"/api/play/{t}", json={"quality": "480"}).json()["mode"] == "convert"


def test_processor_limit(web, monkeypatch):
    f = web.get("/api/title/1").json()["items"][0]["files"][0]["id"]
    monkeypatch.setattr(media, "card", lambda: True)            # the card is there but doesn't work, so the processor takes over
    settings.save({"convert": {"most": 4}, "encode": {"cpu_most": 1}})
    a = web.post(f"/api/play/{f}", json={"quality": "480"}).json(); assert a["mode"] == "convert" and a["engine"] == "cpu"
    r = person("boss", "correct-horse").post(f"/api/play/{f}", json={"quality": "480"}); assert r.status_code == 503 and "processor" in r.json()["detail"] and len(media.sessions) == 1
    settings.save({"encode": {"cpu_most": 0}}); assert person("boss", "correct-horse").post(f"/api/play/{f}", json={"quality": "480"}).status_code == 200
    x = web.get("/api/settings/converting").json(); assert len(x["rows"]) == 2 and x["rows"][0]["why"].startswith("480p") and x["space"]["free"] > 0


def test_getting_ahead(web, monkeypatch):
    import signal
    s = media.Session("boss", {"id": 1}, {"video": _pic()}, "convert", 1080, 12000, None, 0); sent = []
    class Proc:
        def poll(self): return None
        def send_signal(self, x): sent.append(x)
    s.proc = Proc(); have = [0]; monkeypatch.setattr(s, "segments", lambda: list(range(1, have[0] + 1))); monkeypatch.setattr(media.os.path, "getsize", lambda p: 7_500_000)
    for n, ahead, want in ((9, 8, signal.SIGSTOP), (5, 8, None), (4, 8, signal.SIGCONT), (70, 75, None), (76, 75, signal.SIGSTOP), (40, 75, None), (20, 75, signal.SIGCONT)):
        s.ahead, have[0] = ahead, n; sent.clear(); s.tend(); assert (sent or [None])[0] == want, (n, ahead)


def test_away_limit(web):
    from types import SimpleNamespace as N
    at = lambda **k: main.highest(N(state=N(**({"outside": False} | k))))
    assert at() == 0 and at(outside=True) == 1080 and at(cast=True) == 1080
    settings.save({"encode": {"away": 720}}); assert at() == 0 and at(outside=True) == 720 and at(outside=True, cast=True) == 720 and at(cast=True) == 1080
    settings.save({"encode": {"away": 2160}}); assert at(outside=True) == 0 and at(outside=True, cast=True) == 1080                      # 0.70.1: 4K, the same as at home
    assert web.get("/api/settings/anywhere").json()["needs"][0] == [2160, 30] and web.get("/api/settings/anywhere").json()["height"] == 2160
    # 0.70.3: each kind of device has its own best
    settings.save({"reach": {"tv": 720, "web": 1080, "cast": 480}}); assert at(acct={"tv": True}) == 720 and at(acct={"tv": False}) == 1080 and at(cast=True) == 480 and at(outside=True, acct={"tv": True}) == 720
    settings.save({"encode": {"away": 480}}); assert at(outside=True, acct={"tv": True}) == 480 and at(acct={"tv": True}) == 720
    for bad in ({"tv": 0}, {"cast": 2160}, {"x": 1}): assert web.post("/api/settings", json={"reach": bad}).status_code == 400, bad
    settings.save({"reach": {}, "encode": {"away": 2160}}); assert at() == 0 and at(cast=True) == 1080
    settings.save({"convert": {"quality": 480}}); assert at(outside=True) == 480 and at() == 480
    assert web.get("/api/settings/anywhere").json()["needs"][0][0] == 1080 and web.get("/api/settings/anywhere").json()["height"] == 480


def test_converting_page_is_for_admins_and_tests(web, env):
    k = person("kid", "correct-horse2")
    assert k.get("/api/settings/converting").status_code == 403 and k.post("/api/settings/converting/test", json={}).status_code == 403 and k.post("/api/settings/looks", json={}).status_code == 403
    r = web.post("/api/settings/converting/test", json={}).json(); assert r["card"] is False and r["gpu"] is None and r["cpu"] > 0 and not [n for n in os.listdir(media.WORK) if n.startswith("test-")]
    assert web.post("/api/settings/looks", json={}).json() == {"looks": None}
    f = f"{library.MEDIA}/movies/Bright (2021) {{tmdb-77}}/Bright (2021).mkv"; os.makedirs(os.path.dirname(f))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=640x360:r=5:d=20", "-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le", "-x265-params", "log-level=none:colorprim=bt2020:colormatrix=bt2020nc:transfer=smpte2084", f], check=True)
    library.scan()
    with db.conn() as c: row = dict(c.execute("SELECT * FROM files WHERE path=?", (f,)).fetchone())
    assert media.probe(row)["video"]["hdr"]
    a = web.post("/api/settings/looks", json={}).json()["looks"]; assert a and "Bright" in a["film"]
    shots = {n: web.get(f"/api/settings/looks/{a['id']}/{n}.jpg") for n in media.LOOKS}; assert all(r.status_code == 200 for r in shots.values()) and len({r.content for r in shots.values()}) == 3
    assert k.get(f"/api/settings/looks/{a['id']}/rich.jpg").status_code == 403 and web.get("/api/settings/looks/zzz/rich.jpg").status_code == 404 and web.get(f"/api/settings/looks/{a['id']}/about.jpg").status_code == 404


# ---- 0.63: Anywhere Access
def _door(monkeypatch, tmp_path, **k):
    from tellynest import anywhere
    f = tmp_path / "status.json"; f.write_text(json.dumps({"at": int(time.time()), "port": "open", "address": True, "cert": int(time.time()) + 60 * 86400, "uk": int(time.time())} | k))
    monkeypatch.setattr(anywhere, "STATUS", str(f)); monkeypatch.setattr(main, "CAST_URL", "https://watch.example"); return anywhere


def test_anywhere_switch(web, monkeypatch, tmp_path):
    a = _door(monkeypatch, tmp_path); out = {main.OUTSIDE: "1"}; fid = web.get("/api/title/1").json()["items"][0]["files"][0]["id"]
    assert web.get("/api/settings/anywhere").json()["state"] == "good"
    kid = TestClient(main.app, headers=out); assert kid.post("/api/login", json={"username": "kid", "password": "correct-horse2"}).status_code == 200
    s = kid.post(f"/api/play/{fid}", json={}).json(); h = web.post(f"/api/play/{fid}", json={}).json()
    assert media.sessions[s["sid"]].outside is True and media.sessions[h["sid"]].outside is False
    d = web.get("/api/settings/anywhere").json(); assert [p["user"] for p in d["playing"]] == ["kid"] and d["recent"][0]["user"] == "kid"
    assert kid.get("/api/settings/anywhere").status_code == 403 and kid.post("/api/settings/anywhere", json={"on": 1}).status_code == 403
    assert web.post("/api/settings/anywhere", json={"on": 0}).status_code == 200 and os.path.exists(a.off_note())
    assert s["sid"] not in media.sessions and h["sid"] in media.sessions                       # only what's playing away stops
    for u in ("/", "/api/library", "/static/app.js", f"/cast/{h['sid']}/x/index.m3u8"): assert kid.get(u).status_code == 403, u
    assert kid.post("/api/login", json={"username": "kid", "password": "correct-horse2"}).status_code == 403 and web.get("/api/library").status_code == 200
    r = web.post(f"/api/play/{fid}", json={"cast": True}); assert r.status_code == 409 and "Anywhere Access" in r.json()["detail"]
    r = web.post(f"/api/play/{fid}", json={"airplay": True}); assert r.status_code == 200 and r.json()["airplay"] is None
    d = web.get("/api/settings/anywhere").json(); assert d["state"] == "off" and d["checks"][0]["state"] == "wait"
    web.post("/api/settings", json={"anywhere": {"on": 1}}); assert not os.path.exists(a.off_note()) and kid.get("/api/library").status_code == 200
    for bad in ({"on": True}, {"on": 2}, {"most": 9}, {"upload": 1.5}, {"upload": -1}, {"x": 1}): assert web.post("/api/settings/anywhere", json=bad).status_code == 400, bad


def test_anywhere_people_limit_and_wrong_signins(web, monkeypatch, tmp_path):
    a = _door(monkeypatch, tmp_path); a._fails.clear(); out = {main.OUTSIDE: "1"}; fid = web.get("/api/title/1").json()["items"][0]["files"][0]["id"]
    sign = lambda n, p: (c := TestClient(main.app, headers=out), c.post("/api/login", json={"username": n, "password": p}))
    kid, r = sign("kid", "correct-horse2"); boss, r2 = sign("boss", "correct-horse"); assert r.status_code == r2.status_code == 200
    web.post("/api/settings/anywhere", json={"most": 1}); s = kid.post(f"/api/play/{fid}", json={}).json()
    r = boss.post(f"/api/play/{fid}", json={}); assert r.status_code == 503 and "away from home" in r.json()["detail"]
    assert web.post(f"/api/play/{fid}", json={}).status_code == 200 and kid.post(f"/api/play/{fid}", json={"replaces": s["sid"]}).status_code == 200        # home isn't limited, moving on isn't either
    assert web.post("/api/people/kid/away", json={"on": False}).status_code == 200 and not any(x.outside for x in media.sessions.values())
    r = kid.get("/api/library"); assert r.status_code == 403 and "only works at home" in r.json()["detail"]
    _, r = sign("kid", "correct-horse2"); assert r.status_code == 401 and "only works at home" in r.json()["detail"]
    home = TestClient(main.app); assert home.post("/api/login", json={"username": "kid", "password": "correct-horse2"}).status_code == 200 and home.get("/api/library").status_code == 200
    sign("kid", "wrong-password"); sign("my-secret-pass", "x"); f = web.get("/api/settings/anywhere").json()["fails"]
    assert [x["name"] for x in f] == [None, "kid"] and "my-secret-pass" not in json.dumps(f)
    assert home.post("/api/people/kid/away", json={"on": True}).status_code == 403 and web.post("/api/people/nobody/away", json={"on": True}).status_code == 400


def test_anywhere_checks_in_plain_words(web, monkeypatch, tmp_path):
    now = int(time.time()); state = lambda **k: (_door(monkeypatch, tmp_path, **k), web.get("/api/settings/anywhere").json())[1]
    for k, want in (({}, "good"), ({"port": "closed"}, "wait"), ({"port": "other"}, "bad"), ({"port": "unknown"}, "bad"), ({"address": False}, "bad"), ({"cert": now + 5 * 86400}, "bad"), ({"cert": now - 9}, "bad"),
                    ({"uk": now - 100 * 86400}, "bad"), ({"at": now - 3600}, "unknown")): assert state(**k)["state"] == want, k
    a = _door(monkeypatch, tmp_path); monkeypatch.setattr(a, "STATUS", str(tmp_path / "none")); assert web.get("/api/settings/anywhere").json()["state"] == "unknown"
    (tmp_path / "junk").write_text("[1]"); monkeypatch.setattr(a, "STATUS", str(tmp_path / "junk")); assert web.get("/api/settings/anywhere").json()["state"] == "unknown"
    monkeypatch.setattr(main, "CAST_URL", ""); assert web.get("/api/settings/anywhere").json()["state"] == "none"
    assert web.get("/api/settings/anywhere").json()["needs"] == [[2160, 30], [1080, 10.0], [720, 5.0], [480, 1.9]]


def test_whats_new(web):
    """Each release has its own entry, and only admins see the admin part"""
    d = web.get("/api/news").json(); assert d[0]["version"] == main.VERSION and d[0]["all"] and d[0]["admin"]
    assert all(set(n) == {"version", "when", "all", "admin"} and all(isinstance(x, str) and x for x in n["all"] + n["admin"]) for n in main.NEWS)
    k = person("kid", "correct-horse2").get("/api/news").json(); assert len(k) == len(d) and not any(n["admin"] for n in k) and k[0]["all"] == d[0]["all"]
    assert TestClient(main.app).get("/api/news").status_code == 401
