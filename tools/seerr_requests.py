#!/usr/bin/env python3
"""Hands Discover requests from the player to Seerr, and tells the player how they're getting on. Run on the NAS as root,
every minute (cron). Seerr's key stays on the server: it's read from Seerr's own settings and never goes into the player.
Does nothing, quickly, when nothing is waiting."""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

SETTINGS = os.environ.get("SEERR_SETTINGS", "/srv/configs/seerr/settings.json")
SEERR = os.environ.get("SEERR_URL", "http://127.0.0.1:5055").rstrip("/") + "/api/v1/"
PLAYER = "mediabuild-player"
SAYS = {2: "requested", 3: "downloading", 4: "partly", 5: "available"}


def player(what, rows=None):
    r = subprocess.run(["docker", "exec", "-i", PLAYER, "python3", "-m", "tellynest.discover", what], input=json.dumps(rows) if rows is not None else "",
                       capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise SystemExit(f"player: {r.stderr.strip()[-300:]}")
    return json.loads(r.stdout) if what == "pending" else None


def seerr(key, path, body=None):
    req = urllib.request.Request(SEERR + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"X-Api-Key": key, "Content-Type": "application/json", "Accept": "application/json"}, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)
        except ValueError:
            return e.code, {}


def main():
    up = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", PLAYER], capture_output=True, text=True, timeout=30).stdout.strip()
    if up != "true":
        return                                  # being updated or stopped: try again next minute
    rows = player("pending")
    if not rows:
        return
    with open(SETTINGS) as f:
        key = json.load(f)["main"]["apiKey"]
    out = []
    for r in rows:
        kind = "movie" if r["kind"] == "film" else "tv"
        if r["state"] == "queued":
            body = {"mediaType": kind, "mediaId": r["tmdb"], "is4k": False} | ({"seasons": "all"} | ({"tvdbId": r["tvdb"]} if r["tvdb"] else {}) if kind == "tv" else {})
            code, d = seerr(key, "request", body)
            if code not in (200, 201, 202):
                msg = str(d.get("message") or d.get("error") or f"Seerr said {code}")
                if code == 409 or "already" in msg.lower():
                    out.append({"key": r["key"], "state": "requested", "note": "Already requested in Seerr"})
                else:
                    out.append({"key": r["key"], "state": "failed", "note": msg})
                print(f"{r['title']}: {code} {msg}")
                continue
            print(f"{r['title']}: sent to Seerr")
        code, d = seerr(key, f"{kind}/{r['tmdb']}")
        info = (d or {}).get("mediaInfo") or {}
        state = SAYS.get(info.get("status"), "requested")
        reqs = info.get("requests") or []
        if state == "requested" and reqs and all(q.get("status") == 1 for q in reqs):
            state = "waiting"                   # Seerr status 1 = pending approval
        if any(q.get("status") == 3 for q in reqs) and state in ("requested", "waiting"):
            out.append({"key": r["key"], "state": "failed", "note": "Declined in Seerr"})
            continue
        if state != r["state"]:
            out.append({"key": r["key"], "state": state, "note": ""})
    if out:
        player("report", out)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError) as e:
        sys.exit(f"{type(e).__name__}: {e}")
