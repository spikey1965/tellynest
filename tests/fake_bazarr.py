"""A pretend Bazarr that behaves like the real one: says 204 at once, does the work a moment later, and keeps its jobs in a list."""
import http.server
import json
import os
import re
import threading
import time
import urllib.parse

SRT = lambda *c: "".join(f"{i}\r\n00:00:{a:06.3f} --> 00:00:{a + 1:06.3f}\r\n{t}\r\n\r\n".replace(".", ",") for i, (a, t) in enumerate(c, 1))


class Fake:
    def __init__(self, film=None, ep=None, delay=.15):
        self.film, self.ep, self.delay = film, ep, delay
        self.found, self.seen, self.jobs, self.n, self.shift, self.limit, self.refuse, self.strict = [], [], {}, 0, 2.0, False, set(), False
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self): me.serve(self)
            do_POST = do_PATCH = do_DELETE = do_GET
        self.srv = http.server.ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", 0))), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def job(self, name, work, after=None):
        self.n += 1; j = self.jobs[self.n] = {"job_id": self.n, "job_name": name, "status": "pending"}

        def go():
            time.sleep(self.delay); j["status"] = "running"; time.sleep(self.delay); work(); j["job_name"] = after or name; j["status"] = "completed"
        threading.Thread(target=go, daemon=True).start()

    def path(self, q): return self.film if "radarrid" in q or q.get("type") == "movie" else self.ep
    def name(self, q, hi): return os.path.splitext(self.path(q))[0] + (".en.hi.srt" if hi else ".en.srt")

    def serve(self, r):
        u = urllib.parse.urlsplit(r.path); q = dict(urllib.parse.parse_qsl(u.query)); what = u.path.removeprefix("/api/"); body = r.rfile.read(int(r.headers.get("Content-Length") or 0))
        def say(code, d=None):
            b = json.dumps(d).encode() if d is not None else b""; r.send_response(code); r.send_header("Content-Length", str(len(b))); r.end_headers(); r.wfile.write(b)
        if r.headers.get("X-API-KEY") != "k" * 32: return say(401, "no")
        if what != "system/jobs": self.seen.append((r.command, what, q))
        def write(p, t): open(p, "w", newline="").write(t)
        if what == "system/status": return say(200, {"data": {"bazarr_version": "1.6.2"}})
        if what == "system/jobs": return say(200, {"data": list(self.jobs.values())})
        if what == "movies": return say(200, {"data": [{"radarrId": 4, "path": "/other/x.mkv"}, {"radarrId": 5, "path": self.film}] if self.film else []})
        if what == "series": return say(200, {"data": [{"sonarrSeriesId": 8, "path": os.path.dirname(os.path.dirname(self.ep)) + "/"}] if self.ep else []})
        if what == "episodes": return say(200, [{"sonarrEpisodeId": 9, "path": self.ep}] and {"data": [{"sonarrEpisodeId": 9, "path": self.ep}]})
        if what == "episodes/wanted": return say(200, {"data": [{"seriesTitle": "A"}, {"seriesTitle": "B"}, {"seriesTitle": "B"}], "total": 3})
        if what == "movies/wanted": return say(200, {"data": [{"title": "F"}], "total": 1})
        if what.startswith("providers/"):
            if self.limit: return say(500, "All providers are throttled")
            if r.command == "GET":
                return say(200, {"data": [{"provider": c.get("provider", "subdl"), "url": c["id"], "release_info": [c["id"]], "uploader": None, "subtitle": c["id"], "language": c.get("lang", "en"), "forced": "False",
                                           "hearing_impaired": str(c.get("hi", False)), "matches": c.get("matches", ["title", "year"] if "radarrid" in q else ["series", "season", "episode"])} for c in self.found]})
            c = next(c for c in self.found if c["id"] == q["subtitle"])
            self.job("Manually downloading Subtitles", lambda: c["id"] in self.refuse or write(self.name(q, q["hi"] == "True"), c["text"]), "Manually downloaded Subtitles for X"); return say(204)
        if what == "subtitles":
            def sync():
                if self.strict and q.get("no_fix_framerate") != "True": return            # the real one turns down its own result
                t = open(q["path"]).read(); add = lambda m: f"{m[1]}{float(m[2].replace(',', '.')) + self.shift:06.3f}".replace(".", ",")
                write(q["path"], re.sub(r"(\d\d:\d\d:)(\d\d,\d{3})", add, t))
            self.job("Syncing " + q["path"], sync, "Synced " + q["path"]); return say(204)
        if what.endswith("/subtitles") and r.command == "POST":
            text = body.decode().split("\r\n\r\n", 1)[1].rsplit("\r\n--", 1)[0]; fn = re.search(r'filename="([^"]+)"', body.decode())[1]
            self.job("Uploading " + fn, lambda: write(self.name(q, q["hi"] == "true"), text)); return say(204)
        if what.endswith("/subtitles") and r.command == "DELETE": os.remove(q["path"]); return say(204)
        say(404, "?")
