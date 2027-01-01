"""Probing, the choice between copying and converting, and the ffmpeg sessions that feed the browser (HLS).

A session belongs to one viewer and starts at one point in the file; seeking outside the buffer starts a new one.
ffmpeg is paused when it gets far enough ahead, and stopped when the viewer goes quiet."""
import contextvars
import json
import logging
import os
import re
import secrets
import shutil
import signal
import subprocess
import threading
import time

from . import auth, db, settings

visitor = contextvars.ContextVar("visitor", default=False)          # is the one asking away from home? Set by the routes that start a video

log = logging.getLogger("tellynest.media")
WORK = os.environ.get("TELLYNEST_TRANSCODE", "/transcode")
CARD = ("/dev/nvidiactl", "/dev/dxg")           # Linux, and Docker on Windows
MAX_SESSIONS = int(os.environ.get("TELLYNEST_MAX_SESSIONS", "6"))
IDLE = 60                       # seconds without a request or a heartbeat
AHEAD_SEGS, AHEAD_BYTES = 15, 300_000_000
KEEP_BEHIND = 8
QUALITY = {"1080": (1080, 8000), "720": (720, 4000), "480": (480, 1500)}
TEXT_SUBS = {"subrip", "ass", "ssa", "mov_text", "webvtt", "text"}
PICTURE_SUBS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle"}      # pictures, not text: they can only be burned into the video
CUDA = {"hevc", "h264", "mpeg2video", "vc1", "vp9"}
LOOKS = {"natural": (100, "hable"), "bright": (60, "hable"), "rich": (100, "mobius")}       # how HDR is shown on an ordinary screen
RATES = {"low": 0.6, "normal": 1, "high": 1.5}                  # of the usual data rate
CODECS = {"hevc": "HEVC", "h264": "10-bit H.264", "mpeg2video": "MPEG-2", "vc1": "VC-1", "vp9": "VP9", "av1": "AV1", "mpeg4": "MPEG-4"}
NEVER = "This device can't play this one as it is, and converting is switched off on this server. Try the Apple TV app or another device."


def tonemap(look="natural"):
    light, way = LOOKS[look]
    return (f"zscale=t=linear:npl={light},format=gbrpf32le,zscale=p=bt709,tonemap={way}:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


TONEMAP = tonemap()


class Busy(Exception):
    pass


class CantPlay(Exception):
    pass


def rate(text):
    a, _, b = (text or "").partition("/")
    try:
        return round(int(a) / int(b or 1), 3)
    except (ValueError, ZeroDivisionError):
        return 0


def hdr_range(path, s):
    """pq, hlg or nothing. Broadcast HLG calls itself ordinary and only says so inside the picture, so look there too."""
    t = s.get("color_transfer")
    if t == "bt2020-10" and s["codec_name"] == "hevc":
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", str(s["index"]), "-read_intervals", "%+#1", "-show_entries",
                            "frame=color_transfer", "-of", "csv=p=0", path], capture_output=True, text=True, timeout=60)
        t = "arib-std-b67" if "arib-std-b67" in r.stdout else t
    return {"smpte2084": "pq", "arib-std-b67": "hlg"}.get(t, "")


def probe(f):
    """Facts about a file, read once and remembered until the file changes."""
    if f["probe"]:
        old = json.loads(f["probe"])
        if old["video"]["codec"] != "hevc" or "setup" in old["video"]:      # older notes didn't say which kind of HDR
            return old
    r = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-show_chapters", "-of", "json", f["path"]],
                       capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise CantPlay("This file can't be read. It may be damaged or still downloading.")
    d = json.loads(r.stdout)
    out = {"duration": float(d["format"].get("duration") or 0), "start": float(d["format"].get("start_time") or 0),
           "video": None, "audio": [], "subs": []}
    for s in d["streams"]:
        tags, disp = s.get("tags") or {}, s.get("disposition") or {}
        lang = tags.get("language", "")
        if s["codec_type"] == "video" and not out["video"] and not disp.get("attached_pic"):
            dv = next((x for x in s.get("side_data_list", []) if "dv_profile" in x), {})
            out["video"] = {"index": s["index"], "codec": s["codec_name"], "w": s.get("width", 0), "h": s.get("height", 0),
                            "pix": s.get("pix_fmt", ""), "hdr": s.get("color_transfer") in ("smpte2084", "arib-std-b67"),
                            "dv": dv.get("dv_profile"), "range": hdr_range(f["path"], s), "dvok": False, "setup": int(s.get("extradata_size") or 0) > 60, "fps": rate(s.get("avg_frame_rate")), "interlaced": s.get("field_order", "progressive") not in ("progressive", "unknown")}
            v, compat = out["video"], dv.get("dv_bl_signal_compatibility_id")
            # files converted elsewhere can still say Dolby Vision when there's none left, so the picture has to agree
            v["dvok"] = v["dv"] == 5 or v["dv"] == 8 and (compat in (1, 6) and v["range"] == "pq" or compat == 4 and v["range"] == "hlg")
        elif s["codec_type"] == "audio":
            out["audio"].append({"index": s["index"], "codec": s["codec_name"], "ch": s.get("channels", 2), "lang": lang,
                                 "title": tags.get("title", ""), "default": bool(disp.get("default"))})
        elif s["codec_type"] == "subtitle" and s.get("codec_name") in TEXT_SUBS:
            out["subs"].append({"index": s["index"], "lang": lang, "title": tags.get("title", ""), "forced": bool(disp.get("forced"))})
    if not out["video"]:
        raise CantPlay("There's no picture in this file.")
    out["chapters"] = _chapters(d.get("chapters"))
    out["pics"] = _pics(d["streams"])
    with db.conn() as c:
        c.execute("UPDATE files SET probe=? WHERE id=?", (json.dumps(out), f["id"]))
    return out


def _chapters(raw):
    """[{t, title}] when a file has real chapters (two or more); made-up names like 'Chapter 3' are left blank"""
    out = []
    for ch in (raw or [])[:200]:
        try:
            t = float(ch.get("start_time") or 0)
        except (TypeError, ValueError):
            continue
        name = ((ch.get("tags") or {}).get("title") or "").strip()[:80]
        if re.fullmatch(r"(?i)(chapter\s*)?\d+|\d{1,2}:\d{2}(:\d{2}(\.\d+)?)?", name):
            name = ""
        out.append({"t": round(t, 2), "title": name})
    return out if len(out) > 1 else []


def _pics(streams):
    out = []
    for s in streams:
        if s.get("codec_type") == "subtitle" and s.get("codec_name") in PICTURE_SUBS:
            tags, disp = s.get("tags") or {}, s.get("disposition") or {}
            out.append({"index": s["index"], "lang": tags.get("language", ""), "title": tags.get("title", ""), "forced": bool(disp.get("forced"))})
    return out


def chapters(f, p):
    """A file's chapters (and picture subtitles). Files read before these were noted get them now, once."""
    if "chapters" in p and "pics" in p:
        return p["chapters"]
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_chapters", "-show_streams", "-of", "json", f["path"]], capture_output=True, text=True, timeout=30)
        d = json.loads(r.stdout or "{}") if not r.returncode else {}
        p["chapters"], p["pics"] = _chapters(d.get("chapters")), _pics(d.get("streams") or [])
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    with db.conn() as c:
        c.execute("UPDATE files SET probe=? WHERE id=?", (json.dumps(p), f["id"]))
    return p["chapters"]


def decide(p, quality, caps, most=0, never=False):
    """('copy' | 'convert', target height, kbps). Copy keeps the original picture and costs almost nothing.
    most is the admin's highest quality: anything bigger is made smaller, even if the browser could show it as it is.
    never: nothing may be converted, so a smaller size that's asked for (a slow connection does it too) gets the original."""
    v = p["video"]
    if never:
        quality = "best"
    if v["dv"] == 5:
        if caps.get("dv") and caps.get("hevc10") and quality not in QUALITY and (not most or most >= 2160):
            return "copy", v["h"], 0
        raise CantPlay("This copy is Dolby Vision only. It needs a Dolby Vision TV and the best quality, or the colours come out wrong.")
    if quality not in QUALITY:
        fits = not most or v["h"] <= most + 8 and v["w"] <= most * 16 / 9 + 8
        if not fits:
            pass
        elif v["codec"] == "h264" and v["pix"] in ("yuv420p", "yuvj420p") and not v["interlaced"]:
            return "copy", v["h"], 0
        elif v["codec"] == "hevc" and v["pix"] == "yuv420p" and caps.get("hevc"):
            return "copy", v["h"], 0
        elif v["codec"] == "hevc" and v["pix"] == "yuv420p10le" and caps.get("hevc10") and (caps.get("hdr", True) or not v.get("range")):
            return "copy", v["h"], 0
        quality = "1080"
    if never:
        raise CantPlay(NEVER)
    return ("convert",) + picture(quality, most)


def reason(p, quality, caps, most=0, burn=None):
    """Why a video is being converted, in words for the admin"""
    v = p["video"]
    if burn is not None:
        return "The subtitles are drawn into the picture"
    if quality in QUALITY:
        return f"{quality}p was picked, or the connection is slow"
    if most and (v["h"] > most + 8 or v["w"] > most * 16 / 9 + 8):
        return f"It's bigger than the {most}p allowed here"
    if v["interlaced"]:
        return "It's an interlaced TV picture"
    if v["codec"] == "hevc" and caps.get("hevc10") and v.get("range"):
        return "This screen doesn't show HDR"
    return f"This device can't play {CODECS.get(v['codec'], v['codec'].upper())} video"


def picture(quality, most):
    """(height, kbps) for a converted picture"""
    return QUALITY[str(min(int(quality) if quality in QUALITY else 1080, most or 1080))]


# 0.66: how the sound is mixed, as each person likes it. "normal" is left exactly as it always was. The others are made in stereo.
TONES = ("normal", "clear", "night")


def tone_filter(ch, tone):
    """clear: speech up against the music and effects. night: that, with quiet and loud brought closer together."""
    if tone not in TONES[1:]:
        return ""
    if ch > 2:                  # speech has a speaker of its own, the middle one
        f = "aformat=channel_layouts=5.1,pan=stereo|c0=0.40*FL+0.85*FC+0.25*BL|c1=0.40*FR+0.85*FC+0.25*BR"
    else:                       # it's mixed in with the rest, so only so much can be done
        f = "aformat=channel_layouts=stereo,pan=stereo|c0=0.95*c0+0.25*c1|c1=0.95*c1+0.25*c0,equalizer=f=2200:t=q:w=0.7:g=3,bass=g=-3:f=150"
    if tone == "night":
        f += ",acompressor=threshold=0.05:ratio=5:attack=10:release=300:makeup=2.5"
    return f + ",alimiter=limit=0.89:level=disabled:latency=1"


def sound(audio, surround, tone="normal"):
    """(codec, channels, untouched) of what the viewer gets. Browsers get stereo; an Apple TV can take Dolby as it is.
    Other surround becomes AAC: a Dolby track made here can come too late for the start of the video, which then won't open.
    surround is False, True, or "aac" to leave Dolby out."""
    if not audio:
        return "", 0, False
    if tone in TONES[1:]:
        return "aac", 2, False
    codec, ch = audio["codec"], audio["ch"]
    if codec == "aac" and ch <= (6 if surround else 2) or surround is True and codec in ("ac3", "eac3"):
        return codec, ch, True
    return "aac", min(ch, 6) if surround else 2, False


def sound_name(audio, surround, tone="normal"):
    codec, ch, _ = sound(audio, surround, tone)
    if ch <= 2:
        return "Stereo" if ch else ""
    return {"ac3": "Dolby Digital", "eac3": "Dolby Digital Plus"}.get(codec, "Surround") + {6: " 5.1", 7: " 6.1", 8: " 7.1"}.get(ch, "")


def size_of(v):
    """2160, 1080 and so on, whatever shape the picture is"""
    return max(v["h"], round(v["w"] * 9 / 16))


def pace(f, p):
    """kbit/s the file needs on average"""
    return int((f["size"] or 0) * 8 / max(p["duration"], 1) / 1000)


def card():
    """Is there an NVIDIA card in this container? Without one, trying it first only makes every start slower."""
    return any(os.path.exists(x) for x in CARD)


def ffmpeg_args(path, p, mode, height, kbps, audio, start, engine, out, dv=False, surround=False, burn=None, look="natural", tone="normal"):
    """engine: gpu (decode + encode on the card), nvenc (CPU decode), cpu"""
    v = p["video"]
    a = ["ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-v", "error", "-y", "-threads", "4"]
    if mode == "convert" and engine == "gpu":
        a += ["-hwaccel", "cuda", "-hwaccel_output_format", "cuda"]
    if start > 0:
        a += ["-ss", f"{start:.3f}"]
    burn = burn if mode == "convert" else None
    a += ["-i", path, "-map", "[o]" if burn is not None else f"0:{v['index']}"]
    if burn is not None:        # the subtitle read on its own: from the same reader as the sound, ffmpeg keeps stopping to wait for it (5x slower)
        a[a.index("-i") + 2:a.index("-i") + 2] = (["-ss", f"{start:.3f}"] if start > 0 else []) + ["-i", path]
    if audio:
        a += ["-map", f"0:{audio['index']}"]
    a += ["-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1"]
    if mode == "copy":
        a += ["-c:v", "copy"]
        if v["codec"] == "hevc":
            # some recordings keep the picture's setup inside the video, where HLS players don't look: bring it to the front
            fix = [] if v.get("setup", True) else ["hevc_mp4toannexb", "extract_extradata"]
            if dv:          # keep Dolby Vision, and say so in the file
                a += ["-tag:v", "dvh1" if v["dv"] == 5 else "hvc1", "-strict", "unofficial"]
            else:
                a += ["-tag:v", "hvc1"]
                fix += ["dovi_rpu=strip=1"] if v["dv"] else []
            a += ["-bsf:v", ",".join(fix)] if fix else []
    else:
        # fit inside a 16:9 box of the target height, never bigger than the source
        box = f"w='trunc(iw*min(1,min({height}*16/9/iw,{height}/ih))/2)*2':h='trunc(ih*min(1,min({height}*16/9/iw,{height}/ih))/2)*2'"
        vf = []
        if engine == "gpu":
            vf += ["yadif_cuda=deint=interlaced"] if v["interlaced"] else []
            vf += [f"scale_cuda={box}:format=" + ("p010le" if v["hdr"] else "yuv420p")]
            vf += ["hwdownload,format=p010le," + tonemap(look)] if v["hdr"] else []
        else:
            vf += ["yadif=deint=interlaced"] if v["interlaced"] else []
            vf += [f"scale={box}", tonemap(look) if v["hdr"] else "format=yuv420p"]
        if burn is None:
            a += ["-vf", ",".join(vf)]
        else:
            # a picture subtitle is laid over the finished picture, at its size: cheap, and the card still does the heavy work
            if engine == "gpu" and not v["hdr"]:
                vf += ["hwdownload,format=yuv420p"]
            k = min(1, height * 16 / 9 / v["w"], height / v["h"]) if v["w"] and v["h"] else 1
            ow, oh = int(v["w"] * k / 2) * 2, int(v["h"] * k / 2) * 2
            a += ["-filter_complex", f"[0:{v['index']}]{','.join(vf)}[v];[1:{burn}]scale={ow}:{oh}[s];[v][s]overlay=eof_action=pass:format=yuv420[o]"]
        a += ["-c:v", "libx264" if engine == "cpu" else "h264_nvenc"]
        a += ["-preset", "veryfast"] if engine == "cpu" else ["-preset", "p4", "-forced-idr", "1"]
        a += ["-profile:v", "high", "-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.25)}k", "-bufsize", f"{kbps * 2}k",
              "-force_key_frames", "expr:gte(t,n_forced*4)"]
    if audio:
        codec, ch, untouched = sound(audio, surround, tone)
        # a converted picture starts exactly where it's asked to, but copied sound starts a few seconds before
        a += ["-c:a", "copy"] if untouched and mode == "copy" else \
             ["-c:a", codec, "-b:a", "448k" if ch > 2 else "192k", "-ac", str(ch), "-ar", "48000"]
        mix = tone_filter(audio["ch"], tone)
        a += ["-af", mix] if mix else []
    return a + ["-max_muxing_queue_size", "1024", "-f", "hls", "-hls_time", "4", "-hls_playlist_type", "event",
                "-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", "init.mp4", "-hls_flags", "independent_segments+temp_file",
                "-hls_segment_filename", os.path.join(out, "s%05d.m4s"), os.path.join(out, "index.m3u8")]


def keyframe_before(path, p, t):
    """A copied picture can only start on a key frame; find it so sound, subtitles and the clock all agree."""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", str(p["video"]["index"]), "-read_intervals",
                        f"{t + p['start']:.3f}%+#1", "-show_entries", "packet=pts_time", "-of", "csv=p=0", path],
                       capture_output=True, text=True, timeout=30)
    m = re.search(r"-?\d+(\.\d+)?", r.stdout)
    return max(0.0, float(m[0]) - p["start"]) if m else t


def codec_names(init):
    """(the picture's codec, its Dolby Vision codec) in the words HLS uses, read from the start of the video"""
    i = init.find(b"hvcC")
    if i < 4 or int.from_bytes(init[i - 4:i]) <= 31:        # 31 is an empty one
        return "", ""
    b = init[i + 4:i + 17]
    extra = b[6:12].rstrip(b"\0")
    space, tier = ("", "A", "B", "C")[b[1] >> 6], "H" if b[1] & 32 else "L"
    name = f"hvc1.{space}{b[1] & 31}.{int(f'{int.from_bytes(b[2:6]):032b}'[::-1], 2):X}.{tier}{b[12]}" + "".join(f".{x:X}" for x in extra)
    j = max(init.find(b"dvcC"), init.find(b"dvvC"))
    n = int.from_bytes(init[j + 6:j + 8]) if j > 0 else 0
    return name, f"dvh1.{n >> 9:02d}.{n >> 3 & 63:02d}" if n else ""


def master(s):
    """The front page Apple TV needs before it will show HDR: it says what kind of picture is coming."""
    with open(os.path.join(s.dir, "init.mp4"), "rb") as f:
        name, dolby = codec_names(f.read(200_000))
    v = s.p["video"]
    need = pace(s.file, s.p) * 1000 or 20_000_000
    voice = {"ac3": "ac-3", "eac3": "ec-3"}.get(sound(s.audio, s.surround, s.tone)[0], "mp4a.40.2")
    line = [f"BANDWIDTH={need * 2}", f"AVERAGE-BANDWIDTH={need}",
            'CODECS="' + ",".join([dolby if v["dv"] == 5 else name] + ([voice] if s.audio else [])) + '"']
    if not name:
        log.warning("file %s doesn't say what its picture is", s.file["id"])
        line.pop()
    if dolby and v["dv"] != 5:
        line.append(f'SUPPLEMENTAL-CODECS="{dolby}/{"db4h" if v["range"] == "hlg" else "db1p"}"')
    line += [f"RESOLUTION={v['w']}x{v['h']}"] + ([f"FRAME-RATE={v['fps']:.3f}"] if v["fps"] else [])
    line.append("VIDEO-RANGE=" + ("PQ" if v["dv"] == 5 else v["range"].upper() or "SDR"))
    return "#EXTM3U\n#EXT-X-VERSION:7\n#EXT-X-INDEPENDENT-SEGMENTS\n#EXT-X-STREAM-INF:" + ",".join(line) + "\nindex.m3u8\n"


class Session:
    live = False
    label = device = ""
    cast = asked = None             # the key for a Chromecast or AirPlay, and the file that was asked for
    remote = False                  # a TV has fetched it with that key
    dv = surround = False
    burn = None                     # a picture subtitle burned into the video
    look, why = "natural", ""       # how HDR is shown on an ordinary screen, and why it's converted at all
    tone = "normal"                 # how the sound is mixed
    pos = None                      # how far in they are, as their player last said
    ahead = AHEAD_SEGS              # how many segments to get ahead
    shown = 0                       # how many segments an Apple TV has been told about

    def __init__(self, user, f, p, mode, height, kbps, audio, start):
        self.id, self.user, self.mode = secrets.token_urlsafe(16), user, mode
        self.file, self.p, self.height, self.kbps, self.audio, self.start = f, p, height, kbps, audio, start
        self.dir = os.path.join(WORK, self.id)
        self.began, self.outside = time.time(), visitor.get()
        self.touched, self.want, self.paused, self.proc, self.engine = time.time(), 0, False, None, ""
        self.closed = self.ready = False

    def engines(self):
        v = self.p["video"]
        if self.mode == "copy":
            return ["copy"]
        gpu_ok = v["codec"] in CUDA and not (v["codec"] == "h264" and "10" in v["pix"])
        return ((["gpu"] if gpu_ok else []) + ["nvenc"] if card() else []) + ["cpu"]

    def args(self, engine):
        at = self.start + 0.01 if self.mode == "copy" and self.start else self.start
        return ffmpeg_args(self.file["path"], self.p, self.mode, self.height, self.kbps, self.audio, at, engine, self.dir, self.dv, self.surround, self.burn, self.look, self.tone)

    def launch(self):
        cpu = settings.get("convert")["engine"] == "cpu"
        for e in [e for e in self.engines() if not cpu or e in ("cpu", "copy")]:
            if e == "cpu":
                self.cpu_room()
            shutil.rmtree(self.dir, ignore_errors=True)
            os.makedirs(self.dir)
            with open(os.path.join(self.dir, "log"), "wb") as err:
                self.proc = subprocess.Popen(self.args(e), stdout=subprocess.DEVNULL, stderr=err)
            self.engine = e
            end = time.time() + 40
            while time.time() < end and not self.closed:
                if os.path.exists(os.path.join(self.dir, "index.m3u8")):
                    if self.surround is True and self.silent_start():
                        self.kill()
                        self.surround = "aac"
                        return self.launch()
                    return
                if self.proc.poll() is not None:
                    break
                time.sleep(0.05)
            self.kill()
            if self.closed:
                raise CantPlay("Stopped.")
            with open(os.path.join(self.dir, "log"), errors="replace") as fh:
                log.warning("%s failed for file %s: %s", e, self.file["id"], re.sub(r"/s/[^/\s]+/", "/s/***/", fh.read())[-400:].strip())
        raise CantPlay("This file couldn't be converted for the browser.")

    def cpu_room(self):
        """The processor can have a lower limit of its own. Looked at here, as the card can fail and leave the work to it."""
        most = settings.get("encode")["cpu_most"]
        with _lock:
            if most and not self.live and sum(x.engine == "cpu" and not x.live for x in sessions.values() if x is not self) >= most:
                raise Busy(f"The processor is already converting {most} video{'s' if most > 1 else ''}, which is its limit. Try again when one has finished.")
            self.engine = "cpu"

    def silent_start(self):
        """Dolby sound that came too late to be described at the start of the video"""
        with open(os.path.join(self.dir, "log"), errors="replace") as fh:
            return "Cannot write moov" in fh.read(5000)

    def segments(self):
        try:
            return sorted(int(n[1:6]) for n in os.listdir(self.dir) if re.fullmatch(r"s\d{5}\.m4s", n))
        except OSError:
            return []

    def tend(self):
        segs = self.segments()
        for n in segs:
            if n < self.want - KEEP_BEHIND:
                try:
                    os.unlink(os.path.join(self.dir, f"s{n:05d}.m4s"))
                except OSError:
                    pass
        if self.proc is None or self.proc.poll() is not None:
            return
        ahead = [n for n in segs if n > self.want]
        size = 0
        for n in ahead:
            try:
                size += os.path.getsize(os.path.join(self.dir, f"s{n:05d}.m4s"))
            except OSError:
                pass
        # always leave at least 3 segments ahead, or a very high bitrate could stall the player
        most = max(AHEAD_BYTES, int(self.ahead * 4 * self.kbps * 1.25 * 125 * 1.2))         # room for all of it, sound too
        far = len(ahead) > self.ahead or (size > most and len(ahead) > 3)
        near = len(ahead) < max(self.ahead // 2, 5) and (size < most // 2 or len(ahead) <= 3)
        if far and not self.paused:
            self.proc.send_signal(signal.SIGSTOP)
            self.paused = True
        elif near and self.paused:
            self.proc.send_signal(signal.SIGCONT)
            self.paused = False

    def kill(self):
        if self.proc and self.proc.poll() is None:
            self.proc.kill()            # SIGKILL also ends a paused process
            self.proc.wait()

    def close(self):
        self.closed = True
        self.kill()
        shutil.rmtree(self.dir, ignore_errors=True)


CODES = {x: k for k, v in auth.LANGS.items() for x in (k, *v[1:])}


def language(tag):
    """eng for en, eng or en-GB; nothing for a language that isn't known"""
    return CODES.get(re.split(r"[-_.]", tag.lower())[0], "")


def pick_subs(subs, heard, mode, lang):
    """The id of the subtitles to start with, or None. heard is the sound's language, which many files don't say."""
    heard, mine = language(heard), [s for s in subs if language(s["lang"]) == lang]
    if mode == "off":
        return None
    if mode == "foreign" and heard in ("", lang):
        mine = [s for s in mine if s["forced"]]            # only the parts spoken in another language
    # a separate file is ready at once; ones inside the video have to be read out first
    best = max(mine, key=lambda s: (s["forced"] == (mode == "foreign" and heard in ("", lang)), not s["deaf"], s["id"][0] == "f"), default=None)
    return best and best["id"]


def pick_audio(tracks, wanted=None, lang="eng"):
    """The track asked for, else the main one in the person's language, else the file's own default."""
    def score(a):
        extra = re.search(r"comment|descri", a["title"], re.I) is not None
        return (a["index"] == wanted, not extra, language(a["lang"]) == lang, a["default"])
    return max(tracks, key=score, default=None)


def warm():
    """The card compiles its scaling code on first use (about 5 s). Do that now and keep the result in CUDA_CACHE_PATH."""
    for src, vf in (("yuv420p", "scale_cuda=640:360:format=yuv420p"), ("yuv420p10le", "scale_cuda=640:360:format=yuv420p"),
                    ("yuv420p10le", "scale_cuda=640:360:format=p010le"), ("yuv420p", "yadif_cuda,scale_cuda=640:360:format=yuv420p")):
        fmt = "p010le" if "10" in src else "nv12"        # the formats the card's decoder produces
        r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-init_hw_device", "cuda=c", "-filter_hw_device", "c", "-f", "lavfi",
                            "-i", "testsrc2=s=1280x720:d=0.2", "-vf", f"format={fmt},hwupload,{vf}", "-c:v", "h264_nvenc", "-f", "null", "-"]
                           if "p010le" not in vf else
                           ["ffmpeg", "-nostdin", "-v", "error", "-init_hw_device", "cuda=c", "-filter_hw_device", "c", "-f", "lavfi",
                            "-i", "testsrc2=s=1280x720:d=0.2", "-vf", f"format={fmt},hwupload,{vf},hwdownload,format=p010le", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=60)
        if r.returncode:
            log.warning("graphics card not ready (%s); conversion falls back to the CPU if needed", r.stderr.strip()[-200:])
            return
    log.info("graphics card ready")


sessions = {}
_lock = threading.Lock()


def start(user, f, p, quality, caps, audio_index, at, replaces=None, limit=0, lang="eng", most=None, device="", burn=None, tone="normal"):
    cfg, enc = settings.get("convert"), settings.get("encode")
    never = bool(enc["never"])
    burn = None if never else burn
    top = cfg["quality"] if most is None else most
    mode, height, kbps = decide(p, quality, caps, top, never)
    if burn is not None and mode == "copy":         # a picture subtitle has to be drawn into the video
        mode, (height, kbps) = "convert", picture(quality, top)
    stop(replaces, user)
    audio = pick_audio(p["audio"], audio_index, lang)
    at = max(0.0, min(at, max(0.0, p["duration"] - 5)))
    if mode == "copy" and at:
        at = keyframe_before(f["path"], p, at)
    s = Session(user, f, p, mode, height, kbps, audio, at)
    s.device, s.tone = device, tone if tone in TONES else "normal"
    s.surround = bool(caps.get("surround")) and (mode == "copy" or "aac")
    s.dv = mode == "copy" and bool(caps.get("dv") and p["video"].get("dvok"))
    s.burn = burn if mode == "convert" else None
    if mode == "convert":           # the original is never touched by these
        s.kbps, s.look, s.ahead = int(kbps * RATES[enc["rate"]]), enc["look"], round(enc["ahead"] / 4)
        s.why = reason(p, quality, caps, top, burn)
    return admit(s, lambda all_:
                 f"{cfg['most']} video{'s are' if cfg['most'] > 1 else ' is'} already being converted. Try again when one has finished."
                 if mode == "convert" and sum(x.mode == "convert" for x in all_) >= cfg["most"] else None, limit)


def admit(s, full, limit=0):
    """Start a session if there's room. full(sessions) gives the reason when there isn't; limit is the person's own.
    When there isn't room, what this same device was watching before makes way: it has moved on, and its goodbye can be slow to arrive."""
    def no_room(all_):
        if limit and sum(x.user == s.user for x in all_) >= limit:
            return f"You're already watching on {limit} screen{'s' if limit > 1 else ''}, which is your limit. Stop one, wait a minute, and try again."
        if len(all_) >= MAX_SESSIONS:
            return "The server is busy. Try again when someone has finished watching."
        if s.outside and (few := settings.get("anywhere")["most"]) and sum(x.outside for x in all_) >= few:
            return f"{few} {'people are' if few > 1 else 'person is'} already watching away from home, which is the limit. Try again when one has finished."
        return full(all_)
    with _lock:
        left, gone = list(sessions.values()), []
        before = sorted((x for x in left if s.device and x.device == s.device and x.user == s.user), key=lambda x: x.began)
        while why := no_room(left):
            if not before:
                raise Busy(why)
            gone.append(before.pop(0))
            left.remove(gone[-1])
        for x in gone:
            del sessions[x.id]
        sessions[s.id] = s
    for x in gone:
        x.close()
    try:
        s.launch()
    except BaseException:
        with _lock:
            sessions.pop(s.id, None)
        s.close()
        raise
    s.touched, s.ready = time.time(), True
    return s


def get(sid, user):
    s = sessions.get(sid)
    return s if s and s.user == user else None


def stop(sid, user):
    with _lock:
        s = sessions.get(sid)
        if not s or s.user != user:
            return
        del sessions[sid]
    s.close()


def stop_user(user):
    for s in [x for x in list(sessions.values()) if x.user.lower() == user.lower()]:
        stop(s.id, s.user)


def stop_all():
    with _lock:
        all_ = list(sessions.values())
        sessions.clear()
    for s in all_:
        s.close()


def sweep():
    """Left-over folders from a crash or restart."""
    os.makedirs(WORK, exist_ok=True)
    for n in os.listdir(WORK):
        if n not in sessions:
            shutil.rmtree(os.path.join(WORK, n), ignore_errors=True)


def tend_forever(stopped):
    while not stopped.wait(1):
        for s in list(sessions.values()):
            try:
                # a live channel holds one of the provider's few connections, so let go of it sooner
                # a Chromecast that's paused asks for nothing, and the phone that sent it may be asleep, so wait 10 minutes
                if time.time() - s.touched > (IDLE / 2 if s.live and s.ready else IDLE * 10 if s.remote else IDLE):
                    log.info("stopping idle session")
                    stop(s.id, s.user)
                else:
                    s.tend()
            except Exception:
                log.exception("tending a session")


# ---- subtitles ----
CUE = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{3})")
_sub_lock = threading.Lock()
_sub_jobs = set()


def sidecars(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    folder = os.path.dirname(path)
    try:
        names = sorted(n for n in os.listdir(folder) if n.startswith(stem + ".") and n.lower().endswith(".srt"))
    except OSError:
        return []
    return [(n, n[len(stem) + 1:-4].strip(".") or "und") for n in names]


def to_vtt(text, offset):
    """SRT or VTT text to WebVTT, moved back by the session's starting point."""
    out = ["WEBVTT", ""]
    stamp = lambda t: f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{t % 60:06.3f}"
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    i = 0
    while i < len(lines):
        m = CUE.search(lines[i])
        i += 1
        if not m:
            continue
        g = [int(x or 0) for x in m.groups()]
        a = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000 - offset
        b = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000 - offset
        body = []
        while i < len(lines) and lines[i].strip():
            body.append(re.sub(r"\{\\[^}]*\}|<(?!/?[ibu]>)[^>]*>", "", lines[i]).replace("-->", "→"))
            i += 1
        if b > 0 and body:
            out += [f"{stamp(max(0, a))} --> {stamp(b)}", *body, ""]
    return "\n".join(out)


def read_text(path):
    with open(path, "rb") as f:
        raw = f.read(10_000_000)
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


def embedded(f, p, index):
    """Text of a subtitle inside the video, or None while it's being pulled out (the whole file has to be read once)."""
    base = os.path.join(db.DATA, "subs")
    tag = f"{f['id']}-{f['mtime']}-{f['size']}"
    path = os.path.join(base, f"{tag}-{index}.srt")
    if os.path.exists(path):
        return read_text(path)
    with _sub_lock:
        if tag in _sub_jobs:
            return None
        if _sub_jobs:
            raise Busy("Another video's subtitles are being read. Try again in a minute.")
        _sub_jobs.add(tag)

    def job():
        try:
            os.makedirs(base, exist_ok=True)
            a = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", f["path"]]
            tmp = []
            for s in p["subs"]:
                t = os.path.join(base, f"{tag}-{s['index']}.part")
                tmp.append(t)
                a += ["-map", f"0:{s['index']}", "-c:s", "srt", "-f", "srt", t]
            r = subprocess.run(a, capture_output=True, text=True, timeout=900)
            if r.returncode:
                log.warning("subtitles of file %s: %s", f["id"], r.stderr[-300:])
            for t in tmp:              # an empty file still counts as done, so it isn't tried for ever
                if not os.path.exists(t):
                    open(t, "w").close()
                os.replace(t, t[:-5] + ".srt")
        except Exception:
            log.exception("subtitles")
        finally:
            with _sub_lock:
                _sub_jobs.discard(tag)
    threading.Thread(target=job, daemon=True).start()
    return None
