"""Source and guide refreshes, channel de-duplication and automatic guide matching."""
import io
import json
import logging
import os
import re
import tempfile
import time
from pathlib import Path

import httpx

from . import catchup, config, db, matching, skyq
from .redact import redact
from .parsers import m3u, xmltv, xtream

log = logging.getLogger("tellynest.tnlive.catalog")

# tests swap this for an httpx.MockTransport
http_transport = None


def _client():
    return httpx.Client(transport=http_transport, follow_redirects=True,
                        timeout=httpx.Timeout(120, connect=20),
                        headers={"User-Agent": config.USER_AGENT})


def fetch(url):
    """Download url into a temp file under DATA/tmp, or return a local path as-is. Returns (path, is_temp)."""
    if not url.lower().startswith(("http://", "https://")):
        p = Path(url)
        if not p.is_file():
            raise FileNotFoundError(f"file not found: {url}")
        return p, False
    tmpdir = config.DATA / "tmp"
    tmpdir.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=tmpdir, suffix=".dl")
    try:
        with os.fdopen(fd, "wb") as f, _client() as cl, cl.stream("GET", url) as r:
            r.raise_for_status()
            for chunk in r.iter_bytes(1 << 16):
                f.write(chunk)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise
    return Path(name), True


def _number(chno):
    try:
        n = float(chno)
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------- sources

def refresh_source(source_id):
    """Re-read one source. Returns a short summary; errors are stored on the source and re-raised."""
    with db.conn() as c:
        src = c.execute("SELECT * FROM sources WHERE id=?", (source_id,)).fetchone()
    if src is None:
        raise ValueError("no such source")
    if src["kind"] == "manual":
        return "manual sources have nothing to refresh"
    t0 = time.time()
    try:
        info = None
        vod_msg = ""
        if src["kind"] == "m3u":
            path, tmp = fetch(src["url"])
            try:
                with xmltv.open_maybe_gzip(path) as raw:
                    text = io.TextIOWrapper(raw, encoding="utf-8", errors="replace")
                    entries = list(m3u.with_ext_ids(m3u.parse(text)))
            finally:
                if tmp:
                    path.unlink(missing_ok=True)
            entries = [e for e in entries if not m3u.is_vod(e["url"])]      # Tellynest: live channels only, no films or series
        elif src["kind"] == "xtream":
            with _client() as cl:
                info, entries = xtream.live(cl, src["url"], src["username"], src["password"])
        else:
            raise ValueError(f"unknown source kind {src['kind']}")
        ok = group_filter(src["keep_groups"], src["skip_groups"])
        skipped = 0
        if ok is not None:
            before = len(entries)
            entries = [e for e in entries if ok(e.get("group"))]
            skipped = before - len(entries)
            if before and not entries:
                raise ValueError(f"the group filter left none of the {before} channels: check Keep / Skip groups")
        if not entries and not vod_msg:
            raise ValueError("the source returned no channels")
        with db.conn() as c:
            added, removed = store_streams(c, source_id, entries, use_numbers=src["kind"] == "m3u")
            extra = {}
            max_streams = src["max_streams"]
            if info:
                ui = info.get("user_info") or {}
                extra = {k: ui.get(k) for k in ("status", "exp_date", "max_connections", "active_cons")}
                extra["timezone"] = str((info.get("server_info") or {}).get("timezone") or "")   # for catch-up times
                if not max_streams and str(ui.get("max_connections") or "").isdigit():
                    max_streams = int(ui["max_connections"])
            c.execute("UPDATE sources SET last_refresh=?, last_error=NULL, stream_count=?, info=?, max_streams=? WHERE id=?",
                      (int(time.time()), len(entries), json.dumps(extra) if extra else None, max_streams, source_id))
        with db.conn() as c:   # own transaction: the slow part (fuzzy matching) runs before its first write
            mapped = automap(c)
        cu = sum(1 for e in entries if e.get("catchup"))
        msg = (f"{len(entries)} streams ({added} new, {removed} gone)" + (f", {skipped} left out by the group filter" if skipped else "")
               + (f", {cu} with catch-up" if cu else "")
               + f", {mapped} channels matched to guide"
               + (f", {vod_msg}" if vod_msg else "") + f", {time.time() - t0:.1f}s")
        log.info("source %s: %s", src["name"], msg)
        return msg
    except Exception as e:
        msg = redact(f"{type(e).__name__}: {e}" if not str(e) else str(e))[:500]
        with db.conn() as c:
            c.execute("UPDATE sources SET last_error=?, last_refresh=? WHERE id=?", (msg, int(time.time()), source_id))
        log.warning("source %s failed: %s", src["name"], msg)
        raise RuntimeError(msg) from None


def expiry(info):
    """When an Xtream account runs out (epoch seconds), from the account details saved at the last refresh, or None."""
    try:
        v = (json.loads(info) if isinstance(info, str) else (info or {})).get("exp_date")
        return int(v) if v and int(v) > 0 else None
    except (TypeError, ValueError, AttributeError):
        return None


def expired(info, last_refresh=None, now=None):
    """The account has run out: its expiry time has passed AND a refresh after that time still reported it.
    (A renewal only shows up at the next refresh; until then the old date isn't trusted.)"""
    at = expiry(info)
    return bool(at and at <= (now or time.time()) and (last_refresh or 0) > at)


def recheck_due(info, last_refresh, now=None):
    """The saved expiry time has passed but nothing has looked since: refresh now to see if it was renewed."""
    at = expiry(info)
    return bool(at and at <= (now or time.time()) and (last_refresh or 0) <= at)


# ---------------------------------------------------------------- import filter
# Big playlists (tens of thousands of streams) can be cut down to the groups you want. Patterns are plain group names
# with * wildcards, comma separated, case ignored ("UK*, Sports*"); no regular expressions.

FILTER_MAX = 600


def group_patterns(text):
    import fnmatch
    import re
    pats = [p.strip() for p in (text or "")[:FILTER_MAX].split(",") if p.strip()]
    return [re.compile(fnmatch.translate(p.lower())) for p in pats]


def group_filter(keep, skip):
    """A test for group titles, or None when nothing is filtered."""
    k, s = group_patterns(keep), group_patterns(skip)
    if not k and not s:
        return None

    def ok(group):
        g = (group or "").lower()
        if k and not any(p.match(g) for p in k):
            return False
        return not any(p.match(g) for p in s)
    return ok


def filter_losses(c, source_id, keep, skip):
    """Switched-on channels that would lose every stream if this source used the new filter (only their streams
    from this source go; streams from other sources stay)."""
    ok = group_filter(keep, skip)
    if ok is None:
        return []
    gone = {r["id"] for r in c.execute("SELECT id, group_title FROM streams WHERE source_id=?", (source_id,))
            if not ok(r["group_title"])}
    if not gone:
        return []
    out = []
    for ch in c.execute("""SELECT DISTINCT ch.id, ch.name FROM channels ch JOIN channel_streams cs ON cs.channel_id=ch.id
                           JOIN streams s ON s.id=cs.stream_id WHERE ch.enabled=1 AND s.source_id=?""", (source_id,)):
        left = [r[0] for r in c.execute("SELECT stream_id FROM channel_streams WHERE channel_id=?", (ch["id"],))
                if r[0] not in gone]
        if not left:
            out.append(ch["name"])
    return out


def store_streams(c, source_id, entries, use_numbers=False):
    """Upsert a source's streams, drop the ones that vanished, attach new ones to channels."""
    now = time.time_ns()
    existing = {r["ext_id"]: r["id"] for r in c.execute("SELECT ext_id, id FROM streams WHERE source_id=?", (source_id,))}
    updates, new = [], []
    for e in entries:
        hdr = json.dumps(e["headers"]) if e.get("headers") else ""
        cu = (e.get("catchup") or "", e.get("catchup_src") or "", int(e.get("catchup_days") or 0))
        if e["ext_id"] in existing:
            updates.append((e["name"], e["group"], e["tvg_id"], e["logo"], e["url"], hdr, now, *cu, existing[e["ext_id"]]))
        else:
            cur = c.execute(
                """INSERT INTO streams(source_id, ext_id, name, group_title, tvg_id, logo, url, headers, seen, catchup, catchup_src,
                   catchup_days) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (source_id, e["ext_id"], e["name"], e["group"], e["tvg_id"], e["logo"], e["url"], hdr, now, *cu))
            existing[e["ext_id"]] = cur.lastrowid
            new.append((cur.lastrowid, e))
    c.executemany("""UPDATE streams SET name=?, group_title=?, tvg_id=?, logo=?, url=?, headers=?, seen=?, catchup=?, catchup_src=?,
                     catchup_days=? WHERE id=?""", updates)
    removed = c.execute("DELETE FROM streams WHERE source_id=? AND seen<?", (source_id, now)).rowcount
    attach_new(c, new, use_numbers)
    # channels nobody switched on and that lost every stream are just clutter
    c.execute("DELETE FROM channels WHERE enabled=0 AND NOT EXISTS (SELECT 1 FROM channel_streams cs WHERE cs.channel_id=channels.id)")
    return len(new), removed


def attach_new(c, new, use_numbers=False):
    """Give each new stream a channel: the existing one with the same name (and no conflicting tvg-id), or a new one."""
    if not new:
        return
    merge = db_setting(c, "auto_merge", "1") == "1"
    by_key = {}
    if merge:
        for r in c.execute("SELECT id, tvg_id, match_key FROM channels"):
            by_key.setdefault(r["match_key"], []).append((r["id"], matching.id_key(r["tvg_id"])))
    next_prio = {}
    now = int(time.time())
    for stream_id, e in new:
        k = matching.key(e["name"])
        t = matching.id_key(e["tvg_id"])
        cid = None
        if merge:
            for ch_id, ch_tvg in by_key.get(k, []):
                if not t or not ch_tvg or t == ch_tvg:
                    cid = ch_id
                    break
        if cid is None:
            cur = c.execute(
                "INSERT INTO channels(name, match_key, group_title, logo, tvg_id, number, enabled, created) VALUES(?,?,?,?,?,?,0,?)",
                (matching.clean_name(e["name"]), k, e["group"], e["logo"], e["tvg_id"],
                 _number(e.get("chno")) if use_numbers else None, now))
            cid = cur.lastrowid
            by_key.setdefault(k, []).append((cid, t))
            next_prio[cid] = 0
        if cid not in next_prio:
            r = c.execute("SELECT COALESCE(MAX(priority), -1) + 1 AS p FROM channel_streams WHERE channel_id=?", (cid,)).fetchone()
            next_prio[cid] = r["p"]
        c.execute("INSERT OR IGNORE INTO channel_streams(channel_id, stream_id, priority) VALUES(?,?,?)",
                  (cid, stream_id, next_prio[cid]))
        next_prio[cid] += 1


def db_setting(c, key, default):
    r = c.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r["value"] if r else default


def add_manual_stream(name, url, group=""):
    """Single streams typed in by hand live in one 'Manual' source."""
    with db.conn() as c:
        r = c.execute("SELECT id FROM sources WHERE kind='manual'").fetchone()
        sid = r["id"] if r else c.execute(
            "INSERT INTO sources(name, kind, refresh_hours) VALUES('Manual streams','manual',0)").lastrowid
        cur = c.execute("INSERT INTO streams(source_id, ext_id, name, group_title, url, seen) VALUES(?,?,?,?,?,?)",
                        (sid, f"manual-{time.time_ns()}", name, group, url, time.time_ns()))
        attach_new(c, [(cur.lastrowid, {"name": name, "group": group, "tvg_id": "", "logo": "", "url": url})])
        c.execute("UPDATE sources SET stream_count=(SELECT COUNT(*) FROM streams WHERE source_id=?) WHERE id=?", (sid, sid))
        cid = c.execute("SELECT channel_id FROM channel_streams WHERE stream_id=?", (cur.lastrowid,)).fetchone()["channel_id"]
        c.execute("UPDATE channels SET enabled=1 WHERE id=?", (cid,))
        automap(c)
    return cid


# ---------------------------------------------------------------- guide data

def refresh_epg(epg_id):
    with db.conn() as c:
        src = c.execute("SELECT * FROM epg_sources WHERE id=?", (epg_id,)).fetchone()
    if src is None:
        raise ValueError("no such guide source")
    t0 = time.time()
    now = int(t0)
    with db.conn() as c:
        past = catchup.keep_past_days(c) * 86400
    window = (now - max(6 * 3600, past), now + config.EPG_DAYS * 86400)
    try:
        path, tmp = fetch(src["url"])
        chans, progs = {}, 0
        try:
            with db.conn() as c:
                c.execute("DELETE FROM programmes_stage WHERE source_id=?", (epg_id,))
            batch = []

            def flush(batch):
                with db.conn() as c:
                    c.executemany("INSERT INTO programmes_stage VALUES(?,?,?,?,?,?,?,?,?,?)", batch)

            with xmltv.open_maybe_gzip(path) as f:
                for kind, d in xmltv.parse(f, config.EPG_DEFAULT_TZ, window):
                    if kind == "channel":
                        if d["xml_id"]:
                            chans[d["xml_id"]] = d
                    else:
                        batch.append((epg_id, d["xml_id"], d["start"], d["stop"], d["title"], d["sub_title"],
                                      d["descr"], d["category"], d["episode"], d["icon"]))
                        progs += 1
                        if len(batch) >= 5000:
                            flush(batch)
                            batch = []
            if batch:
                flush(batch)
        finally:
            if tmp:
                path.unlink(missing_ok=True)
        if not chans and not progs:
            raise ValueError("the guide file had no channels or programmes")
        with db.conn() as c:
            before = {x: listing(c, epg_id, x, now) for x in linked(c, epg_id)}      # what hand-picked links showed until now
            c.execute("DELETE FROM epg_channels WHERE source_id=?", (epg_id,))
            c.executemany("INSERT OR REPLACE INTO epg_channels(source_id, xml_id, display_name, icon, match_key) VALUES(?,?,?,?,?)",
                          [(epg_id, x, (d["names"] or [x])[0], d["icon"],
                            "\n".join(dict.fromkeys(matching.key(n) for n in (d["names"] or [x])))) for x, d in chans.items()])
            if past:
                # catch-up: shows older than the new file stay (most guide files hold only a day or so of the past)
                first = c.execute("SELECT MIN(start) FROM programmes_stage WHERE source_id=?", (epg_id,)).fetchone()[0] or now
                c.execute("DELETE FROM programmes WHERE source_id=? AND (stop>? OR stop<?)", (epg_id, first, now - past))
            else:
                c.execute("DELETE FROM programmes WHERE source_id=?", (epg_id,))
            c.execute("INSERT INTO programmes SELECT * FROM programmes_stage WHERE source_id=?", (epg_id,))
            c.execute("DELETE FROM programmes_stage WHERE source_id=?", (epg_id,))
            # automatic matches to this guide are redone; hand-picked ones stay
            c.execute("UPDATE channels SET epg_source_id=NULL, epg_xml_id=NULL WHERE epg_source_id=? AND epg_manual=0", (epg_id,))
            c.execute("UPDATE epg_sources SET last_refresh=?, last_error=NULL, channel_count=?, programme_count=? WHERE id=?",
                      (now, len(chans), progs, epg_id))
        with db.conn() as c:
            mapped = automap(c)
            moved, lost = follow_renames(c, epg_id, before, now)
        msg = f"{len(chans)} guide channels, {progs} programmes, {mapped} channels matched, {time.time() - t0:.1f}s"
        log.info("guide %s: %s", src["name"], msg)
        if moved:
            log.info("guide %s: renamed, linked again: %s", src["name"], ", ".join(f"{n} -> {x}" for n, x in moved)[:4000])
        lost = [n for n, x in lost if before.get(x)]          # had listings until this refresh
        if len(lost) >= LOST_MANY:
            log.warning("guide %s: %d channels lost their TV guide (%s). Pick a guide for them in Settings, Live TV, Channels.",
                        src["name"], len(lost), ", ".join(lost[:8]) + ("…" if len(lost) > 8 else ""))
        return msg
    except Exception as e:
        msg = redact(f"{type(e).__name__}: {e}" if not str(e) else str(e))[:500]
        with db.conn() as c:
            c.execute("DELETE FROM programmes_stage WHERE source_id=?", (epg_id,))
            c.execute("UPDATE epg_sources SET last_error=?, last_refresh=? WHERE id=?", (msg, now, epg_id))
        log.warning("guide %s failed: %s", src["name"], msg)
        raise RuntimeError(msg) from None


# A guide supplier can rename every channel overnight. Hand-picked links then point at nothing.
LOST_MANY = 5


def guide_key(name):
    """'UK - BBC ONE', 'SkySp F1 HD' and 'ComedyCentral' -> 'bbcone', 'skysportsf1', 'comedycentral'."""
    s = re.sub(r"(?i)^\s*uk\s+-\s+", "", name or "")
    return matching.key(re.sub(r"^SkySp(?=[A-Z .]|$)", "Sky Sports ", re.sub(r"MainEv(HD)?$", "Main Event", s))).replace(" ", "")


def guide_country(xml_id):
    """The country in a guide id: 'ITV1.HD.uk@es_all' and 'I128.69387.schedulesdirect.org@talk_uk' -> 'uk'."""
    m = re.search(r"@[a-z]+_([a-z]{2})$", (xml_id or "").lower())
    return matching.xml_country(xml_id) or (matching.xml_country("." + m[1]) if m else "")


def linked(c, epg_id):
    return {r[0] for r in c.execute("SELECT DISTINCT epg_xml_id FROM channels WHERE epg_source_id=? AND epg_manual=1 AND epg_xml_id IS NOT NULL", (epg_id,))}


def listing(c, epg_id, xml_id, now):
    """The next day's listings as a set, to compare two guide channels."""
    return {(r[0] // 300, re.sub(r"\W", "", r[1].lower())[:14]) for r in
            c.execute("SELECT start, title FROM programmes WHERE source_id=? AND xml_id=? AND stop>? AND start<?", (epg_id, xml_id, now, now + 86400))}


def follow_renames(c, epg_id, before, now):
    """Links hand-picked channels again when their guide channel has gone from the file: same name, same country, and of those the one
    whose listings agree best with what the channel showed before. Without such a name the old link stays, in case it comes back.
    Returns ([(channel, new id)], [(channel, old id)])."""
    gone = c.execute("""SELECT id, name, epg_xml_id, tvg_id, group_title,
                               (SELECT s.name || char(10) || s.group_title FROM channel_streams cs JOIN streams s ON s.id=cs.stream_id
                                WHERE cs.channel_id=ch.id ORDER BY cs.priority LIMIT 1) AS first_stream
                        FROM channels ch WHERE epg_source_id=? AND epg_manual=1 AND epg_xml_id IS NOT NULL
                        AND NOT EXISTS(SELECT 1 FROM epg_channels e WHERE e.source_id=ch.epg_source_id AND e.xml_id=ch.epg_xml_id)""", (epg_id,)).fetchall()
    if not gone:
        return [], []
    full = {r[0]: r[1] for r in c.execute("SELECT xml_id, COUNT(*) FROM programmes WHERE source_id=? AND stop>? GROUP BY xml_id", (epg_id, now))}
    names = {}
    for r in c.execute("SELECT xml_id, display_name FROM epg_channels WHERE source_id=?", (epg_id,)):
        if r["xml_id"] in full:
            names.setdefault(guide_key(r["display_name"]), []).append(r["xml_id"])
    moved, lost = [], []
    for ch in gone:
        old = before.get(ch["epg_xml_id"]) or set()
        own = matching.country(*(ch["first_stream"] or "").split("\n"), ch["group_title"]) or matching.xml_country(ch["tvg_id"])
        cc = own or guide_country(ch["epg_xml_id"])         # the channel's own country; the old guide's only when that isn't known
        same = [x for x in names.get(guide_key(ch["name"]), []) if cc and guide_country(x) == cc]
        if not same:
            lost.append((ch["name"], ch["epg_xml_id"]))
            continue
        best = max(same, key=lambda x: (len(old & listing(c, epg_id, x, now)), full[x], x))
        c.execute("UPDATE channels SET epg_xml_id=? WHERE id=?", (best, ch["id"]))
        moved.append((ch["name"], best))
    return moved, lost


def _agree(names, keys):
    """One of a channel's names is one of the guide entry's"""
    if set(names) & set(keys) or {matching.tight(n) for n in names} & {matching.tight(k) for k in keys}:
        return True
    return bool({skyq.key(n) for n in names} & {skyq.key(skyq.full_name("0", k)) for k in keys})


def _names(ch):
    """The provider's name for a channel, and the one people see"""
    return [k for k in dict.fromkeys((ch["match_key"], matching.key(ch["name"]))) if k]


_PLAIN = {"tv", "channel", "network", "the", "us", "uk", "east", "west", "north", "south", "and", "plus", "live", "event", "scheduled", "sport", "sports", "news", "movies"}


def _akin(names, keys):
    """They share a telling word: 'US ESPN 2 (A)' and 'ESPN2 (Alternate)' can be the same channel, ITVBE and 4seven can't"""
    def hit(a, b):
        return any(w in b.split() or len(w) > 2 and w in matching.tight(b) for w in a.split() if len(w) > 1 and not w.isdigit() and w not in _PLAIN)
    return _agree(names, keys) or any(hit(a, b) or hit(b, a) for a in names for b in keys)


def _overused(c):
    """Guide ids a provider has put on three or more differently named channels: those say nothing about what the channel is"""
    seen = {}
    for r in c.execute("SELECT tvg_id, match_key FROM channels WHERE tvg_id<>''"):
        seen.setdefault(matching.id_key(r["tvg_id"]), set()).add(matching.tight(r["match_key"]))
    return {k for k, v in seen.items() if len(v) >= 3}


def _let_go(c, overused):
    """0.76: matches made before that can't be right: another region's guide, or one that came from an overused id. Never one picked by hand."""
    wrong = []
    for ch in c.execute("""SELECT ch.id, ch.name, ch.match_key, ch.tvg_id, ch.epg_xml_id, e.match_key AS keys FROM channels ch
                           JOIN epg_channels e ON e.source_id=ch.epg_source_id AND e.xml_id=ch.epg_xml_id WHERE ch.epg_manual=0"""):
        names, keys = _names(ch), [k for k in ch["keys"].split("\n") if k]
        if not names or not keys or _agree(names, keys):
            continue
        called = names[-1]
        by_id = matching.id_key(ch["tvg_id"]) == matching.id_key(ch["epg_xml_id"])
        if marks_differ(called, keys, both=by_id) or by_id and matching.id_key(ch["tvg_id"]) in overused and not _akin(names, keys):
            wrong.append((ch["id"],))
    c.executemany("UPDATE channels SET epg_source_id=NULL, epg_xml_id=NULL WHERE id=?", wrong)
    return len(wrong)


def marks_differ(name, keys, both=False):
    """The name is for another region than every one of the guide's names. both: only when each side names a region (the provider's own id says the rest)"""
    return all(matching.elsewhere(name, k, both) for k in keys)


def _home_first(c):
    """A switched-on channel made of several countries' streams plays the home country's first: 'Discovery' can be Canada's, Poland's and the UK's.
    Home is where most switched-on channels' first streams are from; with no clear answer nothing moves. Returns the channels put in order."""
    chans = {}
    for r in c.execute("""SELECT cs.channel_id AS ch, cs.stream_id AS id, s.name, s.group_title FROM channels x JOIN channel_streams cs ON cs.channel_id=x.id
                          JOIN streams s ON s.id=cs.stream_id WHERE x.enabled=1 ORDER BY cs.channel_id, cs.priority, s.id"""):
        chans.setdefault(r["ch"], []).append((r["id"], matching.country(r["name"], r["group_title"])))
    firsts = [l[0][1] for l in chans.values()]
    home = max(set(firsts) - {""}, key=firsts.count, default="")
    if not home or firsts.count(home) < 5 or firsts.count(home) * 2 <= len(firsts):
        return []
    moved = [i for i, l in chans.items() if l[0][1] not in (home, "") and any(cc == home for _, cc in l)]
    for i in moved:
        order = sorted(chans[i], key=lambda x: x[1] != home)            # otherwise in the order they were
        c.executemany("UPDATE channel_streams SET priority=? WHERE channel_id=? AND stream_id=?", [(n, i, sid) for n, (sid, _) in enumerate(order)])
    return moved


def automap(c, fuzzy=True):
    """Match channels that have no guide yet: tvg-id first, then exact name, then (switched-on channels only) Sky's short names and a close name.
    Name matches prefer guide entries for the channel's own country (from its stream's name or group)."""
    moved = _home_first(c)
    by_id, by_key, rows = {}, {}, []
    for r in c.execute("""SELECT e.source_id, e.xml_id, e.icon, e.match_key, e.display_name FROM epg_channels e
                          JOIN epg_sources s ON s.id=e.source_id WHERE s.enabled=1 ORDER BY e.source_id"""):
        rows.append(r)
        by_id.setdefault(matching.id_key(r["xml_id"]), r)
        for k in r["match_key"].split("\n"):
            if k:
                lst = by_key.setdefault(k, [])
                if not lst or lst[-1] is not r:
                    lst.append(r)
    if not by_id:
        return 0
    overused = _overused(c)
    _let_go(c, overused)
    c.executemany("UPDATE channels SET epg_source_id=NULL, epg_xml_id=NULL WHERE id=? AND epg_manual=0", [(i,) for i in moved])      # it had the other country's guide
    by_tight = {}
    for k, l in by_key.items():
        by_tight.setdefault(matching.tight(k), []).extend(l)
    fz, by_sky = matching.Fuzzy(by_key) if fuzzy else None, None
    hits = []
    for ch in c.execute("""SELECT ch.id, ch.name, ch.tvg_id, ch.match_key, ch.enabled, ch.group_title,
                                  (SELECT s.name || char(10) || s.group_title FROM channel_streams cs JOIN streams s ON s.id=cs.stream_id
                                   WHERE cs.channel_id=ch.id ORDER BY cs.priority LIMIT 1) AS first_stream
                           FROM channels ch WHERE ch.epg_manual=0 AND ch.epg_xml_id IS NULL""").fetchall():
        sname, _, sgroup = (ch["first_stream"] or "").partition("\n")
        names, tid = _names(ch), matching.id_key(ch["tvg_id"])
        tvg_cc = matching.xml_country(ch["tvg_id"])

        def strange(hit, name):             # the shown name alone never brings in another country's guide
            if hit is None or not cc or name == ch["match_key"]:
                return False
            theirs = matching.xml_country(hit["xml_id"]) or matching.xml_country("x." + hit["xml_id"].rsplit("_", 1)[-1])       # "...@talk_uk"
            return theirs != cc

        cc = matching.country(sname, sgroup, ch["group_title"]) or tvg_cc
        # a merged channel can carry another country's tvg-id ('Sky.Atlantic.HD.de' on a UK channel): don't follow it
        hit = by_id.get(tid) if tid and not (tvg_cc and cc != tvg_cc) else None
        if hit is not None:
            keys = [k for k in hit["match_key"].split("\n") if k]
            if keys and not _agree(names, keys) and (tid in overused and not _akin(names, keys) or marks_differ(names[-1] if names else "", keys, both=True)):
                hit = None
        for name in names if hit is None else ():
            hit = matching.pick_for_country(by_key.get(name), cc, exact=name == ch["match_key"])
            if hit is None:                  # the same name with its spaces in other places
                near = by_tight.get(matching.tight(name)) or []
                if cc or len({matching.xml_country(r["xml_id"]) for r in near}) == 1:      # no guessing between countries
                    hit = matching.pick_for_country(near, cc, exact=False)
            if strange(hit, name):
                hit = None
            if hit is not None:
                break
        if hit is None and fuzzy and ch["enabled"]:
            if cc == "uk":                    # Sky's guide names are cut short: "Nat Geo HD", "BBC One EMidHD"
                if by_sky is None:
                    by_sky = {}
                    for r in rows:
                        if matching.xml_country(r["xml_id"]) in ("uk", ""):
                            by_sky.setdefault(skyq.key(skyq.full_name("0", r["display_name"])), []).append(r)
                hit = next((x for x in (matching.pick_for_country(by_sky.get(skyq.key(n)), cc, exact=False) for n in dict.fromkeys((ch["name"], *names)) if skyq.key(n)) if x is not None), None)
            for name in names if hit is None else ():
                k = fz.match(name, called=names[-1])
                hit = matching.pick_for_country(by_key.get(k), cc, exact=False) if k else None
                if strange(hit, name):
                    hit = None
                if hit is not None:
                    break
        if hit is not None:
            hits.append((hit["source_id"], hit["xml_id"], hit["icon"], ch["id"]))
    c.executemany("UPDATE channels SET epg_source_id=?, epg_xml_id=?, logo=CASE WHEN logo='' THEN ? ELSE logo END WHERE id=?", hits)
    return len(hits)


def due_jobs():
    """(kind, id) for every enabled source/guide whose refresh interval has passed."""
    now = int(time.time())
    out = []
    with db.conn() as c:
        for kind, table, extra in (("source", "sources", "AND kind!='manual'"), ("epg", "epg_sources", "")):
            info = ", info" if kind == "source" else ", NULL AS info"
            for r in c.execute(f"SELECT id, last_refresh, refresh_hours, last_error{info} FROM {table} WHERE enabled=1 AND refresh_hours>0 {extra}"):
                # a failed refresh is retried after an hour rather than waiting a whole interval
                every = min(3600, r["refresh_hours"] * 3600) if r["last_error"] else r["refresh_hours"] * 3600
                if not r["last_refresh"] or now - r["last_refresh"] >= every or recheck_due(r["info"], r["last_refresh"], now):
                    out.append((kind, r["id"]))
    return out
