"""0.75.4: a new install showed "sports: FileNotFoundError" for a folder it never had."""
import os
import shutil

from test_player import env, web  # noqa: F401
from tellynest import library, settings


def gone(*names):
    for n in names:
        shutil.rmtree(f"{library.MEDIA}/{n}", ignore_errors=True)


def test_folders_you_never_had_are_not_an_error(env):  # noqa: F811
    library.scan()
    never = [r for r, _ in library.active() if not os.path.isdir(f"{library.MEDIA}/{r}") or not os.listdir(f"{library.MEDIA}/{r}")]
    assert never
    gone(*never); library.scan()
    assert library.state["error"] is None and library.state["files"] == 3


def test_a_folder_you_use_going_missing_still_warns(env):  # noqa: F811
    gone("movies"); library.scan()
    assert library.state["error"] == "The movies folder can't be found, so the old list was kept" and library.state["files"] == 3


def test_a_folder_picked_by_hand_warns(env, monkeypatch):  # noqa: F811
    get = settings.get
    monkeypatch.setattr(settings, "get", lambda k, *a: {"sports": "My Football"} if k == "folders" else get(k, *a))
    library.scan(); assert library.state["error"] == "The My Football folder can't be found"


def test_no_folders_at_all_says_so(env, monkeypatch, tmp_path):  # noqa: F811
    from tellynest import db
    with db.conn() as c:
        c.execute("DELETE FROM files")
    monkeypatch.setattr(library, "MEDIA", str(tmp_path / "nothing")); library.scan()
    assert library.state["error"].startswith("None of the folders could be found") and library.state["last"]
