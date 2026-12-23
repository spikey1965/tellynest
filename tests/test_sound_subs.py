"""0.66: how the sound is mixed, and moving subtitles"""
import glob
import importlib.util
import itertools
import os
import re
import subprocess

import pytest

from tellynest import media
from test_player import env, web, no_codes, _pic, APPLE  # noqa: F401


def test_normal_is_exactly_what_it_was():
    old = "/old/tellynest/media.py"
    if not os.path.exists(old):
        pytest.skip("only where the last version is at hand")
    spec = importlib.util.spec_from_file_location("tellynest.media_old", old); was = importlib.util.module_from_spec(spec); spec.loader.exec_module(was)
    n = 0
    for codec, ch, sur, mode, eng, burn, at, dv in itertools.product(("aac", "ac3", "eac3", "dts", "truehd"), (1, 2, 6, 8), (False, True, "aac"), ("copy", "convert"), ("cpu", "gpu", "nvenc"), (None, 3), (0, 30), (0, 8)):
        a = {"index": 1, "codec": codec, "ch": ch}; x = ("/x.mkv", {"video": _pic(dv=dv, w=3840, h=2160)}, mode, 1080, 8000, a, at, eng, "/out", bool(dv), sur, burn, "natural")
        assert media.ffmpeg_args(*x) == was.ffmpeg_args(*x) and media.sound(a, sur) == was.sound(a, sur) and media.sound_name(a, sur) == was.sound_name(a, sur); n += 1
    assert n > 1000


def test_apple_tv_keeps_dolby_whatever_is_saved(web, monkeypatch):
    seen = []
    real = media.start
    monkeypatch.setattr(media, "start", lambda *a, **k: seen.append(a[-1]) or real(*a, **k))
    t = web.get("/api/title/1").json()["items"][0]["files"][0]["id"]
    assert web.get("/api/library").json()["menu"]["sound"] == "normal"
    assert web.post("/api/account/sound", json={"sound": "loud"}).status_code == 400 and web.post("/api/account/sound", json={"sound": "night"}).status_code == 200
    look = web.get("/api/library").json()["menu"]["look"]; web.post("/api/account/look", json={"look": look | {"theme": "light"}})
    m = web.get("/api/library").json()["menu"]; assert m["sound"] == "night" and m["look"]["theme"] == "light"            # neither wipes the other
    d = web.post(f"/api/play/{t}", json={"surround": True}).json(); assert d["tone"] == "normal" and seen[-1] == "normal"  # asked for nothing: untouched
    d = web.post(f"/api/play/{t}", json={"sound": "night", "hevc": True}).json(); assert d["tone"] == "night" and d["sound"] in ("Stereo", "")
    assert web.post(f"/api/play/{t}", json={"sound": "??"}).json()["tone"] == "normal"
    f, a = {"id": 1, "path": "/x.mkv", "size": 9 ** 9}, [{"index": 1, "codec": "eac3", "ch": 6, "lang": "eng", "title": "", "default": True}]
    monkeypatch.setattr(media, "admit", lambda s, full, limit=0: s)
    args = lambda tone: real("b", f, {"video": _pic(), "audio": a, "duration": 5000, "start": 0}, "auto", APPLE, None, 0, tone=tone).args("copy")
    assert "-af" not in args("normal") and "-af" in args("clear") and args("clear")[args("clear").index("-c:v") + 1] == "copy"


LAYOUTS = {"5.1": 6, "5.1(side)": 6, "7.1": 8, "stereo": 2, "mono": 1}


def level(path, cut, extra=""):
    r = subprocess.run(["ffmpeg", "-nostats", "-i", path, "-af", f"atrim={cut},{extra}volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
    return float(re.search(r"mean_volume: (\S+)", r)[1]), float(re.search(r"max_volume: (\S+)", r)[1])


@pytest.mark.parametrize("layout", LAYOUTS)
def test_what_it_sounds_like(tmp_path, layout):
    """quiet speech, and loud effects two seconds in every eight; low enough that the usual mix has room for them all"""
    ch, s, e = LAYOUTS[layout], "0.04*sin(2*PI*1000*t)", "0.3*sin(2*PI*300*t)*lt(mod(t\\,8)\\,2)"
    parts = [e, e, s, "0"] + [e] * (ch - 4) if ch > 2 else [f"0.5*{e}+0.7*{s}"] * ch
    src = str(tmp_path / "a.mkv")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25", "-f", "lavfi", "-i", f"aevalsrc={'|'.join(parts)}:c={layout}:s=48000", "-t", "20", "-c:v", "libx264", "-preset", "ultrafast", "-g", "50", "-c:a", "flac", src], check=True)
    v, gap, start = _pic(codec="h264"), {}, {}
    for tone in media.TONES:
        for at in (0, 4):
            out = tmp_path / f"{tone}{at}"; out.mkdir()
            subprocess.run(media.ffmpeg_args(src, {"video": v | {"index": 0}}, "copy", 180, 1000, {"index": 1, "codec": "flac", "ch": ch}, at, "copy", str(out), tone=tone), check=True)
            m = str(out / "index.m3u8"); r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,start_time,channels", "-of", "csv=p=0", m], capture_output=True, text=True, check=True).stdout.split()
            start[tone, at] = {x.split(",")[0]: float(x.split(",")[-1]) for x in r}
        m = str(tmp_path / f"{tone}0" / "index.m3u8"); quiet, loud = level(m, "12:15"), level(m, "8.5:9.8"); gap[tone] = loud[0] - quiet[0]
        if tone != "normal": assert level(m, "0:19")[1] < -0.3                                                      # never distorted
    assert gap["night"] < gap["clear"] - 6 and gap["clear"] < gap["normal"] - (5 if ch > 2 else .5)
    for tone, at in itertools.product(("clear", "night"), (0, 4)):                                                  # and it still matches the picture
        assert all(abs(start[tone, at][k] - start["normal", at][k]) < .03 for k in ("video", "audio")), (tone, at, start)


def test_night_with_subtitles_in_the_picture():
    a = media.ffmpeg_args("/x.mkv", {"video": _pic(w=1920, h=1080)}, "convert", 720, 4000, {"index": 1, "codec": "dts", "ch": 6}, 30, "cpu", "/o", burn=3, tone="night")
    assert a.count("-af") == 1 and "-filter_complex" in a and "acompressor" in a[a.index("-af") + 1]


def test_moving_subtitles(web, env):
    fid = web.get("/api/title/1").json()["items"][0]["files"][0]["id"]
    subs = {x["id"]: x for x in web.post(f"/api/play/{fid}", json={}).json()["subs"]}; assert subs["f0"]["shift"] == 0
    get = lambda s="f0", q="": re.search(r"(\S+) --> (\S+)", web.get(f"/api/subs/{fid}/{s}{q}").text)
    go = lambda n, s="f0": web.post(f"/api/subs/{fid}/{s}/shift", json={"shift": n})
    assert get()[1] == "00:00:20.000" and get(q="?shift=1.5")[1] == "00:00:21.500" and get()[1] == "00:00:20.000"           # trying it saves nothing
    assert go(2.5).json() == {"shift": 2.5} and get()[1] == "00:00:22.500" and get(q="?offset=10")[1] == "00:00:12.500"      # an app that knows nothing of it gets it too
    assert get(q="?shift=1")[1] == "00:00:21.000" and get(q="?shift=0")[1] == "00:00:20.000"                                # never both
    assert go(-1).status_code == 200 and get()[1] == "00:00:19.000" and web.post(f"/api/play/{fid}", json={}).json()["subs"][0]["shift"] == -1
    assert go(121).status_code == 422 and go(1, "f9").status_code == 404 and go(1, "p1").status_code == 404
    srt = glob.glob(f"{env}/**/*.en.srt", recursive=True)[0]
    new = srt.replace(".en.srt", ".de.srt"); open(new, "w").write("1\n00:00:05,000 --> 00:00:06,000\nHallo\n")              # another one arrives, and sorts first
    assert get("f0")[1] == "00:00:05.000" and get("f1")[1] == "00:00:19.000"; os.unlink(new)
    from tellynest import backup
    bk = backup.make(); go(9); assert web.post(f"/api/backups/{bk}/restore").status_code == 200 and get()[1] == "00:00:19.000"
    os.utime(srt, (1, 1)); assert get()[1] == "00:00:20.000"                                                                # replaced: starts afresh
    go(3); assert get()[1] == "00:00:23.000"; go(0); assert get()[1] == "00:00:20.000"
