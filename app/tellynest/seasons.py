"""Seasonal rows on Home: Christmas, awards season, Valentine's, Mother's Day, Easter, summer, Halloween and Bonfire Night, each only in its own days.

Films are found from their TMDB keywords (copied from Radarr each night), their title and their genres.
An admin can put a title in or take it out of a season by hand; that beats the rules.
"""
import json
import re
from datetime import date, timedelta

# shown in this order when two ever overlap
ORDER = ("christmas", "awards", "valentine", "mothers", "easter", "summer", "halloween", "bonfire")
NAMES = {"christmas": "Christmas", "halloween": "Halloween", "easter": "Easter", "summer": "Summer",
         "awards": "Awards season", "valentine": "Valentine's", "mothers": "Mother's Day", "bonfire": "Bonfire Night"}
ROWS = {"christmas": ("Christmas films", "Christmas episodes"), "halloween": ("Halloween films", "Halloween episodes"),
        "easter": ("Easter holidays: family films", None), "summer": ("Summer holidays", None),
        "awards": ("Awards season: highly rated films", None), "valentine": ("Valentine's films", None), "mothers": ("Mother's Day films", None), "bonfire": ("Bonfire Night: big action films", None)}
WORDS = {"christmas": re.compile(r"\b(christmas|xmas|santa claus)\b", re.I), "halloween": re.compile(r"\bhalloween\b", re.I),
         "easter": re.compile(r"\beaster\b", re.I),
         "summer": re.compile(r"\b(summer|summer camp|summer vacation|beach|beach house|beach town|road trip|family holiday|holiday abroad|vacation|seaside)\b", re.I)}
TITLES = {"christmas": re.compile(r"\b(christmas|xmas|santa)\b", re.I), "halloween": re.compile(r"\bhalloween\b", re.I),
          "easter": re.compile(r"\beaster\b", re.I), "summer": re.compile(r"\bsummer\b", re.I)}
EPISODES = {"christmas": TITLES["christmas"], "halloween": TITLES["halloween"]}
DARK = {"Horror", "Thriller", "Crime", "War"}
FAMILY_CERTS = {"U", "PG", "12", "12A", "G", "PG-13"}        # Easter and summer are for everyone: no 15s or 18s
MOTHERS = re.compile(r"\b(mother|motherhood|pregnancy|mum|mom)\b", re.I)
SAD = re.compile(r"\b(death|dying|grieving|grief|estranged|estrangement|murder|abusive|abuse|loss)\b", re.I)        # not for Mother's Day
MOST = 40


def easter(year):
    """Easter Sunday (the Gregorian calendar's rule)"""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    return date(year, month, (h + l - 7 * m + 114) % 31 + 1)


def when(season, year):
    """The first and last day of a season that starts in this year"""
    if season == "christmas":
        return date(year, 12, 1), date(year + 1, 1, 6)
    if season == "halloween":
        return date(year, 10, 1), date(year, 10, 31)
    if season == "awards":
        return date(year, 1, 7), date(year, 2, 6)                     # from the end of Christmas
    if season == "valentine":
        return date(year, 2, 7), date(year, 2, 14)
    if season == "bonfire":
        return date(year, 11, 1), date(year, 11, 5)
    e = easter(year)
    if season == "mothers":                                           # the UK's: three weeks before Easter, and the six days up to it
        return e - timedelta(days=27), e - timedelta(days=21)
    if season == "easter":
        return e - timedelta(days=9), e + timedelta(days=8)          # the Saturday a week before Good Friday, to the Monday after Easter Monday
    return date(year, 7, 20), date(year, 8, 31)                       # summer: the school holidays


def now(day=None):
    day = day or date.today()
    for s in ORDER:
        for y in (day.year, day.year - 1):           # Christmas runs into January
            a, b = when(s, y)
            if a <= day <= b:
                return s
    return None


def auto(season, title, genres, words, cert="U", rating=0):
    """Would the rules put this film in the season?"""
    genres = set(genres)
    if season in ("easter", "summer") and cert not in FAMILY_CERTS:
        return False
    if season == "awards":
        return (rating or 0) >= 7.5 and bool(genres & {"Drama", "History"})
    if season == "valentine":
        return "Romance" in genres and not genres & DARK
    if season == "bonfire":
        return "Action" in genres and not genres & {"Horror", "Animation", "Family"}
    if season == "mothers":
        words = [w for w in words if MOTHERS.search(w) or SAD.search(w)]
        if any(TITLES[x].search(title) for x in ("christmas", "halloween")):
            return False
        return cert in FAMILY_CERTS and not genres & (DARK | {"Action", "Science Fiction"}) and bool(words) and not any(SAD.search(w) for w in words)
    if WORDS[season].search(" | ".join(words)) and season in ("christmas", "halloween", "easter"):
        return True
    if TITLES[season].search(title) and (season != "summer" or not genres & DARK):
        return True
    if season == "easter":
        return bool(genres & {"Family", "Animation"}) and not genres & DARK
    if season == "summer":
        return not genres & DARK and (bool(WORDS["summer"].search(" | ".join(words))) or {"Family", "Adventure"} <= genres)
    return False


def picks(c):
    """Hand-made changes: {(key, season): True or False}"""
    return {(r["key"], r["season"]): bool(r["pick"]) for r in c.execute("SELECT * FROM season_picks")}


def member(season, t, words, hand):
    k = (t["key"], season)
    if k in hand:
        return hand[k]
    return t["kind"] == "film" and auto(season, t["title"], json.loads(t["genres"] or "[]"), words, t["cert"], t["rating"])


def films(c, season, can_see):
    """Titles in this season that this person can see, best rated first"""
    hand, words = picks(c), {r["key"]: json.loads(r["words"] or "[]") for r in c.execute("SELECT key, words FROM details")}
    out = [t for t in c.execute("SELECT id, key, kind, title, genres, rating, cert FROM titles") if t["id"] in can_see and member(season, t, words.get(t["key"], []), hand)]
    out.sort(key=lambda t: (-(t["rating"] or 0), t["title"]))
    return [t["id"] for t in out[:MOST]]


def episodes(c, season, can_see):
    """Episodes with the season in their name, like "Merry Christmas, Mr. Bean" """
    rx = EPISODES.get(season)
    if not rx:
        return []
    out, seen = [], set()
    for r in c.execute("""SELECT t.id, t.title show, f.season, f.ep, COALESCE(NULLIF(e.title, ''), f.ep_title) name FROM files f JOIN titles t ON t.id=f.title_id
                          LEFT JOIN episodes e ON e.key=t.key AND e.season=f.season AND e.ep=f.ep WHERE t.kind='show' AND f.season IS NOT NULL
                          ORDER BY t.title, f.season, f.ep"""):
        k = (r["id"], r["season"], r["ep"])
        if r["id"] in can_see and r["name"] and rx.search(r["name"]) and k not in seen:
            seen.add(k)
            out.append({"id": r["id"], "show": r["show"], "season": r["season"], "ep": r["ep"], "name": r["name"]})
    return out[:MOST]


def of_title(c, t):
    """For an admin's title page: each season, whether the title is in it, and whether that was set by hand"""
    hand = picks(c)
    d = c.execute("SELECT words FROM details WHERE key=?", (t["key"],)).fetchone()
    words = json.loads(d["words"] or "[]") if d else []
    return [{"season": s, "name": NAMES[s], "on": member(s, t, words, hand), "hand": (t["key"], s) in hand} for s in ORDER]
