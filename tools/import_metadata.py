#!/usr/bin/env python3
"""Run on the NAS as root: copies descriptions and posters from Radarr/Sonarr into the player's data folder.
Read-only on their side; only film/series/episode tables are read (never Config, which holds keys).
  python3 import_metadata.py && press "Rescan" in the player"""
import glob
import json
import math
import os
import re
import shutil
import sqlite3
import sys

import tmdb

CONFIGS = os.environ.get("ARR_CONFIGS", "/srv/configs")      # holds radarr/, sonarr/ and so on
OUT = sys.argv[1] if len(sys.argv) > 1 else f"{CONFIGS}/mediabuild-player"
art = f"{OUT}/art"
os.makedirs(art, exist_ok=True)
titles, episodes, copied = {}, [], 0
more = {}           # key: cast, directors, reviews, similar
marks, advice = {}, {}      # what a title has in common with others, and Radarr's own recommendations


def rating(r):
    d = json.loads(r or "{}")
    for k in ("imdb", "tmdb"):
        if isinstance(d.get(k), dict) and d[k].get("value"):
            return round(d[k]["value"], 1)
    return round(d["value"], 1) if isinstance(d.get("value"), (int, float)) and d["value"] else None


def day(*when):
    """The earliest of these dates, as YYYY-MM-DD"""
    return min((str(w)[:10] for w in when if w and str(w)[:4] > "1900"), default=None)


def add(key, app, ident, row, cinema=None, home=None, collection=None):
    global copied
    titles.setdefault(key, {"title": row["Title"], "year": row["Year"] or None, "overview": row["Overview"] or "",
                            "genres": json.loads(row["Genres"] or "[]"), "rating": rating(row["Ratings"]),
                            "cert": row["Certification"] or "", "runtime": row["Runtime"] or None, "cinema": cinema, "home": home, "collection": collection or None})
    for what, names in (("poster", ("poster-500.jpg", "poster.jpg")), ("fanart", ("fanart.jpg", "fanart-360.jpg")), ("wide", ("fanart-360.jpg", "fanart-180.jpg"))):
        dst = f"{art}/{re.sub(r'[^A-Za-z0-9]+', '-', key)}-{what}.jpg"
        src = next((p for n in names if os.path.exists(p := f"{CONFIGS}/{app}/MediaCover/{ident}/{n}")), None)
        if src and not (os.path.exists(dst) and os.path.getmtime(dst) >= os.path.getmtime(src)):
            shutil.copyfile(src, dst)
            copied += 1


def photo(images):
    u = next((i.get("remoteUrl") or "" for i in images or [] if i.get("coverType") == "headshot"), "")
    return re.sub(r"(image\.tmdb\.org/t/p)/[^/]+/", r"\1/w185/", u) if u.startswith("https://") else ""


def remember(key, cast, directors, tags):
    if key not in more:
        more[key] = {"cast": cast[:20], "directors": directors[:3], "reviews": [], "similar": []}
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
            episodes += [[key, e["SeasonNumber"], e["EpisodeNumber"], e["Title"] or "", e["Overview"] or ""]
                         for e in c.execute("SELECT * FROM Episodes WHERE SeriesId=?", (r["Id"],))]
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
    if key in more:
        more[key]["cast"] = d.get("cast") or more[key]["cast"]
        more[key]["directors"] = (d.get("directors") or more[key]["directors"])[:3]
        more[key]["latest"] = d.get("latest") or []
try:
    read_reviews()
except sqlite3.Error as e:          # Plex's side is a bonus, so never lose the rest over it
    print("reviews skipped:", e)
find_similar()
with open(f"{OUT}/details.json.part", "w") as f:
    json.dump(more, f)
os.replace(f"{OUT}/details.json.part", f"{OUT}/details.json")
tmp = f"{OUT}/metadata.json.part"
with open(tmp, "w") as f:
    json.dump({"titles": titles, "episodes": episodes}, f)
os.replace(tmp, f"{OUT}/metadata.json")
for p in [p for p in [art, f"{OUT}/metadata.json", f"{OUT}/details.json", f"{OUT}/tmdb.json", *glob.glob(f"{art}/*.jpg")] if os.path.exists(p)]:
    os.chown(p, 568, 568)
print(f"{len(titles)} titles, {len(episodes)} episodes, {copied} pictures copied, {sum(1 for d in more.values() if d['cast'])} with cast, {sum(1 for d in more.values() if d['reviews'])} with critics' reviews, {sum(1 for d in more.values() if d.get('latest'))} with latest reviews. {tmdb_note}")
