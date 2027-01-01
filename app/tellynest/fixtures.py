"""0.61: the Sports calendar: the coming games of the leagues and teams someone follows, whether or not they're in the TV guide yet.

Games come from TheSportsDB (fetched slowly by sportart.py) and from Sportarr when it's connected. A game that is in the guide gets its
channels, and only then can it be recorded. The guide has to name both sides at the right time: a near miss would record the wrong game."""
import re
import time

from . import crests, live, mysports, sportart

LATE, EARLY = 1800, 900             # a programme covers a game when it's on from about its start (15 min leeway) to at least half an hour in
MOST = 1500


def covers(p, at):
    return p["start"] <= at + EARLY and p["stop"] >= at + LATE


def _pool(f, have, ids):
    """Every known game of a followed league, or of the followed teams in it"""
    x = have.get(f["name"], {})
    games = [g for part in (x.get("games") or {}).values() for g in part.get("list", [])] + (x.get("next") or [])
    games += [e for e in mysports._read("sportarr_events.json", {}).get("events", []) if e.get("league") == f["name"]]
    if not f["teams"]:
        return games
    names = {mysports.fold(t).lower() for t in f["teams"]}
    out = [g for g in games if set(g.get("ids") or []) & set(ids) or {mysports.fold(g.get(k)).lower() for k in ("home", "away")} & names]
    for i in ids:                                       # and in whatever league the team plays in
        lid = have.get(f"team:{i}", {}).get("lg")
        out += [g for part in (have.get(sportart.games_key(lid), {}).get("games") or {}).values() for g in part.get("list", []) if i in (g.get("ids") or [])] if lid else []
    return out + [g for i in ids for g in have.get(f"team:{i}", {}).get("next") or []]


def _key(name):
    return re.sub(r"[^a-z0-9]+", " ", re.sub(r"(?i)\bvs?\b\.?|\bversus\b", "v", mysports.fold(name)).lower()).strip()


def games(follows, events, now=None):
    """events: live.sport()'s, with "mine" filled in. Returns the games in time order."""
    now, have, out, used = int(now or time.time()), sportart._load(), {}, set()
    for f in follows:
        fight = f["sport"] == "Combat"
        for g in _pool(f, have, [i for _, i in sportart._teams(f, 10)]):
            if g.get("off") or g["start"] < now - (3 * 3600 if g["timed"] else 86400):
                continue
            k = (_key(g["name"]), time.strftime("%Y-%m-%d", time.localtime(g["start"])))
            if k in out:
                continue
            both, chans, hit = mysports.sides(g["name"], fight), [], None
            for i, e in enumerate(events):
                if not both or not (covers(e, g["start"]) if g["timed"] else time.strftime("%Y-%m-%d", time.localtime(e["start"])) == k[1]) or fight and not e["live"]:
                    continue
                if mysports.same_game(g["name"], both, f"{e['name']} {e['sub']}", e.get("descr") or ""):
                    chans += [c for c in e["channels"] if all(c["id"] != x["id"] for x in chans)]
                    hit = hit or e
                    used.add(i)
            out[k] = {"name": g["name"], "start": g["start"], "stop": max(c["stop"] for c in chans) if chans else 0, "timed": g["timed"], "league": (g.get("league") if f["teams"] else "") or f["name"], "badge": crests.league(g.get("league")) or f["badge"], "sides": crests.sides(g["name"], g.get("ids"), sport=f["sport"]), "fight": fight,
                      "channels": chans, "from": "games"}
    for i, e in enumerate(events):                      # live in the guide, but not a game known above: a darts night, a race, "Live EFL"
        if i in used or not e["mine"] or not e["live"] or e["stop"] < now:
            continue
        f = next(x for x in follows if x["name"] == e["mine"][0])
        bare = _key(e["name"]) == _key(f["name"]) and e["sub"]
        k = (_key(e["sub"] if bare else e["name"]), time.strftime("%Y-%m-%d", time.localtime(e["start"])))
        if k not in out:
            out[k] = {"name": e["sub"] if bare else e["name"], "start": e["start"], "stop": e["stop"], "timed": True, "league": f["name"], "badge": f["badge"], "sides": crests.sides(e["sub"] if bare else e["name"], sport=f["sport"]), "fight": e["fight"], "channels": e["channels"], "from": "guide"}
    return sorted(out.values(), key=lambda g: g["start"])[:MOST]


def looking(follows):
    """Leagues whose games are still being fetched (one request every few seconds), so the page can say so"""
    have, out = sportart._load(), []
    for f in follows:
        names = [f"team:{i}" for _, i in sportart._teams(f, 10)] if f["teams"] else [f["name"]] if f["name"] in sportart.IDS else []
        names = [n for n in names if not have.get(n, {}).get("wrong")]
        if any("season" not in have.get(n, {}) for n in names) or any(p not in (have.get(k, {}).get("games") or {}) for k, w in sportart.wanted(names, have).items() for p in w["parts"]):
            out.append(f["name"])
    return out
