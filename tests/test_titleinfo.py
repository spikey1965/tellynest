"""0.72: descriptions, posters, casts and episode names without Radarr or Sonarr"""
import json, os, time
import pytest
from test_player import env, web  # noqa: F401
from tellynest import arrs, db, filmography, library, people, titleinfo

KEY = "0123456789abcdef0123456789abcdef"
FILM = {"id": 45745, "title": "Sintel", "release_date": "2010-09-27", "overview": "A girl and her dragon.", "genres": [{"name": "Animation"}], "vote_average": 7.44, "vote_count": 900, "runtime": 15,
        "poster_path": "/p.jpg", "backdrop_path": "/b.jpg", "belongs_to_collection": {"name": "Blender Collection", "poster_path": "/set.jpg"},
        "release_dates": {"results": [{"iso_3166_1": "US", "release_dates": [{"certification": "R", "type": 3, "release_date": "2010-10-05T00:00:00Z"}]},
                                      {"iso_3166_1": "GB", "release_dates": [{"certification": "", "type": 3, "release_date": "2010-09-30T00:00:00Z"}, {"certification": "12A", "type": 4, "release_date": "2011-01-02T00:00:00Z"}]}]},
        "credits": {"cast": [{"id": 5, "name": "Halina Reijn", "character": "Sintel", "profile_path": "/h.jpg"}], "crew": [{"id": 6, "name": "Colin Levy", "job": "Director"}]}}
SHOW = {"id": 34, "name": "Pioneer One", "first_air_date": "2010-06-16", "overview": "Something falls.", "genres": [], "vote_average": 6, "vote_count": 3, "networks": [{"name": "VODO"}], "poster_path": "/../x.jpg",
        "content_ratings": {"results": [{"iso_3166_1": "GB", "rating": "15"}]}, "aggregate_credits": {"cast": [], "crew": []}, "created_by": [{"id": 9, "name": "Josh"}]}


@pytest.fixture
def tm(web, monkeypatch):
    said, seen, got = {"movie/45745": FILM, "tv/34": SHOW, "tv/34/season/1": {"poster_path": "/s1.jpg", "episodes": [{"episode_number": 1, "name": "Earthfall", "overview": "It lands.", "still_path": "/e1.jpg"}, {"episode_number": 2, "name": "Later", "still_path": "/e2.jpg"}]}}, [], []
    said["search/movie"] = {"results": [{"id": 1, "title": "Sintel Returns", "release_date": "2010-01-01"}, {"id": 45745, "title": "Sintel", "release_date": "2010-09-27"}]}
    said["search/tv"] = {"results": [{"id": 34, "name": "Pioneer One", "first_air_date": "2010-06-16"}]}

    def client(key, api=None):
        def get(path, **q):
            seen.append((path, q))
            x = said.get(path)
            if isinstance(x, Exception): raise x
            return json.loads(json.dumps(x))
        return get

    def fetch(url, dst):
        got.append(url); open(dst, "w").write(url); return 1
    monkeypatch.setattr(filmography, "client", client); monkeypatch.setattr(arrs, "_fetch", fetch)
    with db.conn() as c: c.execute("DELETE FROM files"); c.execute("DELETE FROM titles")
    for p in ("movies/Sintel (2010)/Sintel (2010).mkv", "movies/Holiday Video/holiday.mkv", "tv/Pioneer One/Season 01/Pioneer One - S01E01.mkv"):
        os.makedirs(os.path.dirname(f"{library.MEDIA}/{p}"), exist_ok=True); open(f"{library.MEDIA}/{p}", "wb").write(b"x")
    with open(f"{db.DATA}/metadata.json", "w") as f: json.dump({"titles": {}, "episodes": []}, f)
    library.scan()
    return type("T", (), {"said": said, "seen": seen, "got": got})


def row(key):
    with db.conn() as c: r = c.execute("SELECT * FROM titles WHERE key=?", (key,)).fetchone(); return dict(r) if r else None


def test_a_film_is_found_by_its_folder_name_and_shown_with_everything(web, tm):
    assert titleinfo.once(KEY) >= 3
    t = row("film:name:sintel:2010")
    assert (t["overview"], t["cert"], t["rating"], t["runtime"], t["collection"], t["cinema"], t["home"]) == ("A girl and her dragon.", "12A", 7.4, 15, "Blender", "2010-09-30", "2011-01-02")
    d = web.get(f"/api/title/{t['id']}").json()
    assert "Halina Reijn" in json.dumps(d) and "Colin Levy" in json.dumps(d) and web.get(f"/api/art/{t['id']}/poster").text.endswith("/t/p/w780/p.jpg") and web.get(f"/api/art/{t['id']}/fanart").status_code == 200
    with db.conn() as c: assert c.execute("SELECT tmdb FROM credited WHERE key=?", (t["key"],)).fetchone()[0] == 45745 and c.execute("SELECT count(*) FROM credits WHERE key=?", (t["key"],)).fetchone()[0] == 2


def test_a_show_gets_episode_names_and_pictures_only_for_what_is_here(web, tm):
    titleinfo.once(KEY); t = row("show:name:pioneer one:")
    assert t["title"] == "Pioneer One" and t["year"] == 2010 and t["cert"] == "15" and t["rating"] is None and t["collection"] == "VODO"
    with db.conn() as c: assert c.execute("SELECT title, overview FROM episodes WHERE key=? AND season=1 AND ep=1", (t["key"],)).fetchone()[:] == ("Earthfall", "It lands.")
    assert "https://image.tmdb.org/t/p/w300/e1.jpg" in tm.got and not [u for u in tm.got if "e2.jpg" in u or ".." in u]


def test_it_never_guesses_and_says_what_it_did_not_find(web, tm):
    titleinfo.once(KEY); assert not row("film:name:holiday video:")["overview"] and "Holiday Video" in web.get("/api/settings/tmdb").json()["info"]["lost"]
    n = len(tm.seen); assert titleinfo.once(KEY) == 0 and len(tm.seen) == n                 # not asked again for a while
    p = lambda rows, title, year: (titleinfo._pick(rows, title, year, True) or {}).get("id")
    A = {"id": 1, "title": "The Thing", "release_date": "1982-06-25", "popularity": 5}; B = {"id": 2, "title": "The Thing", "release_date": "2011-10-12", "popularity": 9}
    assert p([B, A], "The Thing", 1982) == 1 and p([B, A], "Thing", 2010) == 2 and p([A, B], "the thing", None) == 2 and p([A, B], "The Thing", 1995) is None and p([A], "Something", None) is None


def test_a_number_in_the_folder_name_settles_it(web, tm):
    g = filmography.client(KEY); assert titleinfo.find(g, "film:tmdb:77", "Whatever", 2000) == 77 and not tm.seen
    tm.said["find/tt123"] = {"movie_results": [{"id": 88}]}; assert titleinfo.find(g, "film:imdb:tt123", "x", None) == 88
    tm.said["find/99"] = {"tv_results": []}; assert titleinfo.find(g, "show:tvdb:99", "Pioneer One", 2010) == 34
    O = lambda i, c: {"id": i, "name": "The Office", "first_air_date": "2005-03-24", "origin_country": [c]}
    tm.said["search/tv"] = {"results": [O(1, "GB"), O(2, "US")]}; assert [titleinfo.find(g, "show:name:x:", f"The Office ({c})", None) for c in ("US", "UK", "AU")] == [2, 1, 0]


def test_radarr_and_sonarr_win(web, tm):
    k = "film:name:sintel:2010"; titleinfo.once(KEY)
    json.dump({"titles": {k: {"title": "Sintel", "year": 2010, "overview": "From Radarr", "genres": [], "rating": 1, "cert": "", "runtime": 1}}, "episodes": []}, open(f"{db.DATA}/metadata.json", "w"))
    library.load_metadata(); assert row(k)["overview"] == "From Radarr"
    with db.conn() as c: assert c.execute("SELECT count(*) FROM episodes").fetchone()[0] == 2          # the show's names are still there
    assert k not in [j[0] for j in titleinfo.todo({})]


def test_a_new_episode_is_looked_up_the_next_day_and_what_is_known_is_kept(web, tm):
    titleinfo.once(KEY); k = "show:name:pioneer one:"; p = f"{library.MEDIA}/tv/Pioneer One/Season 01/Pioneer One - S01E03.mkv"; open(p, "wb").write(b"x"); library.scan()
    info = titleinfo.load(); assert k not in [j[0] for j in titleinfo.todo(info)]
    info[k]["at"] -= 2 * 86400; assert k in [j[0] for j in titleinfo.todo(info)]
    titleinfo._save(info); tm.said["search/tv"] = {"results": []}; titleinfo.once(KEY); assert row(k)["overview"] == "Something falls." and titleinfo.load()[k]["tmdb"] == 34


def test_when_tmdb_stops_answering_what_was_found_is_kept(web, tm):
    tm.said["tv/34"] = filmography.Fail("TMDB didn't answer."); tm.said["movie/45745"] = FILM
    with db.conn() as c: c.execute("UPDATE titles SET added=CASE WHEN kind='film' THEN 9 ELSE 1 END")
    with pytest.raises(filmography.Fail): titleinfo.once(KEY)
    assert row("film:name:sintel:2010")["overview"] and web.get("/api/library").status_code == 200


def test_pictures_in_the_folder_need_no_key(web, tm):
    d = f"{library.MEDIA}/movies/Holiday Video"; open(f"{d}/Folder.JPG", "wb").write(b"\xff\xd8\xff\xe0pic"); open(f"{d}/fanart.png", "wb").write(b"not a picture")
    os.symlink("/etc/passwd", f"{library.MEDIA}/movies/Sintel (2010)/poster.jpg")
    assert titleinfo.local_pictures() == 1 and titleinfo.local_pictures() == 0 and not tm.seen
    t = row("film:name:holiday video:"); assert web.get(f"/api/art/{t['id']}/poster").content == b"\xff\xd8\xff\xe0pic" and web.get(f"/api/art/{t['id']}/fanart").status_code == 404
    assert web.get(f"/api/art/{row('film:name:sintel:2010')['id']}/poster").status_code == 404


def test_a_server_with_its_own_jobs_is_left_alone(web, tm):
    import threading
    open(f"{db.DATA}/host-jobs", "w").close(); titleinfo.run_forever(threading.Event()); assert not tm.seen and not os.path.exists(f"{db.DATA}/tmdb-info.json"); os.unlink(f"{db.DATA}/host-jobs")


def test_a_box_set_gets_its_own_picture(web, tm):
    titleinfo.once(KEY); assert "https://image.tmdb.org/t/p/w780/set.jpg" in tm.got
    assert web.get("/api/library").json()["sets"] == ["Blender"]
    r = web.get("/api/boxset", params={"name": "Blender"}); assert r.status_code == 200 and r.text.endswith("/set.jpg")
    assert web.get("/api/boxset", params={"name": "../Blender"}).status_code == 404 == web.get("/api/boxset", params={"name": "VODO"}).status_code      # not a film series
    assert library.set_art("\u4e03\u4eba") != library.set_art("\u6d6a\u4eba") and "/" not in library.set_art("../../x")
