#!/usr/bin/env python3
"""Run on the NAS as root: copies descriptions and posters from Radarr/Sonarr into the player's data folder.
Read-only on their side; only film/series/episode tables are read (never Config, which holds keys).
  python3 import_metadata.py && press "Rescan" in the player"""
import concurrent.futures
import glob
import json
import math
import os
import re
import shutil
import sqlite3
import sys
import urllib.request

import tmdb

CONFIGS = os.environ.get("ARR_CONFIGS", "/srv/configs")      # holds radarr/, sonarr/ and so on
OUT = sys.argv[1] if len(sys.argv) > 1 else f"{CONFIGS}/mediabuild-player"
art = f"{OUT}/art"
os.makedirs(art, exist_ok=True)
titles, episodes, copied = {}, [], 0
stills = {}        # (key, season, ep): a picture of the episode, from Sonarr
upcoming = []      # [key, season, ep, title, air time UTC] from the start of this month to 4 months ahead, from Sonarr
more = {}           # key: cast, directors, reviews, similar
marks, advice = {}, {}      # what a title has in common with others, and Radarr's own recommendations


def rating(r):
    d = json.loads(r or "{}")
    for k in ("imdb", "tmdb"):
        if isinstance(d.get(k), dict) and d[k].get("value"):
            return round(d[k]["value"], 1)
    return round(d["value"], 1) if isinstance(d.get("value"), (int, float)) and d["value"] else None


scores = {}       # key: {"imdb": 7.5, "rt": 52, "mc": 75, "tmdb": 77}, the scores Radarr/Sonarr keep


def all_scores(r):
    d = json.loads(r or "{}")
    if isinstance(d.get("value"), (int, float)):                   # Sonarr keeps one score, from IMDb
        return {"imdb": round(d["value"], 1)} if d["value"] else {}
    v = lambda k: d[k].get("value") if isinstance(d.get(k), dict) else None
    out = {"imdb": v("imdb") and round(v("imdb"), 1), "rt": v("rottenTomatoes") and round(v("rottenTomatoes")), "mc": v("metacritic") and round(v("metacritic")),
           "tmdb": v("tmdb") and round(v("tmdb") * 10)}
    return {k: x for k, x in out.items() if x}


def day(*when):
    """The earliest of these dates, as YYYY-MM-DD"""
    return min((str(w)[:10] for w in when if w and str(w)[:4] > "1900"), default=None)


def add(key, app, ident, row, cinema=None, home=None, collection=None):
    global copied
    scores.setdefault(key, all_scores(row["Ratings"]))
    titles.setdefault(key, {"title": row["Title"], "year": row["Year"] or None, "overview": row["Overview"] or "",
                            "genres": json.loads(row["Genres"] or "[]"), "rating": rating(row["Ratings"]),
                            "cert": row["Certification"] or "", "runtime": row["Runtime"] or None, "cinema": cinema, "home": home, "collection": collection or None})
    for what, names in (("poster", ("poster-500.jpg", "poster.jpg")), ("fanart", ("fanart.jpg", "fanart-360.jpg")), ("wide", ("fanart-360.jpg", "fanart-180.jpg"))):
        dst = f"{art}/{re.sub(r'[^A-Za-z0-9]+', '-', key)}-{what}.jpg"
        src = next((p for n in names if os.path.exists(p := f"{CONFIGS}/{app}/MediaCover/{ident}/{n}")), None)
        if src and not (os.path.exists(dst) and os.path.getmtime(dst) >= os.path.getmtime(src)):
            shutil.copyfile(src, dst)
            copied += 1
    # the title's own logo artwork (a see-through PNG), shown on banners instead of plain text
    src, dst = f"{CONFIGS}/{app}/MediaCover/{ident}/clearlogo.png", f"{art}/{re.sub(r'[^A-Za-z0-9]+', '-', key)}-logo.png"
    if os.path.exists(src) and not (os.path.exists(dst) and os.path.getmtime(dst) >= os.path.getmtime(src)):
        shutil.copyfile(src, dst)
        copied += 1


def photo(images):
    u = next((i.get("remoteUrl") or "" for i in images or [] if i.get("coverType") == "headshot"), "")
    return re.sub(r"(image\.tmdb\.org/t/p)/[^/]+/", r"\1/w185/", u) if u.startswith("https://") else ""


def remember(key, cast, directors, tags):
    if key not in more:
        more[key] = {"cast": cast[:20], "directors": directors[:3], "reviews": [], "similar": [],
                     "words": [m[1] for m in tags if m[0] == "word"][:60]}         # TMDB keywords: seasonal rows (0.48)
        marks[key] = {**tags, **{("actor", n): .6 for n, _, _ in cast[:8]}, **{("director", n): 1.2 for n in directors}}


def read_reviews():
    """Critics' reviews Plex has already fetched. Only its film, tag and review tables are read."""
    found = glob.glob(f"{CONFIGS}/plex/**/com.plexapp.plugins.library.db", recursive=True)
    if not found:
        return
    c = sqlite3.connect(f"file:{found[0]}?mode=ro", uri=True, timeout=30)
    ids = {}
    for mid, tag in c.execute("""SELECT t.metadata_item_id, g.tag FROM taggings t JOIN tags g ON g.id=t.tag_id JOIN metadata_items m ON m.id=t.metadata_item_id
                                 WHERE g.tag_type=314 AND g.tag LIKE 'tmdb://%' AND m.metadata_type=1"""):
        ids[mid] = "film:tmdb:" + tag[7:]
    for mid, by, text, extra in c.execute("""SELECT t.metadata_item_id, g.tag, t.text, t.extra_data FROM taggings t JOIN tags g ON g.id=t.tag_id
                                             WHERE g.tag_type=10 ORDER BY t.metadata_item_id, t."index", t.id"""):
        d, m = more.get(ids.get(mid)), {}
        try:
            m = json.loads(extra or "{}")
        except ValueError:
            pass
        if d and text and len(d["reviews"]) < 12 and not any(r["by"] == by and r["text"] == text for r in d["reviews"]):
            image = m.get("at:image") or ""
            d["reviews"].append({"by": by or "Critic", "source": m.get("at:source") or "", "text": text, "link": m.get("at:link") or "",
                                 "good": True if image.endswith(("fresh", "upright")) else False if image.endswith(("rotten", "spilled")) else None})
    c.close()


def find_similar():
    """Rare things in common count for more than common ones; Radarr's recommendations come out on top."""
    having = {}
    for key, tags in marks.items():
        for m in tags:
            having.setdefault((key.split(":")[0], m), []).append(key)
    size = {k: sum(1 for x in marks if x.startswith(k)) for k in ("film", "show")}
    for key, tags in marks.items():
        kind, score = key.split(":")[0], {}
        for m, w in tags.items():
            same = having[(kind, m)]
            for other in same:
                score[other] = score.get(other, 0) + w * math.log(size[kind] / len(same) + .01)
        score = {k: v / (len(marks[k]) + 10) ** .5 for k, v in score.items()}
        for k in advice.get(key, []):
            if k in marks:
                score[k] = score.get(k, 0) + 4
        score.pop(key, None)
        more[key]["similar"] = sorted(score, key=lambda k: (-score[k], k))[:40]


for app in ("radarr", "radarr4k", "sonarr", "sonarr4k"):
    path = f"{CONFIGS}/{app}/{app.replace('4k', '')}.db"
    if not os.path.exists(path):
        continue
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    if app.startswith("radarr"):
        cast, directors = {}, {}
        for x in c.execute('SELECT MovieMetadataId, Name, Character, Images, Type, Job FROM Credits WHERE Type=0 OR Job=\'Director\' ORDER BY MovieMetadataId, "Order"'):
            if x["Type"] == 0:
                cast.setdefault(x["MovieMetadataId"], []).append([x["Name"] or "", x["Character"] or "", photo(json.loads(x["Images"] or "[]"))])
            elif x["Name"] not in directors.setdefault(x["MovieMetadataId"], []):
                directors[x["MovieMetadataId"]].append(x["Name"])
        for r in c.execute("SELECT m.Id AS mid, d.* FROM Movies m JOIN MovieMetadata d ON d.Id=m.MovieMetadataId"):
            add(f"film:tmdb:{r['TmdbId']}", app, r["mid"], r, day(r["InCinemas"]), day(r["DigitalRelease"], r["PhysicalRelease"]), re.sub(r"\s+Collection$", "", r["CollectionTitle"] or ""))
            key = f"film:tmdb:{r['TmdbId']}"
            remember(key, cast.get(r["Id"], []), directors.get(r["Id"], []), {**{("word", w): 1 for w in json.loads(r["Keywords"] or "[]")},
                     **{("genre", g): 1 for g in json.loads(r["Genres"] or "[]")}, **({("series", r["CollectionTmdbId"]): 2} if r["CollectionTmdbId"] else {})})
            advice.setdefault(key, [f"film:tmdb:{i}" for i in json.loads(r["Recommendations"] or "[]")])
    else:
        for r in c.execute("SELECT * FROM Series").fetchall():
            key = f"show:tvdb:{r['TvdbId']}"
            coming = c.execute("SELECT MIN(AirDateUtc) FROM Episodes WHERE SeriesId=? AND SeasonNumber>0 AND AirDateUtc>=date('now')", (r["Id"],)).fetchone()[0]
            add(key, app, r["Id"], r, home=day(coming) or day(r["FirstAired"]), collection=r["Network"])
            remember(key, [[a.get("name") or "", a.get("character") or "", photo(a.get("images"))] for a in json.loads(r["Actors"] or "[]")], [],
                     {**{("genre", g): 1 for g in json.loads(r["Genres"] or "[]")}, **({("network", r["Network"]): .6} if r["Network"] else {})})
            upcoming += [[key, e["SeasonNumber"], e["EpisodeNumber"], e["Title"] or "", e["AirDateUtc"]] for e in c.execute(
                "SELECT * FROM Episodes WHERE SeriesId=? AND SeasonNumber>0 AND AirDateUtc>=datetime('now','start of month','-1 day') AND AirDateUtc<datetime('now','start of month','+5 months')", (r["Id"],))]
            for e in c.execute("SELECT * FROM Episodes WHERE SeriesId=?", (r["Id"],)):
                episodes.append([key, e["SeasonNumber"], e["EpisodeNumber"], e["Title"] or "", e["Overview"] or ""])
                if e["EpisodeFileId"]:          # a picture from the episode, for the ones we have: TVDB's small copy
                    shot = next((x.get("remoteUrl") or "" for x in json.loads(e["Images"] or "[]") if x.get("coverType") == "screenshot"), "")
                    if shot.startswith("https://artworks.thetvdb.com/") and shot.endswith(".jpg"):
                        stills[(key, e["SeasonNumber"], e["EpisodeNumber"])] = shot[:-4] + "_t.jpg"
    c.close()
try:
    with open(f"{OUT}/metadata.json") as f:
        before = len(json.load(f)["titles"])
except (OSError, ValueError, KeyError):
    before = 0
if len(titles) < before / 2:
    sys.exit(f"Only {len(titles)} titles found, there were {before}. Kept the old details.")
fresh, tmdb_note = tmdb.update(OUT, titles)
for key, d in fresh.items():
    t = titles[key]
    for k in ("overview", "cert", "runtime", "cinema", "home"):     # UK dates and certificates where TMDB has them
        t[k] = d.get(k) or t[k]
    t["rating"] = t["rating"] or d.get("rating")                    # the IMDb score from Radarr/Sonarr comes first
    if d.get("rating") and "tmdb" not in scores.setdefault(key, {}):
        scores[key]["tmdb"] = round(d["rating"] * 10)
    if key in more:
        more[key]["cast"] = d.get("cast") or more[key]["cast"]
        more[key]["directors"] = (d.get("directors") or more[key]["directors"])[:3]
        more[key]["latest"] = d.get("latest") or []
# Sportarr: each league is a show in the sports folder, each event one of its episodes
def sportarr():
    p = f"{CONFIGS}/sportarr/sportarr.db"
    if not os.path.exists(p):
        return
    c = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=20)
    c.row_factory = sqlite3.Row
    soon = {"events": [], "leagues": {}}         # 0.54: pictures for the live sport cards (sport_events.json)
    try:
        for lg in c.execute("SELECT * FROM Leagues"):
            if lg["PosterUrl"] and lg["PosterUrl"].startswith("https://"):
                soon["leagues"][lg["Name"]] = lg["PosterUrl"]
            for e in c.execute("SELECT Title, EventDate, Images FROM Events WHERE LeagueId=? AND EventDate>=date('now','-1 day') AND EventDate<date('now','+9 days')", (lg["Id"],)):
                raw = (e["Images"] or "").strip()
                try:
                    pic = next(iter(json.loads(raw)), "") if raw.startswith("[") else raw
                except ValueError:
                    pic = ""
                if e["Title"] and isinstance(pic, str) and pic.startswith("https://"):
                    soon["events"].append({"name": e["Title"], "date": str(e["EventDate"])[:10], "league": lg["Name"], "pic": pic})
            ev = c.execute("SELECT * FROM Events WHERE LeagueId=? AND HasFile=1 AND FilePath LIKE '/data/sports/%'", (lg["Id"],)).fetchall()
            if not ev:
                continue
            folder = ev[0]["FilePath"].split("/")[3]            # /data/sports/<league folder>/...
            key = f"show:name:{folder.lower()}:"
            titles[key] = {"title": lg["Name"], "year": None, "overview": lg["Description"] or "", "genres": [lg["Sport"]] if lg["Sport"] else [],
                           "rating": None, "cert": "", "runtime": None, "cinema": None, "home": None, "collection": None}
            poster = f"{art}/{re.sub(r'[^A-Za-z0-9]+', '-', key)}-poster.jpg"
            if lg["PosterUrl"] and lg["PosterUrl"].startswith("https://") and not os.path.exists(poster):
                still((lg["PosterUrl"], poster))
            for e in ev:
                episodes.append([key, e["SeasonNumber"], e["EpisodeNumber"], e["Title"] or "", " ".join(filter(None, [e["Description"],
                                 f"{e['Venue']}." if e["Venue"] and e["Venue"] not in (e["Description"] or "") else ""])).strip()])
                raw = (e["Images"] or "").strip()        # a list of links, or now and then one plain link
                try:
                    pic = next(iter(json.loads(raw)), "") if raw.startswith("[") else raw
                except ValueError:
                    pic = ""
                if isinstance(pic, str) and pic.startswith("https://"):
                    stills[(key, e["SeasonNumber"], e["EpisodeNumber"])] = pic
    finally:
        c.close()
    with open(f"{OUT}/sport_events.json.part", "w") as f:
        json.dump(soon, f)
    os.replace(f"{OUT}/sport_events.json.part", f"{OUT}/sport_events.json")
    os.chown(f"{OUT}/sport_events.json", 568, 568)


# a poster for each season, from TMDB, kept once fetched
def season_poster(job):
    path, dst = job
    try:
        with urllib.request.urlopen(urllib.request.Request("https://image.tmdb.org/t/p/w342" + path, headers={"User-Agent": "media-player/1.0"}), timeout=20) as r:
            data = r.read(2_000_000)
    except OSError:
        return 0
    if data[:3] != b"\xff\xd8\xff":
        return 0
    with open(dst + ".part", "wb") as f:
        f.write(data)
    os.replace(dst + ".part", dst)
    return 1


jobs = [(pp, f"{art}/{re.sub(r'[^A-Za-z0-9]+', '-', key)}-s{n}.jpg") for key, d in fresh.items() if key in titles
        for n, pp in d.get("seasons") or [] if pp and 0 <= n < 10000]
jobs = [j for j in jobs if not os.path.exists(j[1])]
with concurrent.futures.ThreadPoolExecutor(8) as pool:
    copied += sum(pool.map(season_poster, jobs))


def still_(job):
    url, dst = job
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "media-player/1.0"}), timeout=20) as r:
            data = r.read(1_000_000)
    except OSError:
        return 0
    if data[:3] != b"\xff\xd8\xff" and data[:4] != b"\x89PNG" and data[8:12] != b"WEBP":
        return 0
    with open(dst + ".part", "wb") as f:
        f.write(data)
    os.replace(dst + ".part", dst)
    return 1


still = still_
try:
    sportarr()
except (sqlite3.Error, OSError, ValueError, IndexError) as e:      # Sportarr is a bonus: never lose the rest over it
    print("sportarr skipped:", e)
jobs = [(u, f"{art}/{re.sub(r'[^A-Za-z0-9]+', '-', k)}-e{s}x{e}.jpg") for (k, s, e), u in stills.items() if k in titles and 0 <= s < 10000 and 0 <= e < 10000]
jobs = [j for j in jobs if not os.path.exists(j[1])]
with concurrent.futures.ThreadPoolExecutor(8) as pool:
    copied += sum(pool.map(still, jobs))
try:
    read_reviews()
except sqlite3.Error as e:          # Plex's side is a bonus, so never lose the rest over it
    print("reviews skipped:", e)
find_similar()
for key, s in scores.items():
    if key in titles and s:
        more.setdefault(key, {"cast": [], "directors": [], "reviews": [], "similar": []})["scores"] = s
with open(f"{OUT}/details.json.part", "w") as f:
    json.dump(more, f)
os.replace(f"{OUT}/details.json.part", f"{OUT}/details.json")
with open(f"{OUT}/upcoming.json.part", "w") as f:
    json.dump(sorted({(u[0], u[1], u[2]): u for u in upcoming}.values(), key=lambda u: u[4]), f)
os.replace(f"{OUT}/upcoming.json.part", f"{OUT}/upcoming.json")
tmp = f"{OUT}/metadata.json.part"
with open(tmp, "w") as f:
    json.dump({"titles": titles, "episodes": episodes}, f)
os.replace(tmp, f"{OUT}/metadata.json")
for p in [p for p in [art, f"{OUT}/metadata.json", f"{OUT}/details.json", f"{OUT}/tmdb.json", f"{OUT}/upcoming.json", *glob.glob(f"{art}/*.jpg")] if os.path.exists(p)]:
    os.chown(p, 568, 568)
print(f"{len(titles)} titles, {len(episodes)} episodes, {copied} pictures copied, {sum(1 for d in more.values() if d['cast'])} with cast, {sum(1 for d in more.values() if d['reviews'])} with critics' reviews, {sum(1 for d in more.values() if d.get('latest'))} with latest reviews. {tmdb_note}")
