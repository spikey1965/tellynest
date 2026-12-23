"""0.64: what an event channel's stream name says. Providers put the event in the name, with its time if you're lucky:

  (UK) (Dazn 040) | Basketball Champions League | Legia Warszawa vs. Strasbourg (2026 12 23 17:00:00)
  UFC event 01 : CAGE FURY FC 163 start:2026 12 20 02:55:00 stop:2026 12 20 08:00:00
  Sky Box Office 1: FHD Eubank Jr vs Benn
  EFL14ⓧ| Burton Albion 15:00 Sheffield Wednesday (L1) 26/12
"""
import re
from datetime import datetime
from zoneinfo import ZoneInfo

UK = ZoneInfo("Europe/London")
ET = ZoneInfo("America/New_York")
LONG = 4 * 3600                     # how long an event is listed for when the name gives no end
SPAN = re.compile(r"\s*start:\s*(20\d\d \d\d \d\d \d\d:\d\d)(?::\d\d)?(?:\s*stop:\s*(20\d\d \d\d \d\d \d\d:\d\d)(?::\d\d)?)?\s*$")
AT = re.compile(r"\s*\((20\d\d \d\d \d\d \d\d:\d\d)(?::\d\d)?\)\s*$")
SLOT = re.compile(r"^\s*(?:\(([A-Z]{2,3})\)\s*)?\([^()|]*\d\)\s*(?:\||$)\s*")        # "(UK) (Dazn 040) | "
QUALITY = re.compile(r"(?i)^(?:(?:hevc|h265|fhd|uhd|hd|sd|4k)\b[\s:|-]*)+(?=\S)")
NUMBERED = re.compile(r"(?i)^[a-z][a-z ]{1,20} event \d{1,3}\s*[:|]\s*(?=\S)")         # "UFC event 01 : "
GAME = re.compile(r"^(?:[A-Z]{2,6} ?\d{1,3}[^|\w]{0,3}\|\s*)?(\S.*?) (\d{1,2}):(\d\d) (\S.*?)(?: \(([A-Z0-9]{1,4})\))? (\d{1,2})/(\d{1,2})$")      # UK time, day/month
LEAGUES = {"PL": "Premier League", "CH": "Championship", "L1": "League One", "L2": "League Two"}
ENDED = re.compile(r" \(ended \d{1,2} [A-Z][a-z]{2}\)$")


def _secs(text, zone):
    try:
        return int(datetime.strptime(text, "%Y %m %d %H:%M").replace(tzinfo=zone).timestamp())
    except ValueError:
        return None


def near(now, zone, month, day, hour, minute):
    """A date with no year: the one nearest to now, so 2 January read on 30 December is three days away. None when there's no such date."""
    out = []
    for y in range(datetime.fromtimestamp(now, zone).year - 1, datetime.fromtimestamp(now, zone).year + 2):
        try:
            out.append(int(datetime(y, month, day, hour, minute, tzinfo=zone).timestamp()))
        except ValueError:
            pass
    return min(out, key=lambda t: abs(t - now), default=None)


def game(name, now):
    """('Burton Albion v Sheffield Wednesday', 'League One', when it starts) from a name with the time between the two sides, or None"""
    m = GAME.match((name or "").strip())
    at = near(now, UK, int(m[7]), int(m[6]), int(m[2]), int(m[3])) if m else None
    return (f"{m[1]} v {m[4]}", LEAGUES.get(m[5], ""), at) if at else None


def read(name, channel, now):
    """{title, sub, start, stop}, or None when the name holds no event. start and stop are None when it gives no time.
    channel: the channel's own name. An event that has finished says so in its title and has no times."""
    name = (name or "").strip()
    slot = SLOT.match(name)
    zone = ET if (slot and slot[1] in ("US", "CA")) or re.match(r"(?i)f1 ?tv", channel or "") else UK      # F1 TV's names are in Eastern time
    start = stop = None
    if m := SPAN.search(name):
        start, stop = _secs(m[1], zone), _secs(m[2], zone) if m[2] else None
        name = name[:m.start()]
    elif m := AT.search(name):
        start, name = _secs(m[1], zone), name[:m.start()]
    sub = ""
    if g := game(name, now):
        name, sub, start = g
    if slot:
        parts = [p.strip() for p in name[slot.end():].split(" | ") if p.strip()] if slot.end() <= len(name) else []
        if not parts:
            return None
        name, sub = parts[-1], " · ".join(parts[:-1])
    if m := re.match(r"^([^|]{2,30}?)\s*\|\s*(?=\S)", name):                          # "DAZN UK | Boxing TV" on DAZN Boxing TV
        if (channel or "").lower().split()[:1] == m[1].lower().split()[:1]:
            name = name[m.end():]
    name = NUMBERED.sub("", QUALITY.sub("", name.strip(" :|-\u2013"))).strip(" :|-\u2013")
    if not name:
        return None
    if start:
        if not stop or stop <= start:
            stop = start + LONG
        if stop <= now:
            day = datetime.fromtimestamp(start, UK)
            return {"title": f"{name} (ended {day.day} {day:%b})", "sub": sub, "start": None, "stop": None}
    return {"title": name, "sub": sub, "start": start, "stop": stop if start else None}
