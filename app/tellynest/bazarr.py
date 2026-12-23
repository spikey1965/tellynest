"""0.69: talks to Bazarr: find subtitles, try different ones, fix their timing, put the old ones back.

Stands alone (nothing from the rest of the player), because the NAS's own job (tools/subtitles.py) uses this file too: there the
key stays out of the player. `real` turns the player's path of a file into the path where this is running.

Bazarr answers "204" as soon as something is queued, so what counts here is whether the subtitle files changed."""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

CUE = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{3})")
OURS = re.compile(r"([a-z]{2})(?:\.(hi|forced))?")            # the names Bazarr gives: Film.en.srt, Film.en.hi.srt
LIMIT = "The subtitle sites have reached their limit for now. Try again tomorrow."
TRIES, POLL, DOWNLOAD, SYNC = 3, 1, 240, 900


class Fail(Exception):
    pass


# ---------- the files next to a video ----------
def sidecars(path):
    """{name after the video's own name, without .srt: text}"""
    stem, folder, out = os.path.splitext(os.path.basename(path))[0], os.path.dirname(path), {}
    try:
        for n in sorted(os.listdir(folder)):
            if n.startswith(stem + ".") and n.lower().endswith(".srt"):
                with open(os.path.join(folder, n), "rb") as f:
                    raw = f.read(10_000_000)
                try:
                    out[n] = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    out[n] = raw.decode("cp1252", "replace")
    except OSError:
        pass
    return out


def tag(path, name):
    """(language, 'hi' / 'forced' / '') of a file Bazarr named, or None"""
    m = OURS.fullmatch(name[len(os.path.splitext(os.path.basename(path))[0]) + 1:-4])
    return m and (m[1], m[2] or "")


def cues(text):
    out, lines, i = [], text.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 0
    while i < len(lines):
        m = CUE.search(lines[i])
        i += 1
        if not m:
            continue
        g, said = [int(x or 0) for x in m.groups()], []
        while i < len(lines) and lines[i].strip():
            said.append(lines[i].strip())
            i += 1
        out.append((g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000, g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000, " ".join(said)))
    return out


def print_of(text):
    """The same for two copies with the same words at the same times, whatever the line ends or numbering"""
    return "t:" + hashlib.sha1(json.dumps(cues(text) or text.strip()).encode(), usedforsecurity=False).hexdigest()


def prints(files):
    return {n: print_of(t) for n, t in files.items()}


def _mark(c):
    return "c:" + hashlib.sha1(json.dumps([c.get("provider"), c.get("url"), c.get("release_info"), c.get("uploader")]).encode(), usedforsecurity=False).hexdigest()


def moved(a, b):
    """How far the lines of b are from a, in seconds: (typical, largest)"""
    a, b = cues(a), cues(b)
    d = sorted(y[0] - x[0] for x, y in zip(a, b)) if len(a) == len(b) else []
    return (d[len(d) // 2], max(abs(d[0]), abs(d[-1]))) if d else (None, None)


# ---------- Bazarr ----------
class Bazarr:
    def __init__(self, url, key, real=lambda p: p, name="Bazarr"):
        self.base, self.key, self.real, self.name = url.rstrip("/") + "/api/", key, real, name

    def call(self, what, method="GET", timeout=30, upload=None, /, **q):
        url, head, data = self.base + what + ("?" + urllib.parse.urlencode(q, doseq=True) if q else ""), {"X-API-KEY": self.key, "Accept": "application/json"}, None
        if upload:
            b, (name, text) = uuid.uuid4().hex, upload
            data = (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/x-subrip\r\n\r\n').encode() + text.encode() + f"\r\n--{b}--\r\n".encode()
            head["Content-Type"] = "multipart/form-data; boundary=" + b
        elif method != "GET":
            data, head["Content-Type"] = b"", "application/x-www-form-urlencoded"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, method=method, headers=head), timeout=timeout) as r:
                raw = r.read()
                return json.loads(raw) if raw.strip() else None
        except urllib.error.HTTPError as e:
            said = e.read(2000).decode("utf-8", "replace")
            if "throttled" in said:
                raise Fail(LIMIT) from None
            raise Fail(f"{self.name} said {e.code}" + (" (is the API key right?)" if e.code == 401 else "") + ".") from None
        except (OSError, ValueError) as e:
            raise Fail(f"{self.name} didn't answer ({e.__class__.__name__}).") from None

    def rows(self, what, **q):
        d = self.call(what, "GET", 60, **q)
        d = d.get("data") if isinstance(d, dict) else d
        return d if isinstance(d, list) else []

    # ----- which film or episode this file is -----
    def find(self, job):
        tail = lambda p, n: (p or "").replace("\\", "/").rstrip("/").split("/")[-n:]
        if job["season"] is None:
            it = next((m for m in self.rows("movies") if tail(m.get("path"), 2) == tail(job["path"], 2)), None)
            if not it:
                raise Fail(f"{self.name} doesn't know this film yet.")
            return {"film": True, "id": it["radarrId"], "path": it["path"], "ids": {"radarrid": it["radarrId"]}}
        folders = set(tail(job["path"], 4)[:-1])
        for s in self.rows("series"):
            if tail(s.get("path"), 1)[0] in folders:
                for e in self.rows("episodes", **{"seriesid[]": s["sonarrSeriesId"]}):
                    if tail(e.get("path"), 2) == tail(job["path"], 2):
                        i = e["sonarrEpisodeId"]
                        return {"film": False, "id": i, "path": e["path"], "ids": {"seriesid": s["sonarrSeriesId"], "episodeid": i}}
        raise Fail(f"{self.name} doesn't know this episode yet.")

    # ----- wait for something it queued -----
    def jobs(self):
        return {j["job_id"]: j for j in self.rows("system/jobs")}

    def queued(self, needle, most, what, method, upload=None, /, **q):
        """Ask for something and wait until its job has left the queue. needle: what the job's name holds."""
        was = set(self.jobs())
        self.call(what, method, 30, upload, **q)
        mine, end, none = None, time.monotonic() + most, 0
        while time.monotonic() < end:
            now = self.jobs()
            if mine is None:
                new = [i for i, j in now.items() if i not in was and needle.lower() in (j.get("job_name") or "").lower()]
                mine = min(new, default=None)
                none += 1
                if mine is None and none > 5:
                    return                          # finished and gone from its list already
            if mine is not None and (now.get(mine) or {}).get("status") not in ("pending", "running"):
                return
            time.sleep(POLL)
        raise Fail(f"{self.name} is taking too long. Try again later.")

    # ----- put a text in place, or take one away -----
    def put(self, it, name, text):
        lang, kind = tag(it["path"], name)
        up = f"tellynest-{uuid.uuid4().hex[:8]}.srt"
        self.queued(up, SYNC, "movies/subtitles" if it["film"] else "episodes/subtitles", "POST", (up, text), language=lang,
                    hi=str(kind == "hi").lower(), forced=str(kind == "forced").lower(), **it["ids"])

    def drop(self, it, name):
        lang, kind = tag(it["path"], name)
        self.call("movies/subtitles" if it["film"] else "episodes/subtitles", "DELETE", language=lang, hi=str(kind == "hi").lower(), forced=str(kind == "forced").lower(),
                  path=os.path.join(os.path.dirname(it["path"]), name), **it["ids"])

    def back(self, it, path, want):
        """Make the files Bazarr looks after what they were. True when they are."""
        now = sidecars(path)
        for n in now:
            if n not in want and tag(path, n):
                self.drop(it, n)
        for n, t in want.items():
            if tag(path, n) and (n not in now or print_of(now[n]) != print_of(t)):
                self.put(it, n, t)
        return prints(sidecars(path)) == prints(want)

    def keep(self, it, path, name):
        """Its own upgrades would swap this for a better-scoring one, perhaps the one that was just turned down. An uploaded one it leaves alone."""
        text = sidecars(path).get(name)
        try:
            if text and tag(path, name):
                self.put(it, name, text)
        except Fail:
            pass
        now = sidecars(path).get(name)
        return now is not None and (not text or print_of(now) == print_of(text))

    # ----- the four things people can ask for -----
    def get(self, job):
        it, path = self.find(job), self.real(job["path"])
        before, tried, new = sidecars(path), set(job["tried"]), []
        d = self.call("providers/movies" if it["film"] else "providers/episodes", "GET", 240, **({"radarrid": it["id"]} if it["film"] else {"episodeid": it["id"]}))
        d = d.get("data") if isinstance(d, dict) else d
        fit, left = [], 0
        for c in d if isinstance(d, list) else []:
            m = set(c.get("matches") or [])
            sure = "hash" in m or ({"title", "year"} <= m or "imdb_id" in m if it["film"] else {"series", "season", "episode"} <= m)
            if not sure or c.get("forced") == "True" or (c.get("language") or "").split("-")[0].split(":")[0] != job["lang"]:
                continue
            left += 1
            if _mark(c) not in tried:
                fit.append(c)
        if not fit:
            raise Fail("No others were found." if left or job["what"] == "other" else "None were found for this one.")
        dirty = False
        for c in fit[:TRIES]:
            new.append(_mark(c))
            start = prints(sidecars(path))
            self.queued("manually download", DOWNLOAD, "providers/movies" if it["film"] else "providers/episodes", "POST", hi=c.get("hearing_impaired") or "False", forced="False",
                        original_format="False", provider=c["provider"], subtitle=c["subtitle"], **it["ids"])
            now = prints(sidecars(path))
            name = next((n for n, p in now.items() if start.get(n) != p), None)
            if not name:
                continue
            dirty = True
            if now[name] in tried or now[name] in prints(before).values():          # another site's copy of one they've seen
                continue
            for n in now:                          # anything an attempt before this one left behind
                if n not in before and n != name and tag(path, n):
                    self.drop(it, n)
            for n, t in before.items():
                if n != name and tag(path, n) and now.get(n) != print_of(t):
                    self.put(it, n, t)
            self.keep(it, path, name)
            return {"ok": True, "note": "New subtitles are on.", "name": name, "changed": True, "tried": new}
        if dirty and not self.back(it, path, before):
            return {"ok": False, "note": "No others were found, and the old ones couldn't all be put back.", "changed": True, "tried": new}
        return {"ok": False, "note": "No others were found." if dirty else "Some were found, but couldn't be downloaded. The sites may have reached their limit: try again tomorrow.",
                "tried": new if dirty else []}

    def sync(self, job):
        it, path = self.find(job), self.real(job["path"])
        kind, was = tag(path, job["sub"]), sidecars(path).get(job["sub"])
        if not kind or was is None:
            raise Fail("Those subtitles have gone.")
        where = os.path.join(os.path.dirname(it["path"]), job["sub"])
        # first with a check on the speed too (film against TV speed: lines that drift further and further out). It's strict and often leaves
        # everything as it was, even subtitles that are plainly late; then only the start is matched
        for shift_only in ("False", "True"):
            self.queued("sync", SYNC, "subtitles", "PATCH", action="sync", language=kind[0], path=where, type="movie" if it["film"] else "episode", id=it["id"],
                        forced=str(kind[1] == "forced"), hi=str(kind[1] == "hi"), no_fix_framerate=shift_only)
            now = sidecars(path).get(job["sub"])
            if now is None or print_of(now) != print_of(was):
                break
        if now is None:
            self.put(it, job["sub"], was)
            raise Fail("The timing couldn't be worked out, so nothing was changed.")
        if print_of(now) == print_of(was):
            return {"ok": True, "note": "The timing couldn't be improved, so it's as it was.", "name": job["sub"], "changed": False}
        usual, most = moved(was, now)
        if most is not None and most < .15:
            self.back(it, path, sidecars(path) | {job["sub"]: was})
            return {"ok": True, "note": "The timing already matches the sound.", "name": job["sub"], "changed": prints(sidecars(path)).get(job["sub"]) != print_of(was)}
        self.keep(it, path, job["sub"])
        n = "" if usual is None or abs(usual) < .1 else f" They're {abs(usual):.1f} s {'later' if usual > 0 else 'earlier'} now."
        return {"ok": True, "note": "Timing changed to match the sound." + n, "name": job["sub"], "changed": True}

    def undo(self, job):
        it, path = self.find(job), self.real(job["path"])
        want = {n: t for n, t in job["old"].items()}
        if not self.back(it, path, want):
            raise Fail("The old ones couldn't all be put back.")
        return {"ok": True, "note": "The old subtitles are back.", "name": job["sub"] if job["sub"] in want else next(iter(want), ""), "changed": True}

    def run(self, job):
        """Never raises: there's always an answer for the person waiting."""
        try:
            return {"id": job["id"]} | {"find": self.get, "other": self.get, "sync": self.sync, "undo": self.undo}[job["what"]](job)
        except Fail as e:
            return {"id": job["id"], "ok": False, "note": str(e)}
        except Exception as e:
            return {"id": job["id"], "ok": False, "note": f"Something went wrong ({e.__class__.__name__})."}

    def missing(self):
        """What it's still looking for: {"episodes": n, "shows": [[name, n]], "films": [name]}"""
        shows = {}
        for r in self.rows("episodes/wanted", start=0, length=-1):
            shows[r.get("seriesTitle") or "?"] = shows.get(r.get("seriesTitle") or "?", 0) + 1
        return {"episodes": sum(shows.values()), "shows": sorted(shows.items(), key=lambda x: (-x[1], x[0])),
                "films": sorted(r.get("title") or "?" for r in self.rows("movies/wanted", start=0, length=-1))}


def together(parts):
    """One list from several Bazarrs (the usual one and a 4K one)"""
    shows = {}
    for p in parts:
        for n, k in p["shows"]:
            shows[n] = shows.get(n, 0) + k
    return {"made": int(time.time()), "episodes": sum(shows.values()), "shows": sorted(shows.items(), key=lambda x: (-x[1], x[0])), "films": sorted(f for p in parts for f in p["films"])}
