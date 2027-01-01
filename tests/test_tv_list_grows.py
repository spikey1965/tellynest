"""0.75.8: an Apple TV that reads the same list of pieces for about 40 seconds gives up, so its list grows with what it fetches"""
import re
import types

from tellynest import main


def make(tmp_path, n, **more):
    (tmp_path / "index.m3u8").write_text("#EXTM3U\n#EXT-X-VERSION:7\n#EXT-X-TARGETDURATION:4\n#EXT-X-PLAYLIST-TYPE:EVENT\n#EXT-X-MAP:URI=\"init.mp4\"\n" + "".join(f"#EXTINF:4.004000,\ns{i:05d}.m4s\n" for i in range(n)))
    for i in range(n):
        (tmp_path / f"s{i:05d}.m4s").write_bytes(b"x")
    return types.SimpleNamespace(**{"dir": str(tmp_path), "touched": 0, "want": 0, "fed": 0, "shown": 0, "live": False, "remote": False, "mode": "convert"} | more)


def pieces(s, tv=True):
    t = main._hls(s, "index.m3u8", tv).body.decode()
    assert t.startswith("#EXTM3U\n#EXT-X-START") and t.endswith(".m4s\n") or "ENDLIST" in t or s.live
    got = [int(x) for x in re.findall(r"^s(\d{5})\.m4s$", t, re.M)]
    assert got == list(range(len(got))) and t.count("#EXTINF") == len(got)
    return len(got)


def test_list_grows_with_every_piece_and_never_shrinks(tmp_path):
    s = make(tmp_path, 60); assert pieces(s) == 12
    last = 12
    for i in range(50):
        main._hls(s, f"s{i:05d}.m4s", True); n = pieces(s)
        assert n >= last and n > i + 1 and (i < 6 or n == last + 1 or n == 12); last = n
    main._hls(s, "s00010.m4s", True); assert pieces(s) == last          # back a bit: the list mustn't get shorter


def test_only_what_is_there_is_listed(tmp_path):
    assert pieces(make(tmp_path, 5)) == 5


def test_a_finished_list_a_browser_a_chromecast_and_live_get_it_all(tmp_path):
    s = make(tmp_path, 60); assert pieces(s, False) == 60
    s.remote = True; assert pieces(s) == 60
    s.remote, s.live = False, True; assert pieces(s) == 60
    s.live = False; (tmp_path / "index.m3u8").open("a").write("#EXT-X-ENDLIST\n"); assert pieces(s) == 60


def test_a_copied_picture_too(tmp_path):
    s = make(tmp_path, 60, mode="copy"); t = main._hls(s, "index.m3u8", True).body.decode()
    assert "TARGETDURATION:20\n" in t and t.count("#EXTINF") == 12
