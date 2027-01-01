"""Sky Q's channel numbers, from Sky's own TV guide (no account, nothing about this server is sent).

Fetched only when an admin presses the button, and kept, so it can be looked at again if Sky's guide stops answering.
Only sure matches get a Sky number. Everything else stays as it was, unless its number is needed for a match."""
import hashlib
import json
import re
import time

import httpx

from . import db, matching

URL = "https://awk.epgsky.com/hawk/linear/services/4101/1"          # Great Britain, London: elsewhere only the BBC One and ITV1 regions differ
URI, TITLE = "sky:4101:1", "Sky Q"
ASIDE = 1000                                                         # a channel that has to make room goes to the first free number from here

# Sky shortens its names. By number where the short name alone would be mistaken (308 "Sky Comedy" is the film channel)
CINEMA = {"301": "Premiere", "302": "Christmas", "303": "Animation", "304": "Family", "305": "Disney", "306": "Action", "307": "Favourites", "308": "Comedy",
          "309": "Thriller", "310": "Hallmark", "311": "Sci-Fi Horror"}
WORDS = {"premiere": "Premiere", "christmas": "Christmas", "animation": "Animation", "family": "Family", "disney": "Disney", "action": "Action",
         "favourites": "Favourites", "comedy": "Comedy", "thriller": "Thriller", "hallmark": "Hallmark", "scfi": "Sci-Fi Horror", "select": "Select", "hits": "Hits",
         "greats": "Greats", "drama": "Drama"}
FULL = {"BBC One Lon": "BBC One", "ComedyCent": "Comedy Central", "ComedyCentral": "Comedy Central", "ComedyXtra": "Comedy Xtra", "SkyDocmntrs": "Sky Documentaries",
        "SkyDocumntrs": "Sky Documentaries", "Nat Geo": "National Geographic", "NatGeoWild": "National Geographic Wild", "Nat Geo Wild": "National Geographic Wild",
        "Crime+Inv": "Crime + Investigation", "TRUE CRIME X": "TRUE CRIME XTRA", "Disc.Sci": "Discovery Science", "Food Netwrk": "Food Network", "Animal Plnt": "Animal Planet",
        "BBCScotland": "BBC Scotland", "Christmas24+": "Christmas24+1", "G! Mystery": "Great! Mystery", "Great! Xmas": "Great! Christmas", "TalkingPictures": "Talking Pictures TV",
        "BBC Parl": "BBC Parliament", "CNN": "CNN International", "Premier 1": "Premier Sports 1", "Premier 2": "Premier Sports 2", "Cartoon Net": "Cartoon Network",
        "Cartoon Netwrk": "Cartoon Network", "CN": "Cartoon Network", "MstHveIdeas": "Must Have Ideas", "HobbyMaker": "Hobbymaker", "BBC RB 1": "BBC Red Button 1",
        "SkyNewsArabia": "Sky News Arabia", "ColorsRishtey": "Colors Rishtey", "ColorsCineplex": "Colors Cineplex", "ColorsGujarati": "Colors Gujarati",
        "Islam Ch Urdu": "Islam Channel Urdu", "Madani Chnl": "Madani Channel", "TNTSBoxOff": "TNT Sports Box Office", "TNTSBoxOff2": "TNT Sports Box Office 2",
        "SkySpBoxOff": "Sky Sports Box Office", "BBC NEWS": "BBC News", "PoliticsPunjab": "Politics Punjab",
        "BBC One NE": "BBC One North East & Cumbria", "BBC One NW": "BBC One North West", "BBC One Yks": "BBC One Yorkshire", "BBC One Y&L": "BBC One East Yorks & Lincs",
        "BBC One WM": "BBC One West Midlands", "BBC One EMid": "BBC One East Midlands", "BBC One SE": "BBC One South East", "BBC One Wst": "BBC One West", "BBC One Sth": "BBC One South",
        "BBC One SW": "BBC One South West", "BBC One CI": "BBC One Channel Islands", "BBC One Scot": "BBC One Scotland", "BBC One Wal": "BBC One Wales",
        "BBC One NI": "BBC One Northern Ireland", "BBC Two Wal": "BBC Two Wales", "BBC Two NI": "BBC Two Northern Ireland"}
SPORT = {"MainEv": "Main Event", "PL": "Premier League", "F'ball": "Football"}
# the same channel under another name
SAME = {"bbc1": "bbcone", "bbc2": "bbctwo", "bbc3": "bbcthree", "bbc4": "bbcfour", "bbconelondon": "bbcone", "itv": "itv1", "itvlondon": "itv1", "itv1london": "itv1", "channel5": "5",
        "five": "5", "channelfive": "5", "channelfour": "channel4", "channel4london": "channel4", "c4": "channel4", "uanddave": "dave", "uandgold": "gold", "uandalibi": "alibi", "uandw": "w",
        "uandyesterday": "yesterday", "uandeden": "eden", "uanddrama": "drama", "davejavu": "daveplus1", "uanddavejavu": "daveplus1", "discoverychannel": "discovery",
        "investigationdiscovery": "id", "disneyjunior": "disneyjr", "france24english": "france24", "bloombergtv": "bloomberg", "cnn": "cnninternational", "natgeo": "nationalgeographic",
        "natgeowild": "nationalgeographicwild", "natgeochannel": "nationalgeographic", "nationalgeographicchannel": "nationalgeographic", "crimeandinvestigation": "crimeplusinvestigation",
        "comedycentralextra": "comedyxtra", "comedycentralxtra": "comedyxtra", "truecrimex": "truecrimextra", "racing": "racingtv", "together": "togethertv", "nhkworldjapan": "nhkworld",
        "skysportspl": "skysportspremierleague", "skysportsarena": "skysportsplus", "tntsport1": "tntsports1", "tntsport2": "tntsports2", "tntsport3": "tntsports3", "tntsport4": "tntsports4",
        "nickjunior": "nickjr", "nickjuniortoo": "nickjrtoo", "bbconeyorkshireandlincolnshire": "bbconeeastyorksandlincs", "bbconeeastyorkshireandlincolnshire": "bbconeeastyorksandlincs",
        "bbconenortheastandcumbria": "bbconenortheast", "bbconeni": "bbconenorthernireland", "bbctwoni": "bbctwonorthernireland", "bbcredbutton": "bbcredbutton1", "quest": "quest",
        "talkingpictures": "talkingpicturestv", "itvquiz": "itvquiz", "jewellerychannel": "tjc", "thejewellerychannel": "tjc", "lfc": "lfctv", "mutvhd": "mutv", "sonyentertainmenttv": "sonytv"}
QUALITY = r"\b(?:hd|uhd|fhd|sd|4k|hevc|h265|h264|50fps|60fps|1080p?|720p?|raw|backup|vip|multi|uk|gb)\b"


def full_name(number, short):
    """Sky's short name written out: "SkySpMainEvHD" is Sky Sports Main Event"""
    s = re.sub(r"\s*HD$", "", short.strip())
    if number in CINEMA:
        k = re.sub(r"[^a-z]", "", s.lower().replace("sky", "", 1))
        word = next((v for w, v in WORDS.items() if k.startswith(w)), None)
        return f"Sky Cinema {word}" if word else f"Sky Cinema {s}" if not s.lower().startswith("sky") else s        # what's on that number now, not what used to be
    later = re.fullmatch(r"(.+?)\s*\+1", s)
    base = later.group(1) if later else s
    if base in FULL:
        base = FULL[base]
    elif m := re.match(r"SkySp\s*(.+)", base):
        base = "Sky Sports" + ("+" if m.group(1) == "+" else " " + SPORT.get(m.group(1), m.group(1)))
    elif m := re.match(r"TNTSports(\d+)$", base):
        base = "TNT Sports " + m.group(1)
    elif base.startswith("Disc."):
        base = "Discovery " + base[5:]
    return base + ("+1" if later else "")


def key(name):
    """What two names for the same channel have in common. Regions and +1 stay in, so BBC One Wales never becomes BBC One."""
    s = (name or "").strip()
    s = re.sub(r"^\s*(?:uk|gb)\s*(?:[:|\-]|\+1(?=\s))\s*", "", s, flags=re.I)                  # "UK: ", "UK | ", "UK+1 Disc.Turbo+1"
    s = re.sub(r"\bDisc\.\s*", "Discovery ", s).lower()
    s = re.sub(r"\((?:uk|gb|hd|sd|fhd|uhd|4k|hevc|backup)\)|\[(?:uk|gb|hd|sd|fhd|uhd|4k|hevc)\]", " ", s)
    s = s.replace("&", " and ")
    s = re.sub(r"\+\s*1\b(?!\s*\w)", " plus1 ", s).replace("+", " plus ")
    k = re.sub(r"[^a-z0-9]+", "", re.sub(QUALITY, " ", s))
    later = k.endswith("plus1") and len(k) > 5
    k = k[:-5] if later else k
    k = SAME.get(k, k)
    return k + "plus1" if later else k


def _radio(number):
    return number.startswith("0")


def fetch(client=None):
    """Read Sky's list and keep it. ValueError in plain words when that can't be done; the copy kept from before stays."""
    try:
        with client or httpx.Client(timeout=20, follow_redirects=False, headers={"User-Agent": "Mozilla/5.0"}) as c:
            r = c.get(URL)
            r.raise_for_status()
            rows = [(str(x["c"]), str(x["t"])[:80]) for x in r.json()["services"] if str(x.get("c", "")).isdigit() and x.get("t")]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise ValueError("Sky's TV guide didn't answer.") from None
    if len(rows) < 150 or not {"101", "102", "103"} <= {n for n, _ in rows}:             # half a list would do more harm than none
        raise ValueError("Sky's TV guide answered with something that isn't its channel list.")
    with db.conn() as c:
        c.execute("INSERT INTO lineups(uri, title, country, fetched) VALUES(?,?,'gbr',?) ON CONFLICT(uri) DO UPDATE SET fetched=excluded.fetched", (URI, TITLE, int(time.time())))
        lid = c.execute("SELECT id FROM lineups WHERE uri=?", (URI,)).fetchone()["id"]
        c.execute("DELETE FROM lineup_channels WHERE lineup_id=?", (lid,))
        c.executemany("INSERT INTO lineup_channels(lineup_id, vcn, title, hd, radio) VALUES(?,?,?,?,?)", [(lid, n, t, int(t.endswith("HD")), int(_radio(n))) for n, t in rows])


def kept(c):
    """(when it was fetched, [(number, full name)]) of the copy we have, or None"""
    r = c.execute("SELECT id, fetched FROM lineups WHERE uri=?", (URI,)).fetchone()
    if not r:
        return None
    rows = [(int(x["vcn"]), full_name(x["vcn"], x["title"])) for x in c.execute("SELECT vcn, title FROM lineup_channels WHERE lineup_id=? AND radio=0", (r["id"],))]
    return (r["fetched"], sorted(rows)) if rows else None


def _mine(c, shown):
    """The channels people see. foreign = every stream behind it is named as another country's (Sky Atlantic from Germany)"""
    sql, args = shown
    rows = [dict(r) for r in c.execute(f"""SELECT ch.id, ch.name, ch.number, ch.group_title, ch.epg_xml_id FROM channels ch
                WHERE {sql} AND EXISTS(SELECT 1 FROM channel_streams cs WHERE cs.channel_id=ch.id) ORDER BY ch.id""", args)]
    where = {}
    for x in c.execute(f"""SELECT cs.channel_id, s.name, s.group_title FROM channel_streams cs JOIN streams s ON s.id=cs.stream_id
                           JOIN channels ch ON ch.id=cs.channel_id WHERE {sql}""", args):
        where.setdefault(x["channel_id"], set()).add(matching.country(x["name"], x["group_title"]))
    for r in rows:
        r["foreign"] = not where.get(r["id"], {""}) & {"", "uk"}
    return rows


def plan(c, shown):
    """What pressing Apply would do. Nothing is changed here."""
    got = kept(c)
    if not got:
        return None
    fetched, sky = got
    slots = {}
    for number, name in sky:                    # the lowest number is the main one; the SD copies come later
        slots.setdefault(key(name), (number, name))
    mine, want, left = _mine(c, shown), {}, []
    for ch in mine:
        slot = slots.get(key(ch["name"]))
        if slot and (not ch["foreign"] or ch["number"] == slot[0]):          # one that has the number already keeps it, wherever it comes from
            want.setdefault(slot[0], []).append((ch, slot[1]))
    new, names, same = {}, {}, 0
    for number, l in want.items():              # several copies of one channel: the one that has the number already, then one with a guide
        l.sort(key=lambda x: (x[0]["number"] != number, x[0]["epg_xml_id"] is None, x[0]["id"]))
        ch, name = l[0]
        new[ch["id"]], names[ch["id"]] = number, name
        same += ch["number"] == number
    taken = set(new.values())
    used = taken | {n for n, _ in sky} | {ch["number"] for ch in mine if ch["number"] is not None and ch["id"] not in new}
    changes = []
    for ch in sorted(mine, key=lambda x: (x["number"] is None, x["number"] or 0, x["id"])):
        if ch["id"] in new:
            if ch["number"] != new[ch["id"]]:
                changes.append({"id": ch["id"], "name": ch["name"], "old": ch["number"], "new": new[ch["id"]], "sky": names[ch["id"]], "aside": False})
        elif ch["number"] in taken:             # not on Sky's list, but sitting on a number that's needed
            n = ASIDE
            while n in used:
                n += 1
            used.add(n)
            changes.append({"id": ch["id"], "name": ch["name"], "old": ch["number"], "new": n, "sky": None, "aside": True})
        else:
            left.append({"name": ch["name"], "number": ch["number"]})
    changes.sort(key=lambda x: (x["aside"], x["new"]))
    sig = hashlib.sha256(json.dumps([(x["id"], x["old"], x["new"]) for x in changes]).encode()).hexdigest()[:16]
    return {"fetched": fetched, "sky": len(sky), "matched": len(new), "same": same, "changes": changes, "left": left,
            "missing": [{"number": n, "name": t} for n, t in sky if n not in taken and slots.get(key(t), (None,))[0] == n], "sig": sig}


def undo_from(c):
    r = c.execute("SELECT value FROM settings WHERE key='lineup_undo'").fetchone()
    try:
        return json.loads(r["value"]) if r else None
    except ValueError:
        return None


def apply(c, shown, sig):
    """Give the numbers that were shown. Refused when anything has changed since."""
    p = plan(c, shown)
    if not p or p["sig"] != sig:
        raise ValueError("Your channels have changed since this list was made. Check it again.")
    if not p["changes"]:
        return 0
    c.executemany("UPDATE channels SET number=? WHERE id=?", [(x["new"], x["id"]) for x in p["changes"]])
    keep = json.dumps({"at": int(time.time()), "was": [[x["id"], x["name"], x["old"], x["new"]] for x in p["changes"]]})
    c.execute("INSERT INTO settings(key, value) VALUES('lineup_undo', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (keep,))
    return len(p["changes"])


def undo(c):
    """Put the numbers back. One that was changed by hand since, or belongs to another channel now, is left alone."""
    u = undo_from(c)
    if not u:
        raise ValueError("There's nothing to undo.")
    n = sum(c.execute("UPDATE channels SET number=? WHERE id=? AND name=? AND number=?", (old, i, name, new)).rowcount for i, name, old, new in u["was"])
    c.execute("DELETE FROM settings WHERE key='lineup_undo'")
    return n, len(u["was"]) - n
