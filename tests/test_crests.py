"""0.76: league and team logos without Sportarr"""
import json, os, subprocess, time
import pytest
from tellynest import crests, db, fixtures, live, livepics, main, mysports, sportart
from test_player import env, no_codes, person, web          # noqa: F401

B = lambda n: f"https://r2.thesportsdb.com/images/media/team/badge/{n}.png"
G = lambda h, a, i=("133837", "133604"), **k: {"strEvent": f"{h} vs {a}", "idHomeTeam": i[0], "idAwayTeam": i[1], "strHomeTeam": h, "strAwayTeam": a, "strHomeTeamBadge": B("home"), "strAwayTeamBadge": B("away"), "strLeague": "EFL Cup",
                                               "strLeagueBadge": B("cup"), "dateEvent": time.strftime("%Y-%m-%d", time.gmtime(time.time() + 86400)), "strTime": "19:45:00"} | k


@pytest.fixture
def sdb(web, monkeypatch, tmp_path):
    png = str(tmp_path / "a.png"); subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red@0.0:s=512x400,format=rgba", "-frames:v", "1", png], check=True); raw = open(png, "rb").read()
    asked = []; monkeypatch.setattr(livepics, "_get", lambda u: raw); monkeypatch.setattr(mysports, "_tv", lambda: True); monkeypatch.setattr(live, "playlist_url", lambda: "http://x/")
    def get(path, key=None):
        asked.append(path)
        if path.startswith("lookupteam"): n = path.split("=")[1]; return {"teams": [{"idTeam": "999" if n == "133601" else n, "strBadge": B("t" + n)}]}
        if path.startswith("lookupleague"): return {"leagues": [{"strLeague": "English Premier League" if "4328" in path else "Wrong One", "strBadge": B("l")}]}
        if path.startswith("eventsround"): return {"events": [G("Everton", "Fulham", ("133615", "133600"))]}
        return {"events": []}
    monkeypatch.setattr(sportart, "_get", get); crests._open.clear(); crests._failed.clear(); crests._mem.update(at=None, data={}); crests._names["for"] = None
    json.dump({"key": "123", "photos": True}, open(f"{db.DATA}/sportsdb.json", "w")); return asked


def test_a_game_brings_both_logos(web, sdb):
    crests.learn([G("Sheffield Wednesday", "Arsenal"), {"strLeague": None, "strHomeTeamBadge": "http://evil/x.png", "idHomeTeam": "5"}]); assert set(crests._load()["urls"]) == {"t133837.png", "t133604.png", "lefl-cup.png"}
    assert crests.sides("Sheffield Wednesday vs Arsenal", ["133837", "133604"]) == [] and crests.copy() == 3 and crests.copy() == 0          # shown once the copy is here
    a, b = crests.sides("Sheffield Wednesday vs Arsenal", ["133837", "133604"]); r = web.get(a["badge"]); assert r.headers["content-type"] == "image/png" and r.content[:4] == b"\x89PNG" and b["name"] == "Arsenal"
    assert int.from_bytes(r.content[16:20], "big") == 160 and r.content[25] == 6                                      # small, and still see-through
    assert [bool(x["badge"]) for x in crests.sides("Sheff Wed v Man Utd", kind="Football")] == [True, False]         # by name, the short one too; the other keeps its initials
    assert crests.sides("Sheffield Wednesday v Arsenal", kind="Rugby") == [] and crests.sides("Sheffield Wednesday Review", kind="Football") == []
    for t in ("\u26bd [EPL] Sheffield Wednesday v \u26bd [EPL] Arsenal", "Sky Bet League: Sheffield Wednesday v Arsenal (Kick-off 3.05pm)", "Sheffield Wednesday v Arsenal Premier League", "Sheffield Wednesday @ Arsenal 27.12"):
        assert [(x["name"], bool(x["badge"])) for x in crests.sides(t, kind="Football")] == [("Sheffield Wednesday", True), ("Arsenal", True)], t
    assert crests.sides("Sheffield Wednesday v Arsenal", kind="Sport") and not crests.sides("Arsenal v Nobody Rovers Town", kind="Sport") and not crests.sides("Arsenal Women v Chelsea Women", kind="Football")
    f = mysports.clean([{"id": "lg-000202", "name": "EFL Cup", "sport": "Soccer", "teams": ["Sheffield Wednesday"]}]); assert f[0]["badge"].startswith("/api/sports/logo/lefl-cup.png")
    sportart._save("EFL Cup", {"next": [sportart._event(G("Sheffield Wednesday", "Arsenal"))]}); g, = fixtures.games(f, []); assert g["sides"][1]["badge"] and g["badge"]
    for bad in ("x.png", "..%2Fplayer.db", "t1.png"): assert web.get("/api/sports/logo/" + bad).status_code == 404


def test_opening_a_league_fetches_its_teams(web, sdb):
    d = web.get("/api/sports/leagues/lg-000001/teams").json(); assert d["ready"] and d["logos"] and len(d["teams"]) == 51 and not any(t["badge"] for t in d["teams"])
    n = int(time.time()); assert crests.ask(n, True) and "eventsround.php?id=4328" in sdb[0]
    while crests.ask(n, True): assert len(sdb) < 60
    assert len(sdb) == len(set(sdb)) and "lookupteam.php?id=133615" not in sdb; crests.copy()                          # Everton came with the round
    d = web.get("/api/sports/leagues/lg-000001/teams").json(); by = {t["name"]: t["badge"] for t in d["teams"]}; assert "logos" not in d and by["Everton"] and by["Arsenal"] and not by["Aston Villa"]      # an answer about another team is thrown away


def test_league_logos_come_by_themselves_and_only_the_right_one(web, sdb):
    n = int(time.time())
    while crests.ask(n): assert len(sdb) < 60
    crests.copy(); got = {x["name"]: x["badge"] for x in web.get("/api/sports/leagues").json()["leagues"]}; assert got["English Premier League"] and not got["UFC"] and not crests.ask(n)


def test_off_without_the_tick_and_sportarrs_own_win(web, sdb):
    crests.learn([G("A", "B")]); crests.copy(); assert crests.team("133837") and mysports.clean([{"id": "lg-000202", "name": "EFL Cup", "badge": "https://x/y.png"}])[0]["badge"] == "https://x/y.png"
    json.dump({"key": "123", "photos": False}, open(f"{db.DATA}/sportsdb.json", "w")); u = "/api/sports/logo/t133837.png"
    assert not crests.team("133837") and web.get(u).status_code == 404 and crests.ask(int(time.time())) is False and "logos" not in web.get("/api/sports/leagues/lg-000001/teams").json()
    assert main.TV_MAY.fullmatch(u) and not main.TV_MAY.fullmatch("/api/sports/mine")


def test_library_doctors_api_key(web, monkeypatch):
    import urllib.error
    from tellynest import ldoctor
    K, seen = "0123456789abcdef" * 2, []
    def call(url, path, token=None, body=None, timeout=15):
        seen.append((path, token))
        if token != K: raise urllib.error.HTTPError(url, 401, "no", {}, None)
        return {"ok": True, "server": "Nest"} if path == "/api/devices/me" else {"name": "Nest", "open": 3}
    monkeypatch.setattr(ldoctor, "_call", call); go = lambda c: web.post("/api/settings/ldoctor", json={"url": "http://ld.test:8790", "code": c})
    assert "didn't accept" in go("f" * 32).json()["detail"] and "pairing code" in go(K[:-3]).json()["detail"] and ldoctor.saved() == {}
    assert go(f" {K}\n").json() == {"server": "Nest"} and seen[-1] == ("/api/devices/me", K) and web.get("/api/dashboard").json()["ldoctor"]["ok"] and K not in web.get("/api/dashboard").text + web.get("/api/settings/ldoctor").text
