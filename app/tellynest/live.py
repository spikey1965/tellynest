"""Live TV from a Tunerkit output: channel list, guide and streams.

Tunerkit opens the provider once per channel, shares it between viewers, and refuses when every connection is in use.
Settings: <data>/livetv.json  {"playlist": "http://tunerkit:8795/o/<token>/playlist.m3u"}   (private: it holds the token)
Every channel is converted: broadcasts are often interlaced or damaged, which browsers can't show as they are."""
import urllib.parse
import socket
import functools
import gzip
import http.client
import io
import json
import logging
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime

from defusedxml.ElementTree import iterparse

from . import auth, db, media, settings

log = logging.getLogger("tellynest.live")
REFRESH = 3600
GUIDE_AHEAD = 7 * 24 * 3600
WAIT_FOR_SLOT = 9               # Tunerkit keeps a channel open for 5 s after its last viewer leaves
WINDOW = 150                    # 2-second parts kept, so about 5 minutes of pause
state = {"last": None, "error": None}
_lock = threading.Lock()


def _saved():
    try:
        with open(os.path.join(db.DATA, "livetv.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _tuner():
    try:
        from tnlive import addon
        return addon if addon.state["started"] else None
    except ImportError:
        return None


def builtin():
    """True when live TV comes from the built-in tuner (the add-on) rather than a Tunerkit address"""
    return bool(_saved().get("builtin") and _tuner())


def playlist_url():
    d = _saved()
    t = _tuner() if d.get("builtin") else None
    return t.playlist_url() if t else d.get("playlist")     # add-on not running: back to the Tunerkit address, if there is one


def use_builtin(on):
    """Switch live TV between the built-in tuner and the Tunerkit address. The Tunerkit address is kept, to go back to."""
    if on and not _tuner():
        raise ValueError("The built-in tuner isn't running.")
    d = _saved() | {"builtin": bool(on)}
    path = os.path.join(db.DATA, "livetv.json")
    with open(os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(d, f)
    os.replace(path + ".tmp", path)
    refresh()


ADDRESS = re.compile(r"(https?://[^/\s]+)/o/([^/\s]+)/playlist\.m3u8?")


def set_playlist(url):
    """Use another Tunerkit address, once it has been seen to work."""
    url = url.strip()
    if not ADDRESS.fullmatch(url):
        raise ValueError("That isn't a Tunerkit playlist address. In Tunerkit, copy the output's M3U link. It ends in playlist.m3u.")
    try:
        with urllib.request.urlopen(url, timeout=20) as r:
            n = len(parse_m3u(r.read(20_000_000).decode("utf-8", "replace")))
    except (OSError, ValueError, http.client.HTTPException):
        raise ValueError("Tunerkit didn't answer at that address. Nothing was changed.")
    if not n:
        raise ValueError("That address has no channels in it. Nothing was changed.")
    path = os.path.join(db.DATA, "livetv.json")
    with open(os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:       # it's private: anyone who has it can watch
        json.dump(_saved() | {"playlist": url, "builtin": False}, f)
    os.replace(path + ".tmp", path)
    refresh()


def every_channel():
    """For the admin's list, hidden ones too"""
    off = set(settings.get("hidden"))
    with db.conn() as c:
        return [{"id": r["id"], "num": r["num"], "name": r["name"], "group": r["grp"], "on": r["id"] not in off} for r in c.execute(f"SELECT * FROM live_channels WHERE id {MAIN} ORDER BY ord")]


def stream_url(cid):
    base, token = ADDRESS.fullmatch(playlist_url()).groups()
    return f"{base}/s/{token}/{int(cid)}.ts"


def clean(text):
    """Keep the private token out of logs and messages."""
    return re.sub(r"/([os])/[^/\s]+/", r"/\1/***/", str(text))


def parse_m3u(text):
    out, info = [], None
    for line in text.splitlines():
        if line.startswith("#EXTINF"):
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', line))
            name = re.sub(r'^#EXTINF:[^,"]*(?:[\w-]+="[^"]*"\s*)*,', "", line).strip()
            info = (attrs.get("tvg-chno", ""), name or attrs.get("tvg-name", ""), attrs.get("group-title", "") or "Other", attrs.get("tvg-logo", ""))
        elif info and not line.startswith("#"):
            m = re.search(r"/s/[^/]+/(\d+)\.ts$", line.strip())
            if m:
                num, name, group, logo = info
                out.append((int(m[1]), len(out), num, name, group, logo if logo.startswith(("http://", "https://")) else ""))
            info = None
    return out


def parse_guide(fh, names, now):
    """Programmes from an hour ago to a week ahead. Filler (a title that is only the channel's name) is left out."""
    when = lambda s: int(datetime.strptime(s, "%Y%m%d%H%M%S %z").timestamp())
    root = None
    for event, el in iterparse(fh, events=("start", "end")):
        if root is None:
            root = el
        if event == "end" and el.tag == "programme":
            m = re.fullmatch(r"tk(\d+)", el.get("channel", ""))
            cid = int(m[1]) if m else None
            if cid in names:
                a, b = when(el.get("start")), when(el.get("stop"))
                title = NEW.sub("", (el.findtext("title") or "").strip())
                if b > now - 3600 and a < now + GUIDE_AHEAD and title and title != names[cid]:
                    icon = el.find("icon")
                    icon = icon.get("src", "") if icon is not None else ""
                    cats = ", ".join(dict.fromkeys((x.text or "").strip() for x in el.findall("category") if (x.text or "").strip()))[:200]
                    yield (cid, a, b, title, el.findtext("sub-title") or "", (el.findtext("desc") or "")[:600],
                           icon[:1000] if icon.startswith(("http://", "https://")) else "", cats)
            root.clear()


MAIN = "NOT IN (SELECT channel FROM live_extra)"          # the main list: what the home page, Sports and the TV app use


def _lists():
    """0.65: every country's list, from the built-in tuner. The main list carries on without them when they can't be read."""
    if not builtin():
        return []
    try:
        return _tuner().other_lists()
    except Exception as e:
        log.warning("live TV lists: %s: %s", type(e).__name__, clean(e))
        return []


def _keep_lists(c, main, lists):
    """Keep them. Returns [(names, guide)] for the channels that aren't in the main list."""
    for t in ("live_lists", "live_list_channels", "live_extra"):
        c.execute(f"DELETE FROM {t}")
    if len(lists) < 2:
        return []
    out, mine = [], {x[0] for x in main}
    for n, (lid, name, text, xml) in enumerate(lists):
        chans = main if text is None else parse_m3u(text)
        c.execute("INSERT INTO live_lists VALUES(?,?,?)", (lid, n, name))
        c.executemany("INSERT OR IGNORE INTO live_list_channels VALUES(?,?,?,?)", [(lid, x[0], x[1], x[2]) for x in chans])
        new = [x for x in chans if x[0] not in mine]
        mine |= {x[0] for x in new}
        c.executemany("INSERT OR IGNORE INTO live_channels VALUES(?,?,?,?,?,?)", [(x[0], 100000 * n + x[1], *x[2:]) for x in new])
        c.executemany("INSERT OR IGNORE INTO live_extra VALUES(?)", [(x[0],) for x in new])
        if new:
            out.append(({x[0]: x[3] for x in new}, xml))
    return out


def which(c, want):
    """The list asked for when there is one, else None: the main list"""
    r = c.execute("SELECT id FROM live_lists WHERE id=? AND ord>0", (want,)).fetchone() if want else None
    return r["id"] if r else None


def refresh():
    url = playlist_url()
    if not url:
        return
    with _lock:
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                chans = parse_m3u(r.read(20_000_000).decode("utf-8", "replace"))
            if not chans and builtin():           # a new IPTV source: nothing has been switched on yet, which isn't a fault
                with db.conn() as c:
                    for t in ("live_channels", "live_prog", "live_lists", "live_list_channels", "live_extra"):
                        c.execute(f"DELETE FROM {t}")
                state.update(last=int(time.time()), error="No channels are switched on yet. An admin can turn them on in Settings > Live TV & DVR, under Channels.")
                return
            if not chans:
                raise ValueError("the channel list is empty")
            lists = _lists()
            with db.conn() as c:
                c.execute("DELETE FROM live_channels")
                c.executemany("INSERT OR IGNORE INTO live_channels VALUES(?,?,?,?,?,?)", chans)
                extra = _keep_lists(c, chans, lists)
            with urllib.request.urlopen(re.sub(r"playlist\.m3u8?$", "epg.xml.gz", url), timeout=120) as r, gzip.GzipFile(fileobj=r) as g:
                progs = list(parse_guide(g, {x[0]: x[3] for x in chans}, time.time()))
            for names, xml in extra:
                progs += parse_guide(io.BytesIO(xml), names, time.time())
            with db.conn() as c:
                c.execute("DELETE FROM live_prog")
                c.executemany("INSERT OR IGNORE INTO live_prog(channel, start, stop, title, sub, descr, icon, cat) VALUES(?,?,?,?,?,?,?,?)", progs)
            state.update(last=int(time.time()), error=None)
            log.info("live TV: %s channels, %s programmes", len(chans), len(progs))
        except Exception as e:          # keep showing the last good list
            state["error"] = ("The channel list couldn't be updated" if builtin() else "Tunerkit can't be reached") + ", so this list may be out of date."
            log.warning("live TV refresh: %s: %s", type(e).__name__, clean(e))
            return
        try:                            # so the first person on Sports or Home doesn't wait for it
            sport("")
        except Exception as e:
            log.warning("live sport: %s: %s", type(e).__name__, clean(e))


def _tuner_up(stopped, tries=60):
    """The built-in tuner answers on this same server, which starts listening a moment after this thread does. Without the wait, every restart showed an error until the next try."""
    if not builtin():
        return
    at = urllib.parse.urlsplit(playlist_url())
    for _ in range(tries):
        try:
            socket.create_connection((at.hostname, at.port), 1).close()
            return
        except OSError:
            if stopped.wait(.5):
                return


def refresh_forever(stopped):
    _tuner_up(stopped)
    while True:
        refresh()
        if stopped.wait(120 if state["error"] else REFRESH):
            return


def booked(c, user):
    """What this person has booked. Someone else's booking doesn't show, so they can press Record and share it."""
    from . import recorder
    return {tuple(r) for r in c.execute(f"SELECT channel, start FROM recordings WHERE status IN ('scheduled','recording') AND {recorder.MINE}", {"u": user})}


def seen(s):
    """Remember a channel that's been on for two minutes, for "Recently watched channels". Ones flicked past don't count."""
    now = time.time()
    if now - s.began < 120 or now - getattr(s, "noted", 0) < 60:
        return
    s.noted = now
    with db.conn() as c:
        c.execute("INSERT INTO live_seen VALUES(?,?,?) ON CONFLICT(username, channel) DO UPDATE SET at=excluded.at", (s.user, s.channel["id"], int(now)))
        c.execute("DELETE FROM live_seen WHERE username=? AND channel NOT IN (SELECT channel FROM live_seen WHERE username=? ORDER BY at DESC LIMIT 40)", (s.user, s.user))


def channels(user, want=None):
    now = int(time.time())
    with db.conn() as c:
        favs = {r[0] for r in c.execute("SELECT channel FROM live_fav WHERE username=?", (user,))}
        seen = {r[0]: r[1] for r in c.execute("SELECT channel, at FROM live_seen WHERE username=?", (user,))}
        bk = booked(c, user)
        guide = {}
        for r in c.execute("SELECT * FROM live_prog WHERE stop>? AND start<? ORDER BY channel, start", (now, now + 12 * 3600)):
            g = guide.setdefault(r["channel"], [])
            if len(g) < 2:
                g.append({k: r[k] for k in ("start", "stop", "title", "sub", "descr")} | {"rec": (r["channel"], r["start"]) in bk})
        out, off = [], set(settings.get("hidden", c))
        at = which(c, want)
        lists = [{"id": r["id"], "name": r["name"], "main": not r["ord"]} for r in c.execute("SELECT * FROM live_lists ORDER BY ord")]
        for r in c.execute("SELECT ch.id, l.num, ch.name, ch.grp, ch.logo FROM live_list_channels l JOIN live_channels ch ON ch.id=l.channel WHERE l.list=? ORDER BY l.ord" if at else
                           f"SELECT * FROM live_channels WHERE id {MAIN} ORDER BY ord", (at,) if at else ()).fetchall():
            if r["id"] in off:
                continue
            g = guide.get(r["id"], [])
            on = g[0] if g and g[0]["start"] <= now else None
            out.append({"id": r["id"], "num": r["num"], "name": r["name"], "group": r["grp"], "logo": r["logo"], "sport": sporty(r["name"], r["grp"]),
                        "fav": r["id"] in favs, "seen": seen.get(r["id"], 0), "now": on, "next": (g[1] if len(g) > 1 else None) if on else (g[0] if g else None)})
            if EVENTS.search(r["grp"]):
                out[-1] |= slot(c, r, on, now)
    return {"channels": out, "error": state["error"], "time": now, "lists": lists, "list": at or next((x["id"] for x in lists if x["main"]), None)}


# ---------- 0.51: live sport, straight from the guide ----------
# Only titles that start with "Live" count: the guides list repeats and old matches as "A v B" too, so that's the one reliable sign.
SPORT_CH = re.compile(r"(?i)sky sports|tnt sport|premier sports|eurosport|^mutv$|^lfctv$")
NOT_SPORT_CH = re.compile(r"(?i)^sky sports news|irish version|uk version")
# 0.61: which channels "Sports only" shows in Live TV. Only for showing: what counts as a sport recording (and is deleted after a while) stays with SPORT_CH
SPORTY = re.compile(r"(?i)\bsports?\b|sportsnet|sportv|\bespn|eurosport|\bdazn|\bbein\b|\btsn\b|\bufc\b|\bwwe\b|\baew\b|\bnfl\b|\bnba\b|\bnhl\b|\bmlb\b|motogp|\bf1\b|setanta|supersport|premier league|\befl\b|laliga|"
                    r"bundesliga|serie a\b|\bboxing\b|\bfight\b|\bgolf\b|\btennis\b|\bcricket\b|\brugby\b|\bracing\b|\bdarts\b|\bmutv\b|\blfctv\b|\bstadium\b")
NOT_SPORTY = re.compile(r"(?i)24/7|\bkids?\b|\bmovies?\b|\bcinema\b|\bradio\b|\bfood\b")


# 0.64: groups that are a section of their own, like DAZN and PPV: numbered channels that are empty until there's an event
EVENTS = re.compile(r"(?i)\bdazn|\bppv\b|pay.per.view|box office")
ALIKE = re.compile(r"[a-z0-9]+")


def slot(c, r, on, now):
    """Where a channel goes in its section: 0 an event that's on, 1 one that's coming (soonest first), 2 a channel that always shows
    something, 3 an event that has ended, 4 nothing"""
    if on:
        t = on["title"].lower()
        if re.search(r" \(ended \d{1,2} [a-z]{3}\)$", t):
            return {"slot": 3}
        return {"slot": 2 if set(ALIKE.findall(t)) - {"uk", "hd"} <= set(ALIKE.findall(r["name"].lower())) else 0}
    p = c.execute("SELECT start, title FROM live_prog WHERE channel=? AND start>? ORDER BY start LIMIT 1", (r["id"], now)).fetchone()
    return {"slot": 1, "coming": dict(p)} if p else {"slot": 4}


def sporty(name, group=""):
    """By its name, or because the provider's group is only for sport ("UK Sports", not "News & Sport")"""
    if NOT_SPORTY.search(name or ""):
        return False
    if EVENTS.search(group or "") and not re.search(r"(?i)movie|cinema|film", group):          # "Live Event 04" in PPV
        return True
    return bool(SPORTY.search(name or "") or re.search(r"(?i)\bsports?\b", group or "") and not re.search(r"(?i)news|entertain|general|movie|kids|&|\band\b", group or ""))


NOT_EVENT = re.compile(r"(?i)highlight|hlts|classics|reload|magazine|review|preview|rewind|replay|\bshow\b|wrap|news|insiders|fantasy|good morning|build.?up|countdown|reaction")
KINDS = (("Darts", r"darts"), ("Cricket", r"cricket|\bodi\b|\bt20\b|\btest\b|\bbbl\b|\bipl\b|ashes"), ("NFL", r"\bnfl\b"), ("NBA", r"\bnba\b"),
         ("Ice hockey", r"\bnhl\b|\beihl\b|ice hockey"), ("Rugby", r"rugby|\burc\b|top 14|premiership rugby|six nations|super league"),
         ("Golf", r"golf|\bpga\b|\bwtgl\b|\bliv\b|ryder"), ("Cycling", r"cycl|tour de"), ("Tennis", r"tennis|\batp\b|\bwta\b|wimbledon"),
         ("Snooker", r"snooker"), ("Boxing and UFC", r"boxing|\bufc\b|fight"), ("Horse racing", r"horse|sky sports racing|racecourse|\bhurdle|chase\b|stakes"),
         ("Motor racing", r"\bf1\b|formula|motogp|indycar|nascar|grand prix|rally"), ("Skiing", r"\bski"), ("Football", r"football|premier league|\bpl\b|\befl\b|laliga|la liga|serie a|bundesliga|ligue 1|supercup|\bcup\b|\bspfl\b|\bwsl\b|\bmnf\b|champions league|europa"))


@functools.lru_cache(20000)          # 0.75.1: the guide's texts hardly change, and working them out again took a second for every press on Sports
def sport_kind(text):
    for name, rx in KINDS:
        if re.search(rx, text, re.I):
            return name
    return "Sport"


NEW = re.compile(r"(?i)\s*\[new\]\s*$")          # some guides end a title with it


@functools.lru_cache(20000)
def sport_title(title):
    """'Live World Darts Championship' -> 'World Darts Championship', or None when it isn't live sport"""
    m = re.match(r"(?i)live\b:?\s*(.+)", (title or "").strip())
    if not m or NOT_EVENT.search(m[1]):
        return None
    return NEW.sub("", m[1])


# ---------- 0.61.5: live sport on channels that aren't for sport: BBC, ITV, Channel 4... Only for showing. What counts as a sport recording
# (kept in the sports folder, deleted after a while) stays with is_sport_channel and the word Live. ----------
SPORT_CAT = re.compile(r"(?i)\b(sports?|football|soccer|rugby|cricket|tennis|golf|darts|snooker|athletics|cycling|motor ?sports?|basketball|hockey|horse racing|olympics?|skiing)\b")
OTHER_CAT = re.compile(r"(?i)talk|classic|wrestling|fishing|movie|film|comedy|drama|documentary|factual|children|entertainment|music|news|cooking|cartoon")
PAIR = re.compile(r"(?i)\w\S*\s+(?:v|vs|vs\.|versus)\s+\w")
OLD = re.compile(r"(?i)^\W*(?:extended |the best |a look back|best of|all the |uchafbwyntiau|classic|another chance|repeat)|\bhighlights\b|\baction from\b|\blook(?:ing)? back\b|\bfirst shown\b|"
                 r"\bpost.?(?:game|match)|\bpre.?(?:game|match)|gametime|overtime\b|\btaste\b|\bclassic\b|\bmini\b|greatest|legendary|\brelive|\brevive\b|\bwatch back|\b\d{1,2}/\d{1,2}/\d{4}|\(\d{1,2} \w+ \d{4}\)|'\d\d\b")
PLUS1 = re.compile(r"\+\s?\d\s*$")


@functools.lru_cache(60000)
def free_sport(title, sub="", descr="", cat="", chname=""):
    """The game's name when a guide entry on an ordinary channel is a live game, else None. Either the guide files it under sport, or its title
    names a sport and two sides. Highlights, replays, quizzes and films don't count, and nor do +1 channels."""
    title, sub, descr, cat = ((x or "").strip() for x in (title, sub, descr, cat))
    both = f"{title} {sub}"
    if PLUS1.search(chname or "") or NOT_EVENT.search(both) or OLD.search(both) or OLD.search(descr[:160]):
        return None
    if any(abs(int(y) - time.localtime().tm_year) > 1 for y in re.findall(r"\b(?:19|20)\d\d\b", both)):
        return None                                     # "World Cup Final 1966: England v West Germany"
    pair, filed = PAIR.search(both), SPORT_CAT.search(cat)
    if OTHER_CAT.search(cat) or not (filed and (pair or is_live(title, sub, descr)) or not cat and pair and sport_kind(both) not in ("Sport", FIGHT)):
        return None
    name = NEW.sub("", re.sub(r"(?i)^live\b\W*", "", title)).strip()
    if pair and not PAIR.search(title) and sub:                    # "FA Cup" with "Arsenal v Leeds" under it: two games at once stay two
        name += ": " + re.sub(r"(?i)^live\b\W*", "", sub)
    return name or None


# ---------- 0.54: boxing and UFC/MMA, on any channel, live or not ----------
FIGHT = "Boxing and UFC"
FIGHT_CAT = re.compile(r"(?i)\bboxing\b|mixed martial arts|martial arts|\bmma\b|\bufc\b")
FIGHT_TITLE = re.compile(r"(?i)(?<!un)\bboxing\b|fight night|\bufc\b|bellator|\bpfl\b|\bone (fight night|championship|friday fights)\b|bare knuckle|\bbkfc\b|\bmma\b|\bfight card")
NOT_FIGHT = re.compile(r"(?i)unboxing|unfiltered|year of the fighter|road to the title|\bbjj\b|embedded|countdown|\btalk\b|podcast|news|highlight|\bhlts\b|classics|"
                       r"preview|weigh.?ins?\b|press conference|best of|top \d+|greatest|\bshow\b|magazine|documentary|behind the|\bwwe\b|wrestling|kickboxing class|workout|fitness|"
                       r"boxing day|\bchannel\b|\btv$|fight pass|vault|lineage|recharged|reloaded|specials|\bsale\b|food fight|light fight|ultimate fighter|flashback")


@functools.lru_cache(60000)
def fight_title(title, cat=""):
    """The fight's name when a guide entry is a boxing or UFC/MMA event, else None. 'Live' at the start is taken off."""
    t = re.sub(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", "", (title or "")).strip()
    t = re.sub(r"(?i)^live\b:?\s*", "", t).strip()
    t = NEW.sub("", re.sub(r"^\[[^\]]*\]\s*", "", t)).strip()
    if not t or NOT_FIGHT.search(t) or not (FIGHT_TITLE.search(t) or FIGHT_CAT.search(cat or "") and re.search(r"(?i)\bvs?\.?\b|fight|\bcard\b|\bnight\b|\d", t)):
        return None
    return t


def is_live(title, sub="", descr=""):
    return bool(re.match(r"(?i)\W*live\b", title or "") or re.match(r"(?i)\W*live\b", descr or "") or re.search(r"(?i)\blive\b", sub or ""))


def _norm(s):
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _sportarr():
    """Upcoming Sportarr events with a picture, and league posters: written by the server's import_metadata.py (sport_events.json)."""
    try:
        with open(os.path.join(db.DATA, "sport_events.json")) as f:
            d = json.load(f)
        return [e for e in d.get("events", []) if isinstance(e, dict)], {k: v for k, v in (d.get("leagues") or {}).items() if isinstance(v, str)}
    except (OSError, ValueError, AttributeError):
        return [], {}


@functools.lru_cache(5000)
def is_sport_channel(name):
    return bool(SPORT_CH.search(name or "")) and not NOT_SPORT_CH.search(name or "")


def sport(user, admin=False, ahead=7 * 86400, follows=()):
    """Live sport on the channels this server shows: what's on now and coming up, one entry per event (simulcasts joined).
    0.54: boxing and UFC/MMA from any channel too (live or not, "live" says which), and a picture for every card."""
    from . import crests, livepics, mysports
    now = int(time.time())
    off = set(settings.get("hidden"))
    whose = mysports.matcher(follows)
    sa_events, sa_leagues = _sportarr()
    with db.conn() as c:
        bk = booked(c, user)
        leagues = [(_norm(r["title"]), r["id"]) for r in c.execute("SELECT t.id, t.title FROM titles t WHERE t.kind='show' AND EXISTS(SELECT 1 FROM files f WHERE f.title_id=t.id AND f.root='sports')")]
        out = {}
        for r in c.execute(f"""SELECT p.*, ch.name chname, ch.logo FROM live_prog p JOIN live_channels ch ON ch.id=p.channel
                              WHERE ch.id {MAIN} AND p.stop>? AND p.start<? ORDER BY p.start, ch.ord""", (now, now + ahead)):
            if r["channel"] in off:
                continue
            name, fight = (sport_title(r["title"]) if r["title"][:4].lower() == "live" and is_sport_channel(r["chname"]) else None), False
            if not name or FIGHT_TITLE.search(name):
                f = fight_title(r["title"], r["cat"])
                name, fight = (f, True) if f else (name, False)
            if not name and not is_sport_channel(r["chname"]):
                name = free_sport(r["title"], r["sub"], r["descr"], r["cat"], r["chname"])
            if not name:
                continue
            # the same event on another channel, or its next part, joins up when it overlaps or follows on within 15 minutes
            e = next((x for x in out.setdefault(name.lower(), []) if x["start"] <= r["start"] <= x["stop"] + 900), None)
            if not e:
                e = {"name": name, "sub": r["sub"] if r["sub"] and r["sub"] not in name else "", "descr": r["descr"], "kind": FIGHT if fight else sport_kind(f"{name} {r['chname']}"),
                     "start": r["start"], "stop": r["stop"], "channels": [], "fight": fight, "live": not fight or is_live(r["title"], r["sub"], r["descr"]),
                     "pic": None, "_urls": []}
                out[name.lower()].append(e)
            if r["icon"]:
                e["_urls"].append(r["icon"])
            e["stop"] = max(e["stop"], r["stop"])
            ch = next((x for x in e["channels"] if x["id"] == r["channel"]), None)
            if ch:
                ch["stop"] = max(ch["stop"], r["stop"]); ch["rec"] = ch["rec"] or (r["channel"], r["start"]) in bk
            else:
                e["channels"].append({"id": r["channel"], "name": r["chname"], "logo": r["logo"], "start": r["start"], "stop": r["stop"], "rec": (r["channel"], r["start"]) in bk})
        from . import recorder
        mine = "" if admin else f" AND {recorder.MINE}"
        done = [dict(x) for x in c.execute(f"SELECT id, title, sub, chname, start, stop, dur, status, sport, kept, kept_by, username, pic FROM recordings WHERE status='done'{mine} ORDER BY start DESC LIMIT 200",
                                           {"u": user})]
        for x in done:
            x.update(recorder._shared(c, x, user) | {"pic": recorder.picture(x)}); x.pop("kept_by")
        events = sorted((e for l in out.values() for e in l), key=lambda e: e["start"])
        for e in events:            # the picture: Sportarr's event, the guide's, the league's poster, the channel's logo
            n, d = _norm(e["name"]), time.strftime("%Y-%m-%d", time.localtime(e["start"]))
            sa = next((x.get("pic") for x in sa_events if x.get("date") == d and x.get("pic") and (_norm(x.get("name")) in n or n in _norm(x.get("name")))), None)
            for u in filter(None, [sa, *e.pop("_urls")]):
                pid = livepics.want(c, u, now)
                if pid:
                    e["pic"] = f"/api/live/pic/{pid}"
                    break
            if not e["pic"]:
                lg = next((tid for t, tid in leagues if t and t in n), None)
                lu = next((u for k, u in sa_leagues.items() if _norm(k) and _norm(k) in n), None)
                if lg:
                    e["pic"] = f"/api/art/{lg}/poster"
                elif lu and (pid := livepics.want(c, lu, now)):
                    e["pic"] = f"/api/live/pic/{pid}"
            e["logo"] = e["channels"][0]["logo"] if e["channels"] else ""
            e["sides"] = [] if e["fight"] else crests.sides(e["name"], kind=e["kind"]) or crests.sides(e["sub"], kind=e["kind"])          # 0.76: both teams' logos
            e["mine"] = whose(e)            # 0.57: the leagues this person follows that it belongs to
    recorded = []
    for x in done:
        name = sport_title(x["title"]) if is_sport_channel(x["chname"]) else None
        f = fight_title(x["title"]) if not name or FIGHT_TITLE.search(name) else None
        if name or f:
            recorded.append(x | {"name": f or name, "kind": FIGHT if f else sport_kind(f"{x['title']} {x['chname']}"), "deletes": None if x["held"] else recorder.deletes_at(x),
                                 "sport": bool(x["sport"])})
    return {"events": events, "recorded": recorded[:30], "time": now}


def grid(start=0, user="", want=None):
    """Three hours of every channel's guide, from a half hour. The channels themselves come from channels()."""
    now = int(time.time())
    off = set(settings.get("hidden"))
    start = (min(max(start, now - 3 * 3600), now + 8 * 86400) if start else now) // 1800 * 1800
    stop, rows = start + 3 * 3600, {}
    with db.conn() as c:
        bk = booked(c, user)
        at = which(c, want)
        some = "IN (SELECT channel FROM live_list_channels WHERE list=?)" if at else MAIN
        for r in c.execute(f"SELECT * FROM live_prog WHERE stop>? AND start<? AND channel {some} ORDER BY channel, start", (start, stop) + ((at,) if at else ())):
            if r["channel"] in off:
                continue
            rows.setdefault(r["channel"], []).append({k: r[k] for k in ("start", "stop", "title", "sub", "descr")} | {"rec": (r["channel"], r["start"]) in bk})
    return {"start": start, "stop": stop, "time": now, "rows": rows}


def live_args(url, height, kbps, engine, out, track=0, ch=2, hdr=""):
    a = ["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-v", "error", "-y", "-threads", "4"]
    if engine == "gpu":
        a += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
    a += ["-probesize", "10M", "-analyzeduration", "6M", "-fflags", "+genpts+discardcorrupt", "-rw_timeout", "20000000", "-i", url,
          "-map", "0:v:0", "-map", f"0:a:{track}?", "-sn", "-dn", "-map_metadata", "-1"]
    box = f"w=-2:h='min({height},ih)'"
    # one picture per field: interlaced sport and news stay smooth at 50 a second
    if hdr:         # HDR stays HDR: 10-bit HEVC with the colour named, for an Apple TV that shows it
        a += ["-vf", f"scale_cuda={box}:format=p010le" if engine == "gpu" else f"scale={box},format=" + ("p010le" if engine == "nvenc" else "yuv420p10le")]
        a += (["-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=error:colorprim=bt2020:colormatrix=bt2020nc:transfer=" + ("smpte2084" if hdr == "pq" else "arib-std-b67")] if engine == "cpu" else
              ["-c:v", "hevc_nvenc", "-preset", "p4", "-forced-idr", "1", "-profile:v", "main10"])
        a += ["-tag:v", "hvc1", "-color_primaries", "bt2020", "-color_trc", "smpte2084" if hdr == "pq" else "arib-std-b67", "-colorspace", "bt2020nc"]
    else:
        a += ["-vf", f"yadif_cuda=mode=send_field:deint=interlaced,scale_cuda={box}:format=yuv420p" if engine == "gpu" else
              f"yadif=mode=send_field:deint=interlaced,scale={box},format=yuv420p"]
        a += ["-c:v", "libx264", "-preset", "veryfast"] if engine == "cpu" else ["-c:v", "h264_nvenc", "-preset", "p4", "-forced-idr", "1"]
        a += ["-profile:v", "high"]
    return a + ["-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.25)}k", "-bufsize", f"{kbps * 2}k",
                "-force_key_frames", "expr:gte(t,n_forced*2)", "-c:a", "aac", "-b:a", "448k" if ch > 2 else "160k", "-ac", str(ch), "-ar", "48000",
                "-af", "aresample=async=1000", "-max_muxing_queue_size", "1024",
                "-f", "hls", "-hls_time", "2", "-hls_list_size", str(WINDOW), "-hls_delete_threshold", "5",
                "-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", "init.mp4",
                "-hls_flags", "independent_segments+temp_file+delete_segments",
                "-hls_segment_filename", os.path.join(out, "s%05d.m4s"), os.path.join(out, "index.m3u8")]


class LiveSession(media.Session):
    live = True

    def __init__(self, user, channel, height, kbps, track=None, ch=2, hdr=""):
        super().__init__(user, {"id": f"channel {channel['id']}"}, None, "live", height, kbps, None, 0)
        self.track, self.ch, self.ear, self.heard = track or 0, ch, None, threading.Event()
        self.channel, self.label, self.range = channel, channel["name"], hdr

    def engines(self):
        return ["gpu", "nvenc", "cpu"] if media.card() else ["cpu"]

    def args(self, engine):
        return live_args(stream_url(self.channel["id"]), self.height, self.kbps, engine, self.dir, self.track, self.ch, self.range)

    def tend(self):                     # ffmpeg drops old parts itself, and a live stream must never be paused
        pass

    def launch(self):
        # ask for the stream first: Tunerkit says why when it can't, and ffmpeg then joins the same connection
        end = time.time() + WAIT_FOR_SLOT
        while True:
            try:
                hold = urllib.request.urlopen(stream_url(self.channel["id"]), timeout=60)
                break
            except urllib.error.HTTPError as e:
                why = e.read(500).decode("utf-8", "replace")
                full = "connections in use" in why
                if full and time.time() < end and not self.closed:
                    time.sleep(0.5)
                    continue
                log.info("channel %s refused: %s", self.channel["id"], clean(why))
                if full:
                    raise media.Busy("All your IPTV streams are in use. Stop another channel or recording, then try again.")
                raise media.CantPlay("This channel isn't broadcasting right now. Event channels only work during the event.")
            except OSError as e:
                log.warning("Tunerkit: %s", clean(e))
                raise media.CantPlay("The built-in tuner didn't answer. The server's log says why." if builtin() else "Tunerkit didn't answer. Check that it's running.")
        with hold:
            try:
                super().launch()
            except media.CantPlay:
                raise media.CantPlay("Stopped." if self.closed else "No picture is coming from this channel. Try another one.")
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        """Which sound the channel sends. Read beside the picture, over the same Tunerkit connection, so tuning in takes no longer."""
        try:
            with media._lock:
                if self.closed:
                    return
                self.ear = subprocess.Popen(["ffprobe", "-v", "error", "-probesize", "8M", "-analyzeduration", "5M", "-show_entries",
                                             "stream=codec_type,codec_name,channels,width,height,color_transfer,avg_frame_rate:stream_tags=language:stream_disposition=visual_impaired", "-of", "json",
                                             stream_url(self.channel["id"])], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            out, _ = self.ear.communicate(timeout=20)
            got = json.loads(out or "{}").get("streams", [])
            pic = next((s for s in got if s.get("codec_type") == "video" and s.get("width")), None)
            if pic:
                with db.conn() as c:
                    c.execute("INSERT OR REPLACE INTO live_video VALUES(?,?,?,?,?)", (self.channel["id"], {"smpte2084": "pq", "arib-std-b67": "hlg"}.get(pic.get("color_transfer"), ""),
                                                                                     pic["width"], pic["height"], media.rate(pic.get("avg_frame_rate")) or 0))
            tracks = [{"index": n, "codec": s.get("codec_name", ""), "ch": s.get("channels") or 2, "lang": s.get("tags", {}).get("language", ""), "default": n == 0,
                       "title": "Audio description" if s.get("disposition", {}).get("visual_impaired") else ""} for n, s in enumerate(x for x in got if x.get("codec_type") == "audio")]
            if tracks:
                with db.conn() as c:
                    c.execute("INSERT OR REPLACE INTO live_sound VALUES(?,?)", (self.channel["id"], json.dumps(tracks)))
        except Exception as e:
            log.warning("sound of channel %s: %s", self.channel["id"], type(e).__name__)
        finally:
            if self.ear and self.ear.poll() is None:
                self.ear.kill()
                self.ear.wait()
            self.heard.set()

    def close(self):
        super().close()
        if self.ear and self.ear.poll() is None:
            self.ear.kill()                 # or it would hold on to the channel

    def sounds(self):
        tracks = known_sound(self.channel["id"])
        return {"audio": self.track, "sound": "Surround 5.1" if self.ch > 2 else "Stereo", "audios": [{"index": t["index"], "name": sound_label(t)} for t in tracks]}


def known_video(cid):
    with db.conn() as c:
        r = c.execute("SELECT * FROM live_video WHERE channel=?", (cid,)).fetchone()
    return dict(r) if r else None


def master(s):
    """The front page an Apple TV needs before it shows HDR: it names the picture coming."""
    v = known_video(s.channel["id"]) or {"w": 1920, "h": 1080, "fps": 50}
    try:
        with open(os.path.join(s.dir, "init.mp4"), "rb") as f:
            name = media.codec_names(f.read(200_000))[0]
    except OSError:
        name = ""
    h = min(s.height, v["h"]); w = round(v["w"] * h / v["h"] / 2) * 2
    line = [f"BANDWIDTH={s.kbps * 2000}", f"AVERAGE-BANDWIDTH={s.kbps * 1000}", f'CODECS="{name or "hvc1.2.4.L123.B0"},mp4a.40.2"', f"RESOLUTION={w}x{h}"]
    line += ([f"FRAME-RATE={v['fps']:.3f}"] if v["fps"] else []) + ["VIDEO-RANGE=" + s.range.upper()]
    return "#EXTM3U\n#EXT-X-VERSION:7\n#EXT-X-INDEPENDENT-SEGMENTS\n#EXT-X-STREAM-INF:" + ",".join(line) + "\nindex.m3u8\n"


def known_sound(cid):
    with db.conn() as c:
        r = c.execute("SELECT tracks FROM live_sound WHERE channel=?", (cid,)).fetchone()
    return json.loads(r["tracks"]) if r else []


def sound_label(t):
    lang = auth.LANGS.get(media.language(t["lang"]))
    return ", ".join(filter(None, [lang[0] if lang else f"Sound {t['index'] + 1}", t["title"], "Surround 5.1" if t["ch"] > 2 else "Stereo"]))


def start(user, cid, quality, replaces=None, limit=0, audio=None, surround=False, lang="eng", device="", hdr=False, extra=False):
    with db.conn() as c:
        ch = c.execute("SELECT * FROM live_channels WHERE id=?", (cid,)).fetchone()
    if (not ch or cid in settings.get("hidden")) and extra and playlist_url():        # 0.56: an admin, from Sports search
        from . import chansearch
        ch = chansearch.addon_channel(cid)
        if ch:
            chansearch.grant(cid)
    elif ch and cid in settings.get("hidden"):
        ch = None
    if not ch or not playlist_url():
        raise media.CantPlay("That channel is no longer in the list.")
    media.stop(replaces, user)
    most = settings.get("streams")
    t = media.pick_audio(known_sound(cid), audio, lang)         # what it sent last time; nothing the first time
    s = LiveSession(user, dict(ch), *media.picture(quality, settings.get("convert")["quality"]), t and t["index"], 6 if surround and t and t["ch"] > 2 else 2,
                    (v := known_video(cid)) and hdr and v["range"] or "")
    s.device, s.why = device, "Live TV is always converted"
    if not s.range:                 # HDR for an Apple TV stays as it is
        s.kbps = int(s.kbps * media.RATES[settings.get("encode")["rate"]])
    return media.admit(s, lambda all_: f"The player can show {most} live channel{'s' if most > 1 else ''} at once, and {'they\'re all' if most > 1 else 'it\'s'} in use."
                       if sum(x.live for x in all_) >= most else None, limit)
