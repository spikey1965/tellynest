"""0.57: "My sports". Each person follows leagues (or only some teams in them), and their Sports page and home row start with those.

The leagues, teams and badges come from Sportarr's list, copied into /config by the server (tools/sport_leagues.py), so Sportarr's key
is never in here and nothing is added to Sportarr. Following only sorts the TV guide: it never books, searches or downloads anything.
What someone follows is kept with their menu (menus table, "sports"), so it's in the backups and goes with the account."""
import json
import os
import re
import unicodedata

from . import db

ID = re.compile(r"lg-\d{6}")
MOST_LEAGUES, MOST_TEAMS = 30, 40
SPORTS = {"Soccer": "Football", "Football": "American football", "Combat": "Boxing and MMA", "Hockey": "Ice hockey", "Motorsport": "Motor racing", "Watersports": "Water sports",
          "Wintersports": "Winter sports", "Gambling": "Poker", "ESports": "Esports", "Gaelic": "Gaelic games"}
# the guide's kinds of sport (live.KINDS) each Sportarr sport can be; "Sport" is a guide entry whose kind isn't known
KINDS = {"Soccer": {"Football"}, "Football": {"NFL"}, "Basketball": {"NBA"}, "Hockey": {"Ice hockey"}, "Combat": {"Boxing and UFC"}, "Motorsport": {"Motor racing"}, "Rugby": {"Rugby"},
         "Cricket": {"Cricket"}, "Golf": {"Golf"}, "Tennis": {"Tennis"}, "Darts": {"Darts"}, "Snooker": {"Snooker"}, "Cycling": {"Cycling"}, "Skiing": {"Skiing"}, "Wintersports": {"Skiing"},
         "Equestrian": {"Horse racing"}}
# shown first, before anything is typed
POPULAR = ("English Premier League", "English League Championship", "FA Cup", "EFL Cup", "UEFA Champions League", "UEFA Europa League", "Scottish Premier League", "English Womens Super League",
           "Boxing", "UFC", "Formula 1", "MotoGP", "PDC Darts", "World Snooker", "English Rugby League Super League", "English Prem Rugby", "United Rugby Championship", "Six Nations Championship",
           "NFL", "NBA", "NHL", "International Test Match Series", "One Day International Series", "Australian Big Bash League", "The Hundred", "Indian Premier League", "PGA Tour", "European Tour",
           "LIV Golf", "ATP World Tour", "WTA Tour", "UCI World Tour", "Spanish La Liga", "Italian Serie A", "German Bundesliga", "French Ligue 1", "FIS Alpine Ski World Cup")
OTHERS = r"scottish|northern irish|irish|welsh|indian|pakistan|egyptian|russian|ukrainian|saudi|women'?s?|under.?\d+|\bu\d\d\b|youth"
# how UK guides write a league, where that isn't its name in the list (a regular expression on title + part title)
WRITTEN = {
    "English Premier League": r"(?<!\w)(?:epl|pl|mnf|premier league)\b", "English League Championship": r"\befl championship\b|sky bet championship|\bchampionship:", "English League 1": r"\bleague (?:1|one)\b",
    "English League 2": r"\bleague (?:2|two)\b", "English National League": r"\bnational league\b", "FA Cup": r"\bfa cup\b", "EFL Cup": r"\befl cup\b|carabao|\bleague cup\b",
    "UEFA Champions League": r"champions league|\bucl\b", "UEFA Europa League": r"europa league|\buel\b", "UEFA Conference League": r"conference league", "Scottish Premier League": r"\bspfl\b|scottish prem",
    "Scottish League Cup": r"scottish league cup|premier sports cup", "Scottish FA Cup": r"scottish (?:fa )?cup", "English Womens Super League": r"\bwsl\b|women'?s super league",
    "Spanish La Liga": r"\bla ?liga\b", "Italian Serie A": r"\bserie a\b", "German Bundesliga": r"(?<!2\. )\bbundesliga\b", "French Ligue 1": r"\bligue 1\b",
    "Boxing": r"(?<!kick)boxing", "UFC": r"\bufc\b", "Bellator": r"bellator", "BKFC": r"\bbkfc\b|bare knuckle",
    "Formula 1": r"\bf1\b|formula (?:1|one)\b", "Formula E": r"formula e\b", "MotoGP": r"moto ?gp",
    "PDC Darts": r"\bdarts\b|premier league darts", "World Snooker": r"snooker", "English Rugby League Super League": r"super league|betfred", "English Prem Rugby": r"(?:gallagher|premiership rugby|prem rugby)",
    "United Rugby Championship": r"\burc\b|united rugby", "French Top 14": r"\btop 14\b", "Six Nations Championship": r"six nations", "European Rugby Champions Cup": r"champions cup",
    "NFL": r"\bnfl\b", "NBA": r"\bnba\b", "NHL": r"\bnhl\b", "MLB": r"\bmlb\b",
    "International Test Match Series": r"\btest\b(?! drive)|\bashes\b", "One Day International Series": r"\bodi\b|one.day international", "Australian Big Bash League": r"\bbbl\b|big bash",
    "Australian Womens Big Bash League": r"\bwbbl\b|women'?s big bash", "Indian Premier League": r"\bipl\b|indian premier league", "The Hundred": r"\bthe hundred\b", "English t20 Blast": r"\bblast\b",
    "PGA Tour": r"\bpga\b(?! championship qualif)", "European Tour": r"dp world|european tour", "LIV Golf": r"\bliv\b", "LPGA Tour": r"\blpga\b", "ATP World Tour": r"\batp\b", "WTA Tour": r"\bwta\b",
    "UCI World Tour": r"\btour de france\b|\bgiro\b|\bvuelta\b|\buci\b|paris.?roubaix|cycling", "FIS Alpine Ski World Cup": r"alpine ski"}
CALLED = {"Manchester United": "Man Utd|Man United", "Manchester City": "Man City", "Tottenham Hotspur": "Spurs", "Wolverhampton Wanderers": "Wolves", "Brighton and Hove Albion": "Brighton",
          "Nottingham Forest": "Nott'?m Forest|Notts Forest", "West Bromwich Albion": "West Brom", "Queens Park Rangers": "QPR", "Sheffield United": "Sheff Utd|Sheff United", "Sheffield Wednesday": "Sheff Wed",
          "Paris Saint-Germain": "PSG|Paris SG|Paris St.?Germain", "Internazionale": "Inter|Inter Milan", "Inter Milan": "Inter|Internazionale", "Hull Kingston Rovers": "Hull KR"}
TAIL = {"united", "city", "town", "county", "rovers", "wanderers", "athletic", "albion", "hotspur", "forest", "fc", "afc", "cf", "f.c.", "argyle", "alexandra", "orient", "victoria", "rlfc", "wildcats", "north", "end"}
NICK = {"Basketball", "Hockey", "Football", "Baseball"}          # "Pistons @ Thunder": the last word is the team
_cache = {}


def _read(name, empty):
    """A file the server writes, read again only when it has changed."""
    p = os.path.join(db.DATA, name)
    try:
        at = os.stat(p).st_mtime_ns
        if _cache.get(name, (None,))[0] != (p, at):
            with open(p) as f:
                _cache[name] = ((p, at), json.load(f))
        return _cache[name][1]
    except (OSError, ValueError):
        return empty


def _plain(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()


_own = {}


def _builtin():
    """0.61: the usual leagues and their teams, for a server without Sportarr. The same ids as Sportarr's, so follows carry over when it's connected."""
    if not _own:
        with open(os.path.join(os.path.dirname(__file__), "leagues_builtin.json")) as f:
            _own.update(json.load(f))
    return _own


def _tv():
    from . import live
    return bool(live.playlist_url())


def leagues():
    """Sportarr's list when there is one. Without it, the built-in one, but only with live TV: a league is no use with nothing to watch it on."""
    d = _read("leagues.json", {})
    got = [x for x in d.get("leagues", []) if isinstance(x, dict) and ID.fullmatch(str(x.get("id"))) and x.get("name")] if isinstance(d, dict) else []
    return got or (_builtin()["leagues"] if _tv() else [])


def known():
    """Every league's teams that are here: {league id: [{name, badge, tsdb}]}"""
    d = _read("league_teams.json", {})
    got = {k: v["teams"] for k, v in d.items() if isinstance(v, dict) and isinstance(v.get("teams"), list)} if isinstance(d, dict) else {}
    return _builtin()["teams"] | got


def followed_ids():
    ids = []
    with db.conn() as c:
        for r in c.execute("SELECT value FROM menus").fetchall():
            try:
                ids += [x["id"] for x in clean(json.loads(r["value"]).get("sports") or [])]
            except (ValueError, AttributeError):
                continue
    return list(dict.fromkeys(ids))


def _card(x):
    b = x.get("badge") or ""
    b = b if b.startswith("https://") else _crest(x["name"])
    return {"id": x["id"], "name": x["name"], "sport": SPORTS.get(x.get("sport"), x.get("sport") or "Other"), "badge": b, "teams": bool(x.get("teams"))}


def _crest(league="", team=""):
    """0.76: the logo from TheSportsDB, where Sportarr hasn't given one"""
    from . import crests
    return crests.team(team) if team else crests.league(league)


def search(q="", sport="", most=60):
    """Leagues by name or sport. With nothing typed: the ones people here are likely to want."""
    every = [_card(x) for x in leagues()]
    count = {}
    for x in every:
        count[x["sport"]] = count.get(x["sport"], 0) + 1
    words = _plain(q)[:60].split()
    rank = {n: i for i, n in enumerate(POPULAR)}
    if words or sport:
        found = [x for x in every if (not sport or x["sport"] == sport) and all(w in _plain(f"{x['name']} {x['sport']}") for w in words)]
        found.sort(key=lambda x: (rank.get(x["name"], 999), not _plain(x["name"]).startswith(" ".join(words)), _plain(x["name"])))
    else:
        found = sorted((x for x in every if x["name"] in rank), key=lambda x: rank[x["name"]])
    return {"ready": bool(every), "total": len(every), "sports": sorted(count, key=lambda s: (-count[s], s)), "leagues": found[:most], "more": max(0, len(found) - most)}


def teams(lid):
    """The league's teams, or None when the server hasn't fetched them yet: then it's asked to (tools/sport_leagues.py, every minute)."""
    t = known().get(lid)
    if t is not None:
        return [{"name": x["name"], "badge": x["badge"] if str(x.get("badge")).startswith("https://") else _crest(team=x.get("tsdb") or "0")} for x in t if isinstance(x, dict) and x.get("name")]
    from . import arrs, sportarr
    if not arrs.host_jobs() and not sportarr.load() and not _read("leagues.json", {}):
        return []                                       # nobody to ask: the whole league can still be followed
    p = os.path.join(db.DATA, "teams-wanted.json")
    try:
        with open(p) as f:
            want = [x for x in json.load(f) if isinstance(x, str) and ID.fullmatch(x)]
    except (OSError, ValueError, TypeError):
        want = []
    if lid not in want:
        with open(p + ".tmp", "w") as f:
            json.dump((want + [lid])[-50:], f)
        os.replace(p + ".tmp", p)
        sportarr.poke()
    return None


def clean(saved):
    """What someone follows, as stored: anything that isn't as expected is left out."""
    out = []
    for x in saved if isinstance(saved, list) else []:
        if isinstance(x, dict) and ID.fullmatch(str(x.get("id"))) and isinstance(x.get("name"), str):
            out.append({"id": x["id"], "name": x["name"][:120], "sport": str(x.get("sport") or "")[:40], "badge": x["badge"] if str(x.get("badge")).startswith("https://") else _crest(x["name"]),
                        "teams": [t[:80] for t in x.get("teams") or [] if isinstance(t, str)][:MOST_TEAMS], "sides": x.get("sides") is not False,
                        "rec": x.get("rec") is True, "remind": x.get("remind") is not False})         # 0.76: book every match; the bell before one starts (only for picked teams)
    return out[:MOST_LEAGUES]


def follow(saved, lid, picked, rec=None, remind=None):
    """The list with this league added, or its teams changed. Names come from Sportarr's list, not from the browser."""
    mine = clean(saved)
    lg = next((x for x in leagues() if x["id"] == lid), None)
    if not lg:
        raise ValueError("That league isn't in the list any more.")
    if len(picked) > MOST_TEAMS:
        raise ValueError(f"Pick {MOST_TEAMS} teams at most, or follow the whole league.")
    if picked:
        if not set(picked) <= {t["name"] for t in teams(lid) or []}:
            raise ValueError("Those teams aren't in this league's list.")
    new = {"id": lid, "name": lg["name"], "sport": lg.get("sport") or "", "badge": lg.get("badge") or "", "teams": list(dict.fromkeys(picked)), "sides": bool(lg.get("teams"))}
    had = next((x for x in mine if x["id"] == lid), {})
    new |= {"rec": bool(picked) and (had.get("rec", False) if rec is None else rec), "remind": had.get("remind", True) if remind is None else remind}
    if any(x["id"] == lid for x in mine):
        return clean([new if x["id"] == lid else x for x in mine])
    if len(mine) >= MOST_LEAGUES:
        raise ValueError(f"You follow {MOST_LEAGUES} leagues already. Take one off first.")
    return clean(mine + [new])


def _word(p):
    return rf"(?<!\w)(?:{p})(?!\w)"


def team_pattern(team, sport, among=()):
    """How a guide might write a team. A shortened name is only used when no other team in the league shortens to it."""
    ways = [re.escape(team)]
    if team in CALLED:
        ways.append(CALLED[team])

    def short(t):
        w = t.split()
        while len(w) > 1 and w[-1].lower() in TAIL:
            w.pop()
        return " ".join(w)

    def nick(t):
        w = t.split()
        return " ".join(w[-2:]) if len(w) > 2 and w[-1] in ("Sox", "Jays", "Wings", "Leafs", "Jackets", "Knights", "Blazers") else w[-1]
    others = [t for t in among if t != team]
    s = short(team)
    # "Manchester" could be either of two teams, so it's nobody's short name
    if s != team and len(s) > 3 and not any(short(o).lower() == s.lower() or o.lower().startswith(s.lower() + " ") for o in others):
        ways.append(re.escape(s))
    if sport in NICK and len(team.split()) > 1 and not any(nick(o) == nick(team) for o in others):
        ways.append(re.escape(nick(team)))
    if sport == "Cricket" and len(team.split()) > 1:             # Sky: "BBL Sydney.S v Melbourne.R"
        w = team.split()
        ways.append(re.escape(" ".join(w[:-1])) + r"\." + re.escape(w[-1][0]))
    return re.compile(_word("|".join(ways)), re.I)


def _league_pattern(name):
    if name in WRITTEN:
        return re.compile(WRITTEN[name], re.I)
    s = re.sub(r"(?i)^(english|the)\s+", "", name).strip()
    return re.compile(_word(re.escape(s).replace(r"\ ", r"[\s\-]+").replace("Womens", "Women'?s").replace("Mens", "Men'?s")), re.I if len(s) > 4 else 0)


def matcher(saved):
    """A function giving the names of the followed leagues a guide event belongs to, [] for none of them."""
    have, rules = known(), []
    for x in clean(saved):
        try:
            among = [t["name"] for t in have[x["id"]]]
        except (KeyError, TypeError):
            among = x["teams"]
        rules.append((x, _league_pattern(x["name"]), [team_pattern(t, x["sport"], rivals(t)[1] or among) for t in x["teams"]]))

    def of(event):
        title, descr = f"{event['name']} {event.get('sub') or ''}", event.get("descr") or ""
        pair = re.search(r"(?i)\s(?:v|vs|vs\.|at|@)\s", title)
        got = []
        for x, league, sides in rules:
            kinds = KINDS.get(x["sport"])
            if event["kind"] != "Sport" and (kinds is None or event["kind"] not in kinds):
                continue
            ladies = re.search(r"(?i)\bwomen'?s?\b|\bwsl\b|\bwbbl\b|\bladies\b|\bw?u-?\d\d\b", title)
            if ladies and not re.search(r"(?i)women|under|ladies|\bu-?\d\d\b", x["name"]) and x["sport"] in ("Soccer", "Rugby", "Cricket", "Basketball", "Golf"):
                continue
            hit = league.search(title)
            if x["name"] == "Boxing" and event["kind"] == "Boxing and UFC":          # "Usyk v Dubois" is boxing unless it says otherwise
                hit = not re.search(r"(?i)\bufc\b|\bmma\b|bellator|\bpfl\b|\bbkfc\b|knuckle|\bone (?:fight|champ|friday)|cage", title)
            if hit and x["name"] == "English Premier League" and re.search(rf"(?i)(?:{OTHERS})\s+(?:premier league|pl)\b", title):
                hit = None
            if sides:
                # any competition the team plays in; the description only counts when the title doesn't say who's playing
                if any(s.search(title) or not pair and s.search(descr) for s in sides):
                    got.append(x["name"])
                elif hit and not pair and not re.search(r"(?i)\w\s+(?:v|vs|versus|against|face|host|take on|at)\s+\w", descr):
                    got.append(x["name"])                       # "Live Premier League" and nothing more: better shown than missed
            elif hit:
                got.append(x["name"])
        return got
    return of


# ---------- 0.61: is this the same game? ----------
VERSUS = re.compile(r"(?i)\s+(?:vs?\.?|versus|@|at|x)\s+")
OTHER_TEAM = re.compile(r"(?i)\bwom[ae]n'?s?\b|\bwsl\b|\bladies\b|\b[wu]?u-?\d\d\b|\bunder.?\d\d\b|\byouth\b|\breserves\b")
_sides_known = {}


def fold(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()


def rivals(name):
    """(the team's name as listed, the other teams its short name could mean, its sport). The lists go back to the 1890s, so another club only counts
    when it's in at least half of the lists this one is in: Manchester City does for United, Burton Swifts doesn't for Burton Albion."""
    n, lists, sport, real = fold(name).strip().lower(), [], "", None
    by = {x["id"]: x.get("sport") or "" for x in leagues()}
    for lid, l in known().items():
        hit = next((t["name"] for t in l if fold(t["name"]).lower() == n), None)
        if hit:
            real, sport = hit, by.get(lid) or sport
            lists.append({t["name"] for t in l})
    count = {}
    for l in lists:
        for t in l:
            count[t] = count.get(t, 0) + 1
    return real, {t for t, k in count.items() if k * 2 >= len(lists)}, sport


def side(name, fight=False):
    """A pattern for one side of a game, as guides and channel names write it. A short name only counts when no other known team could be meant
    ("Manchester" is nobody's), and an unknown team must be written in full, so a different game is never taken for this one."""
    stamp = _cache.get("league_teams.json", (None,))[0]
    key = (name, fight, stamp)
    if key not in _sides_known:
        if len(_sides_known) > 3000:
            _sides_known.clear()
        n = fold(name).strip()
        real, among, sport = (None, set(), "") if fight else rivals(name)
        words = re.findall(r"[A-Za-z0-9'-]+", n)
        if real:
            rx = re.compile(fold(team_pattern(real, sport, among).pattern), re.I)
        elif fight and words and len(words[-1]) > 2:
            rx = re.compile(_word(re.escape(words[-1])), re.I)            # fighters: the surname
        else:
            rx = re.compile(_word("|".join([re.escape(n) or "(?!)"] + ([CALLED[name]] if name in CALLED else []))), re.I)
        _sides_known[key] = rx
    return _sides_known[key]


def sides(name, fight=False):
    """'Burton Albion vs Sheffield Wednesday' -> a pattern for each, or None when it isn't one side against another"""
    p = [x.strip() for x in re.split(r"(?i)\s+(?:vs?\.?|versus)\s+", name or "")]
    if len(p) != 2 or not all(p):
        return None
    return tuple(side(x, fight) for x in p)


def same_game(name, both, title, descr=""):
    """Does this guide entry or channel name say it's this game? Both sides must be there, and it must not be the women's or a youth side's game
    when the one looked for isn't."""
    t = fold(title)
    if OTHER_TEAM.search(t) and not OTHER_TEAM.search(name):
        return False
    if all(rx.search(t) for rx in both):
        return True
    if VERSUS.search(t) or not descr:
        return False                                    # the title names another game
    return all(rx.search(fold(descr)) for rx in both)
