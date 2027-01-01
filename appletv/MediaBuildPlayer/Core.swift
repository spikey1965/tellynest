// Talking to the player on the NAS. No screens in here, so it can also be tested on Linux.
import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif
import Observation

struct Library: Decodable, Sendable {
    var titles: [Title]
    var `continue`: [Resume]
    var soon: [Soon]
    var user: String
    var live: Bool
    var record: Bool
    var watchlist: [Int]?               // missing from an older player
    var watchlistMore: [Pick]?          // saved from Discover, not in the library yet
    var languages: Languages?
    var languageChoices: [[String]]?
    struct Menu: Decodable, Sendable { let order: [String]; let hidden: [String]; var sound: String? = nil }
    var menu: Menu?                     // this person's own side menu order
    struct OwnList: Decodable, Identifiable, Hashable, Sendable { let id: Int; let name: String; let items: [Int] }
    var lists: [OwnList]?               // this person's own lists (server 0.43)
    var recs: Bool?                     // recordings can be watched, even with no live TV (server 0.61)
    var role: String?                   // "admin" sees every channel in Sports search (server 0.56)
    var sets: [String]?                 // box sets with a picture of their own (server 0.73)
    func boxset(_ name: String) -> String? {
        guard sets?.contains(name) == true, let n = name.addingPercentEncoding(withAllowedCharacters: .alphanumerics) else { return nil }
        return "/api/boxset?name=" + n
    }
    var most: Int?                      // the best quality this person may have; 0 is no limit
    var never: Bool?                    // the server may not convert anything
    /// What the player's Quality list offers. The website leaves out the same ones.
    func qualities(live: Bool) -> [(String, String)] {
        let top = most ?? 0
        var l = [("auto", "Automatic")]
        if !live { l.append(("best", "Best picture")) }
        if !live, never == true { return l }
        for size in [1080, 720, 480] where top == 0 || size <= top { l.append((String(size), "\(size)p")) }
        return l
    }
    static let empty = Library(titles: [], continue: [], soon: [], user: "", live: false, record: false)
}

/// What films and shows start with, for this person.
struct Languages: Decodable, Hashable, Sendable {
    var audio: String
    var subs: String
    var sublang: String
}

/// Something on the watchlist. It may still be coming soon.
enum Saved: Identifiable, Hashable, Sendable {
    case title(Title), soon(Soon)
    var id: Int {
        switch self {
        case .title(let t): t.id
        case .soon(let s): s.id
        }
    }
}

/// Not in the library yet: only a trailer.
struct Soon: Decodable, Identifiable, Hashable, Sendable {
    let id: Int
    let kind: String
    let title: String
    let year: Int?
    let overview: String
    let genres: [String]
    let cert: String
    let runtime: Int?
    let cinema: String?
    let home: String?
    let file: Int

    /// What's known about the release, soonest first. Dates look like 2026-12-20, so they can be compared as text.
    func when(today: String = day(Date())) -> [String] {
        func nice(_ d: String) -> String { d == today ? "today" : shortDate(d, year: d.prefix(4) != today.prefix(4)) }
        if kind == "show" { return home.map { [($0 >= today ? "Starts " : "Started ") + nice($0)] } ?? [] }
        let atHome = home.map { $0 >= today ? "At home " + nice($0) : "Out now" }
        let inCinema = cinema.flatMap { $0 > today ? "In cinemas " + nice($0) : atHome == "Out now" ? nil : "In cinemas now" }
        return ((cinema ?? "") > today ? [inCinema, atHome] : [atHome, inCinema]).compactMap { $0 }
    }
    var facts: String { factLine(year, kind == "film" ? runtime : nil, cert, nil, genres) }
    var asDetail: Detail {
        Detail(id: id, kind: "film", title: title, year: year, overview: overview, rating: nil, cert: cert, runtime: runtime, genres: genres, directors: [],
               items: [], cast: [], extras: [], similar: [], reviews: [], latest: [])
    }
}

struct Programme: Decodable, Hashable, Sendable {
    let start: Double
    let stop: Double
    let title: String
    let descr: String
    let rec: Bool
    var startDate: Date { Date(timeIntervalSince1970: start) }
    func done(_ now: Double) -> Double { stop > start ? min(1, max(0, (now - start) / (stop - start))) : 0 }
}

struct Channel: Decodable, Identifiable, Hashable, Sendable {
    let id: Int
    let num: String
    let name: String
    let group: String
    let logo: String
    var fav: Bool
    let now: Programme?
    let next: Programme?
    var sport: Bool?                    // a sports channel, for "Sports only" (server 0.61)
    var seen: Double?                   // when this person last had it on for a couple of minutes; 0 is never (server 0.76)
}

struct Recording: Decodable, Identifiable, Hashable, Sendable {
    let id: Int
    let username: String
    let chname: String
    let title: String
    let sub: String
    let descr: String
    let start: Double
    let stop: Double
    let status: String
    let error: String
    let size: Double
    let dur: Double
    let pos: Double
    let seen: Bool
    var sport: Bool?                    // server 0.55: sport recordings go after a while, unless kept
    var kept: Bool?
    var deletes: Double?
    var removePath: String { "/api/recordings/\(id)/remove" }
    /// The player treats it like a film. The server knows recordings by a minus number, so the two never mix.
    var file: MediaFile { MediaFile(id: -id, label: "", uhd: 0) }
    var asDetail: Detail {
        Detail(id: 0, kind: "recording", title: title, year: nil, overview: descr, rating: nil, cert: "", runtime: nil, genres: [], directors: [],
               items: [], cast: [], extras: [], similar: [], reviews: [], latest: [])
    }
}

/// "Deletes in 3 days", once a week or less is left. nil when it isn't going.
func goesIn(_ at: Double?, now: Double = Date().timeIntervalSince1970) -> String? {
    guard let at else { return nil }
    let d = Int(((at - now) / 86400).rounded(.up))
    return d > 7 ? nil : d <= 0 ? "Deletes today" : d == 1 ? "Deletes tomorrow" : "Deletes in \(d) days"
}

// ---------- server 0.51-0.56: live sport from the TV guide, and searching every channel ----------
struct SportChannel: Decodable, Hashable, Sendable {
    let id: Int
    let name: String
    let logo: String?
    let start: Double?
    let stop: Double?
    let rec: Bool?
}

/// One of a game's two teams. No logo: badge is empty. (server 0.76)
struct SportSide: Decodable, Hashable, Sendable {
    let name: String
    let badge: String
}

struct SportEvent: Decodable, Hashable, Identifiable, Sendable {
    let name: String
    let sub: String?
    let kind: String
    let start: Double
    let stop: Double
    let channels: [SportChannel]
    let fight: Bool?
    let live: Bool?
    let pic: String?
    let logo: String?
    var mine: [String]?                 // the leagues this person follows that it belongs to (server 0.57)
    var sides: [SportSide]?             // both teams' logos (server 0.76)
    var id: String { "\(name)|\(Int(start))|\(channels.first?.id ?? 0)" }
    var picture: String { pic ?? logo ?? channels.first?.logo ?? "" }
    var booked: Bool { channels.contains { $0.rec ?? false } }
}

struct SportRecorded: Decodable, Hashable, Identifiable, Sendable {
    let id: Int
    let name: String
    let kind: String
    let chname: String
    let start: Double
    let stop: Double
    let sport: Bool?
    let kept: Bool?
    let deletes: Double?
    let mine: Bool?
}

struct SportFeed: Decodable, Sendable {
    let events: [SportEvent]
    let recorded: [SportRecorded]
    var following: [SportFollow]?       // server 0.57: chosen on the website
    var off: [String]?                  // sports this person doesn't want to see
    var folder: SportFolder?            // server 0.59
    /// Only what this person follows. Following nothing: every sport they haven't switched off.
    var wanted: [SportEvent] {
        if let f = following, !f.isEmpty { return events.filter { !($0.mine ?? []).isEmpty } }
        let no = Set(off ?? [])
        return events.filter { !no.contains($0.kind) }
    }
}

// ---------- server 0.57-0.61: my sports, the sports calendar, where to watch ----------
struct SportFollow: Decodable, Hashable, Sendable {
    let name: String
    let teams: [String]
    var said: String { teams.isEmpty ? name : teams.count > 2 ? "\(name) (\(teams.count) teams)" : teams.joined(separator: " and ") }
}

struct SportFolder: Decodable, Hashable, Sendable {
    let used: Double
    let booked: Double
    let limit: Double                   // 0 = no limit
    let hours: Double?
    var items: [Kept]?
    /// What's in the folder. Unlike "recorded", it has everything, also what didn't come from a sports channel
    struct Kept: Decodable, Hashable, Identifiable, Sendable {
        let id: Int
        let title: String
        let sub: String
        let chname: String
        let start: Double
        let dur: Double
        let status: String
        var pic: String?                // a picture of their own choosing (server 0.76)
        var shown: Bool { status == "done" && !(pic ?? "").isEmpty }
    }
    var full: Double { limit > 0 ? min(1, used / limit) : 0 }
    var said: String {
        var l = [limit > 0 ? size(used) + " of " + size(limit) + " used" : size(used) + " used"]
        if let hours { l.append(hours < 1 ? "nearly full" : "room for about \(Int(hours)) more hours") }
        return l.joined(separator: "  ·  ")
    }
}

struct SportGame: Decodable, Hashable, Identifiable, Sendable {
    let name: String
    let start: Double
    let stop: Double                    // 0 until it's in the TV guide
    let timed: Bool                     // false: the day is known, the time isn't
    let league: String
    let fight: Bool
    let channels: [SportChannel]
    var badge: String?                  // the league's logo
    var sides: [SportSide]?             // both teams' logos (server 0.76)
    var id: String { "\(name)|\(Int(start))" }
    var booked: Bool { channels.contains { $0.rec ?? false } }
    func soon(_ now: Double) -> Bool { timed && start - 900 <= now && (stop > 0 ? stop : start + 3 * 3600) > now }
}

struct SportCalendar: Decodable, Sendable {
    let games: [SportGame]
    let following: [SportFollow]
    let looking: [String]
    var nokey: Bool?
    var days: [(String, [SportGame])] {
        var out: [(String, [SportGame])] = []
        for g in games.sorted(by: { $0.start < $1.start }) {
            let d = friendlyDay(g.start)
            if out.last?.0 == d { out[out.count - 1].1.append(g) } else { out.append((d, [g])) }
        }
        return out
    }
}

struct WhereList: Decodable, Sendable { let channels: [FoundChannel] }

/// Is a picture coming from a channel? "ok", "bad", or "busy" (not tested: the connections are needed)
struct ChannelCheck: Decodable, Hashable, Sendable {
    let state: String
    var height: Int?
    var said: String { state == "ok" ? "✓ Works" + (height.map { $0 >= 2000 ? ", 4K" : ", \($0)p" } ?? "") : state == "bad" ? "✗ No picture" : state == "wait" ? "Testing…" : "Not tested" }
    /// Working ones first, the dead ones last
    static func rank(_ c: ChannelCheck?) -> Int { c?.state == "ok" ? 0 : c?.state == "bad" ? 2 : 1 }
}

/// The channels in the order to try them: working, best picture first, then untested, then dead
func inOrder(_ l: [FoundChannel], _ tests: [Int: ChannelCheck]) -> [FoundChannel] {
    l.enumerated().sorted { a, b in
        let x = tests[a.element.id], y = tests[b.element.id], p = ChannelCheck.rank(x), q = ChannelCheck.rank(y)
        if p != q { return p < q }
        if p == 0, (x?.height ?? 0) != (y?.height ?? 0) { return (x?.height ?? 0) > (y?.height ?? 0) }
        return a.offset < b.offset
    }.map(\.element)
}

struct FoundChannel: Decodable, Hashable, Identifiable, Sendable {
    let id: Int
    let name: String
    let country: String
    let quality: String
    let mine: Bool
    let guide: Bool
    let logo: String
    let start: Double?
    let stop: Double?
    var rec: Bool?
    var tags: [String] { [country, quality, guide ? "" : "event channel", mine ? "" : "switched off"].filter { !$0.isEmpty } }
}

struct FoundEvent: Decodable, Hashable, Identifiable, Sendable {
    let name: String
    let sub: String
    let start: Double?
    let stop: Double?
    let from: String
    var channels: [FoundChannel]
    var id: String { "\(name)|\(Int(start ?? 0))|\(channels.first?.id ?? 0)" }
}

struct FoundList: Decodable, Sendable {
    let events: [FoundEvent]
    let all: Bool
    let more: Bool
}

/// A channel picked on the Sports page, in the shape Live TV plays. It may not be in this person's list (an admin's search).
func sportChannel(id: Int, name: String, logo: String?, title: String, start: Double?, stop: Double?, booked: Bool) -> Channel {
    let now = Date().timeIntervalSince1970
    let p = start.flatMap { s in stop.map { Programme(start: s, stop: $0, title: title, descr: "", rec: booked) } }
    return Channel(id: id, num: "", name: name, group: "", logo: logo ?? "", fav: false, now: p.flatMap { $0.start <= now ? $0 : nil }, next: p.flatMap { $0.start > now ? $0 : nil })
}

// ---------- server 0.49: what's downloading, and the bell ----------
struct Badge: Decodable, Hashable, Sendable {
    let state: String
    let pct: Double
    let said: String
    let short: String
}
struct Downloads: Decodable, Sendable { let byId: [String: Badge] }
struct Notice: Decodable, Identifiable, Hashable, Sendable { let id: Int; let titleId: Int?; let text: String; let at: Double; let seen: Bool }
struct Notices: Decodable, Sendable { let items: [Notice]; let unread: Int }

// ---------- server 0.52: screen time for profiles ----------
struct ScreenState: Decodable, Sendable { let limited: Bool; let left: Int?; let reason: String? }

/// "Report an issue" (server 0.50): what can be said about a film or episode
let problemReasons: [(key: String, name: String)] = [("noplay", "Won't play"), ("language", "Wrong language"), ("sync", "Sound out of sync"), ("picture", "Bad picture"),
                                                     ("wrong", "Wrong film or episode"), ("subs", "Subtitles wrong or missing"), ("other", "Something else")]

struct RecordingList: Decodable, Sendable {
    struct Rule: Decodable, Identifiable, Sendable { let id: Int; let title: String; let chname: String }
    let items: [Recording]
    let rules: [Rule]
    let free: Double
    func with(_ status: String) -> [Recording] { items.filter { $0.status == status } }
}

func size(_ b: Double) -> String { b >= 1e12 ? String(format: "%.1f TB", b / 1e12) : b >= 1e9 ? String(format: "%.1f GB", b / 1e9) : "\(Int(b / 1e6)) MB" }
func friendlyDay(_ t: Double, now: Date = Date()) -> String {
    let d = Date(timeIntervalSince1970: t)
    for (n, word) in [(0, "Today"), (86400, "Tomorrow"), (-86400, "Yesterday")] where day(d) == day(now.addingTimeInterval(Double(n))) { return word }
    return formatter("EEE d MMM").string(from: d)
}

/// Every channel's programmes for a few hours.
struct GuideGrid: Decodable, Sendable {
    let start: Double
    let rows: [String: [Programme]]

    struct Block: Identifiable, Sendable {
        let id: Double              // when it begins on screen
        let programme: Programme?   // nothing: a gap in the guide
        let share: Double           // of the width
    }
    /// One channel's row, cut to fit the screen and with any gaps filled.
    static func blocks(_ list: [Programme], from: Double, to: Double) -> [Block] {
        var out: [Block] = [], at = from
        func add(_ p: Programme?, _ end: Double) { out.append(Block(id: at, programme: p, share: (end - at) / (to - from))); at = end }
        for p in list.sorted(by: { $0.start < $1.start }) {
            let a = max(p.start, at), b = min(p.stop, to)
            if b <= a { continue }
            if a > at { add(nil, a) }
            add(p, b)
        }
        if at < to { add(nil, to) }
        return out
    }
}

struct PersonPage: Decodable, Sendable {
    struct Part: Decodable, Sendable { let id: Int; let role: String }
    let name: String
    let photo: String
    let titles: [Part]
}

func factLine(_ year: Int?, _ runtime: Int?, _ cert: String, _ rating: Double?, _ genres: [String]) -> String {
    var l: [String] = []
    if let year { l.append(String(year)) }
    if let runtime, runtime > 0 { l.append("\(runtime) min") }
    if !cert.isEmpty { l.append(cert) }
    if let rating, rating > 0 { l.append("★ " + String(format: "%.1f", rating)) }
    if !genres.isEmpty { l.append(genres.prefix(3).joined(separator: ", ")) }
    return l.joined(separator: "  ·  ")
}
private func formatter(_ f: String) -> DateFormatter { let d = DateFormatter(); d.locale = Locale(identifier: "en_GB"); d.dateFormat = f; return d }
func day(_ d: Date) -> String { formatter("yyyy-MM-dd").string(from: d) }
/// "today at 21:00", "tomorrow", "Fri 9 Jan", from 2026-12-21 or 2026-12-21 21:00:00Z
func niceWhen(_ s: String) -> String {
    let iso = ISO8601DateFormatter()
    let full = s.count > 10 ? iso.date(from: s.replacingOccurrences(of: " ", with: "T").replacingOccurrences(of: "ZZ", with: "Z")) : nil
    guard let d = full ?? formatter("yyyy-MM-dd").date(from: String(s.prefix(10))) else { return s }
    let cal = Calendar.current, days = cal.dateComponents([.day], from: cal.startOfDay(for: Date()), to: cal.startOfDay(for: d)).day ?? 99
    let time = full != nil ? " at " + formatter("HH:mm").string(from: d) : ""
    return (days == 0 ? "today" : days == 1 ? "tomorrow" : formatter("EEE d MMM").string(from: d)) + time
}

func shortDate(_ s: String, year: Bool) -> String { formatter("yyyy-MM-dd").date(from: s).map { formatter(year ? "d MMM yyyy" : "d MMM").string(from: $0) } ?? s }
/// "in 2 h 10 min", for anything in the coming day; otherwise nothing
func inTime(_ start: Double, _ now: Double) -> String {
    let left = start - now
    guard left > 0, left < 86400 else { return "" }
    let m = Int((left / 60).rounded(.up))
    return m < 60 ? "in \(m) min" : "in \(m / 60) h" + (m % 60 > 0 ? " \(m % 60) min" : "")
}
func hourMinute(_ t: Double) -> String { formatter("HH:mm").string(from: Date(timeIntervalSince1970: t)) }

/// The same shelves as the website, worked out the same way.
struct Picks {
    let titles: [Title]
    let kind: String
    var today = Int(Date().timeIntervalSince1970 / 86400)
    var all: [Title] { titles.filter { $0.kind == kind && ($0.sport ?? 0) == 0 } }
    var newest: [Title] { Array(all.sorted { $0.added > $1.added }.prefix(20)) }
    var latest: [Title] { Array(all.filter { $0.year != nil }.sorted { ($0.year ?? 0, $0.added) > ($1.year ?? 0, $1.added) }.prefix(20)) }
    var rated: [Title] { Array(mix(all.filter { !$0.watched && ($0.rating ?? 0) >= (kind == "film" ? 7.5 : 8) }, \.id).prefix(20)) }
    /// A different order each day.
    func mix<T>(_ l: [T], _ id: (T) -> Int) -> [T] { l.map { ((id($0) * 9301 + today * 49297) % 233280, $0) }.sorted { $0.0 < $1.0 }.map(\.1) }
    var genres: [(name: String, titles: [Title])] { group { $0.genres } }
    /// Film series, or the channel a show comes from.
    var collections: [(name: String, titles: [Title])] {
        group { $0.collection.map { [$0] } ?? [] }.filter { $0.titles.count > 1 }.map { ($0.name, $0.titles.sorted { ($0.year ?? 0, $0.title) < ($1.year ?? 0, $1.title) }) }
    }
    private func group(_ of: (Title) -> [String]) -> [(name: String, titles: [Title])] {
        var m: [String: [Title]] = [:]
        for t in all { for g in Set(of(t)) { m[g, default: []].append(t) } }
        return m.map { ($0.key, $0.value) }.sorted { $0.0.localizedStandardCompare($1.0) == .orderedAscending }
    }
    func genreShelves(_ n: Int) -> [(name: String, titles: [Title])] {
        let big = Array(genres.filter { $0.titles.count > 11 }.enumerated())
        return mix(big, { $0.offset + 1 }).prefix(n).map { ($0.element.name, Array(mix($0.element.titles.filter { !$0.watched }, \.id).prefix(20))) }
    }
    var collectionShelf: (name: String, titles: [Title])? { mix(Array(collections.filter { $0.titles.count > 2 }.enumerated()), { $0.offset + 1 }).first?.element }
    static func best(_ l: [Title]) -> [Title] { l.sorted { ($0.rating ?? 0) > ($1.rating ?? 0) } }
    static func count(_ n: Int, _ kind: String) -> String { "\(n) " + (kind == "film" ? "film" : "show") + (n == 1 ? "" : "s") }
}

struct Title: Decodable, Identifiable, Hashable, Sendable {
    let id: Int
    let kind: String
    let title: String
    let year: Int?
    let genres: [String]
    let rating: Double?
    let added: Int
    let collection: String?
    let uhd: Int
    let watched: Bool
    var dv: Int?
    var hdr: Int?
    var newest: Int?
    var sport: Int?                   // 1 = from the Sports library
    var isShow: Bool { kind == "show" }
    /// Agregarr-style badges: new things on the left
    var newBadge: String? {
        let now = Int(Date().timeIntervalSince1970)
        if added > 0 && now - added < 14 * 86400 { return "New" }
        if isShow, let n = newest, now - n < 7 * 86400 { return "New episode" }
        return nil
    }
    var rangeBadge: String? { (dv ?? 0) > 0 ? "Dolby Vision" : (hdr ?? 0) > 0 ? "HDR" : nil }
}

struct Resume: Decodable, Hashable, Sendable {
    let id: Int
    let season: Int
    let ep: Int
    let pos: Double
    let dur: Double
}

/// The rest of a Discover page: everyone in it, the scores and the reviews (server 0.76)
struct PickMore: Decodable, Sendable {
    struct Star: Decodable, Hashable, Sendable { let name: String; let role: String; let photo: String; let known: Bool }
    let cast: [Star]
    let scores: [String: Double]
    let latest: [Detail.Review]
}

struct Detail: Decodable, Sendable {
    struct Person: Decodable, Hashable, Sendable { let name: String; let role: String; let photo: String }
    struct Review: Decodable, Hashable, Sendable {
        let by: String
        let text: String
        let source: String?
        let good: Bool?
        let date: String?
        let score: Double?
        var about: String {
            if let source, !source.isEmpty { return source }
            return [date.flatMap { $0.isEmpty ? nil : shortDate($0, year: true) }, score.map { "★ " + String(format: "%g", $0) + "/10" }].compactMap { $0 }.joined(separator: "  ·  ")
        }
    }
    struct Extra: Decodable, Identifiable, Sendable { let id: Int; let name: String }
    let id: Int
    let kind: String
    let title: String
    let year: Int?
    let overview: String
    let rating: Double?
    let cert: String
    let runtime: Int?
    let genres: [String]
    let directors: [String]
    let items: [Item]
    let cast: [Person]
    let extras: [Extra]
    let similar: [Int]
    let reviews: [Review]
    let latest: [Review]
    var isShow: Bool { kind == "show" }
    struct SeasonCard: Decodable, Hashable, Sendable {
        let season: Int
        let eps: Int
        let watched: Int
        let poster: String
    }
    var seasonCards: [SeasonCard]?
    var scores: [String: Double]?
    var scoreLine: String { Self.line(scores) }
    /// "IMDb 7.5   Rotten Tomatoes 52%   Metacritic 75   TMDB 77%"
    static func line(_ scores: [String: Double]?) -> String {
        guard let s = scores else { return "" }
        return [("imdb", "IMDb ", ""), ("rt", "Rotten Tomatoes ", "%"), ("mc", "Metacritic ", ""), ("tmdb", "TMDB ", "%")].compactMap { k, name, end in
            s[k].map { name + (k == "imdb" ? String(format: "%.1f", $0) : String(Int($0))) + end }
        }.joined(separator: "     ")
    }
    struct Next: Decodable, Hashable, Sendable { let season: Int; let ep: Int; let title: String; let at: String }
    var next: Next?
    /// "New series tomorrow", "Next episode, S2 E4, Fri 9 Jan"
    var nextLine: String {
        guard let n = next else { return "" }
        let when = niceWhen(n.at)
        return n.ep == 1 ? (n.season == 1 ? "New series " : "Season \(n.season) starts ") + when : "Next episode, S\(n.season) E\(n.ep), " + when
    }
    var seasons: [Int] { Array(Set(items.map(\.season))).sorted { ($0 == 0 ? Int.max : $0) < ($1 == 0 ? Int.max : $1) } }

    var facts: String { factLine(year, isShow ? nil : runtime, cert, rating, genres) }
    func playLabel(_ i: Item) -> String {
        if isShow { return (i.started ? "Resume " : "Play ") + i.number }
        return i.started ? "Resume " + clock(i.pos) : "Play"
    }

    /// What the main Play button starts: where you left off, else the first one not watched.
    func next(_ resume: Resume?) -> Item? {
        if let r = resume, let i = items.first(where: { $0.season == r.season && $0.ep == r.ep }) { return i }
        return items.first { $0.season > 0 && !$0.done } ?? items.first { $0.season > 0 } ?? items.first
    }
    func after(_ item: Item) -> Item? {
        guard isShow, item.season > 0, let i = items.firstIndex(where: { $0.id == item.id }) else { return nil }
        return items[(i + 1)...].first { $0.season >= item.season }
    }
}

struct Item: Decodable, Identifiable, Hashable, Sendable {
    let season: Int
    let ep: Int
    let epEnd: Int?
    let title: String
    let overview: String
    let files: [MediaFile]
    let pos: Double
    let dur: Double
    let done: Bool
    var still: String? = nil         // a picture from the episode
    var id: String { "\(season)-\(ep)" }
    var number: String { "S\(season) E\(ep)" + ((epEnd ?? 0) > ep ? "–\(epEnd ?? 0)" : "") }
    var started: Bool { !done && pos > 30 }
}

struct MediaFile: Decodable, Identifiable, Hashable, Sendable {
    let id: Int
    let label: String
    let uhd: Int
}

struct PlayInfo: Decodable, Sendable {
    struct Sub: Decodable, Identifiable, Sendable { let id: String; let name: String }
    struct Audio: Decodable, Identifiable, Sendable { let index: Int; let name: String; var id: Int { index } }
    let sid: String
    let url: String
    let offset: Double
    let duration: Double
    let mode: String
    let height: Int
    var width: Int? = nil
    var fps: Double? = nil
    var size: Int? = nil             // 2160, 1080 and so on, as it arrives
    var best: Int? = nil             // and the most there is
    var need: Double? = nil          // kbit/s for that
    var sound: String? = nil
    var previews: Sheets? = nil
    var credits: [Double]? = nil
    var creditParts: [[Double]]? = nil       // a film's credits, with any scene in between left out (server 0.75.6)
    /// The credits on screen at this moment. An older server only knows the last ones.
    func rolling(_ t: Double) -> [Double]? {
        let all = creditParts ?? (credits.map { [$0] } ?? [])
        return all.first { $0.count == 2 && t >= $0[0] && t < $0[1] - 3 }
    }
    var intro: [Double]? = nil       // where the opening starts and stops
    struct Chapter: Decodable, Hashable, Sendable { let t: Double; let title: String }
    var chapters: [Chapter]? = nil   // from server 0.46
    var range: String? = nil         // dv, hdr10 or hlg when the picture arrives untouched
    let audio: Int?
    let sub: String?            // the subtitles to start with
    let subs: [Sub]
    let audios: [Audio]
}

/// The lists in the player's Settings.
enum PlayerChoices {
    static let tones = [("normal", "Normal"), ("clear", "Clearer speech"), ("night", "Night")]
    static func sleep(end: String?) -> [(String, String)] {
        [("off", "Off"), ("30", "30 minutes"), ("60", "1 hour"), ("90", "1½ hours")] + (end.map { [("end", $0)] } ?? [])
    }
    static func names(of l: [PlayInfo.Chapter]) -> [(String, String)] {
        l.enumerated().map { n, c in (String(n), (c.title.isEmpty ? "Chapter \(n + 1)" : c.title) + "   " + clock(c.t)) }
    }
    /// The one being watched.
    static func chapter(at t: Double, in l: [PlayInfo.Chapter]) -> String { String(l.lastIndex { $0.t <= t + 0.5 } ?? 0) }
}

/// Small pictures of the film, many to a sheet.
struct Sheets: Decodable, Sendable, Equatable {
    let every: Double
    let side: Int
    let w: Int
    let h: Int
    let sheets: Int
    let v: String
    /// Which sheet, and where on it.
    func spot(_ t: Double) -> (sheet: Int, x: Int, y: Int) {
        let n = max(0, Int(t / every)), k = n % (side * side)
        return (min(sheets - 1, n / (side * side)), k % side * w, k / side * h)
    }
}

/// Automatic quality: a step down when the film keeps stopping to load, and back up after five good minutes. The website does the same.
struct Pace: Sendable {
    enum Change: Sendable { case up, down }
    static let steps: [(name: String, kbps: Double)] = [("1080", 8000), ("720", 4000), ("480", 1500)]
    static func below(_ size: Int) -> [(name: String, kbps: Double)] { steps.filter { Double(Int($0.name)!) < Double(size) * 0.9 } }

    private var waiting: Double?
    private var played = false
    private var stalls: [Double] = []
    private var clean: Double?
    private var tried: Double?
    private(set) var gaveUp = false

    mutating func began() { waiting = nil; played = false }

    /// need: kbit/s for the next step up, or nil at the top.
    mutating func tick(_ t: Double, waiting now: Bool, speed: Double, need: Double?) -> Change? {
        let good = clean ?? t
        clean = good
        if now {
            if waiting == nil { waiting = t; clean = t; if played { stalls.append(t) } }
            stalls.removeAll { t - $0 >= 120 }
            if t - (waiting ?? t) < (played ? 5 : 20), stalls.count < 3 { return nil }
            if let tried, t - tried < 180 { gaveUp = true }
            stalls = []
            clean = t
            began()
            return .down
        }
        waiting = nil
        played = true
        guard let need, !gaveUp, t - good >= 300, speed >= need * 1.8 else { return nil }
        tried = t
        clean = t
        began()
        return .up
    }
}

struct LiveInfo: Decodable, Sendable {
    let sid: String; let url: String; let height: Int
    var range: String? = nil        // hdr10 or hlg when the channel's HDR comes through
    var fps: Double? = nil
    var width: Int? = nil
}
struct LiveSound: Decodable, Sendable { let audio: Int; let sound: String; let audios: [PlayInfo.Audio] }
struct Profile: Decodable, Identifiable, Hashable, Sendable {
    let name: String
    let display: String
    let main: Bool
    let pin: Bool
    var id: String { name }
}
struct Profiles: Decodable, Sendable { let profiles: [Profile]; let current: String }
/// Christmas, Halloween, Easter or summer: only in its own weeks (server 0.48)
struct SeasonRows: Decodable, Sendable {
    struct Episode: Decodable, Identifiable, Hashable, Sendable {
        let id: Int
        let show: String
        let season: Int
        let ep: Int
        let name: String
        var key: String { "\(id)-\(season)-\(ep)" }
    }
    let season: String?
    var name: String? = nil
    var films: [Int]? = nil
    var episodesName: String? = nil
    var episodes: [Episode]? = nil
}
/// "Because you watched …": titles like something this person finished
struct Because: Decodable, Identifiable, Sendable { let id: Int; let title: String; let items: [Int] }

struct PairCode: Decodable, Sendable { let code: String; let secret: String; let expires: Int; let every: Int }
struct PairResult: Decodable, Sendable { let ready: Bool; let key: String?; let user: String? }

/// 0.77: what this Apple TV's connection is good for, from its speed in Mbit/s
struct Speed: Sendable {
    let mbit: Double, low: Double
    static func text(_ n: Double) -> String { n < 10 ? String(format: "%.1f Mbit/s", n) : "\(Int(n.rounded())) Mbit/s" }
    var good: Bool { mbit >= 40 && steady }
    var steady: Bool { low == 0 || low >= 40 || low >= mbit / 3 }       // a dip that leaves enough for 4K stops nothing
    var says: String {
        let what = mbit >= 100 ? "Fast enough for anything, even the biggest 4K films." : mbit >= 40 ? "Enough for 4K. The very biggest 4K films may still pause now and then."
            : mbit >= 12 ? "Enough for 1080p, but not for big 4K films." : mbit >= 5 ? "Enough for 720p." : mbit >= 2 ? "Only enough for 480p." : "Too slow to watch on."
        return what + (steady ? "" : " It wasn't steady: at one point it fell to \(Speed.text(low)).") + (good ? "" : " Moving closer to the router often helps, and a network cable helps most.")
    }
    /// Pieces that get bigger while they arrive quickly. The first one is only the connection warming up. [(megabytes, seconds)]
    static func from(_ pieces: [(mb: Double, secs: Double)]) -> Speed? {
        let l = pieces.count > 1 ? Array(pieces.dropFirst()) : pieces
        let secs = l.reduce(0) { $0 + $1.secs }
        guard secs > 0 else { return nil }
        let bits = 8 * 1.048576
        return Speed(mbit: l.reduce(0) { $0 + $1.mb } * bits / secs, low: pieces.count > 2 ? l.map { $0.mb * bits / max($0.secs, 0.001) }.min() ?? 0 : 0)
    }
}
/// The server's test of one channel from the TV provider. Everything but the name is missing until it's done.
struct ProviderTest: Decodable, Sendable {
    let channel: Int?
    let name: String?
    let running: Bool?
    let left: Int?
    let mark: String?
    let title: String?
    let text: String?
    let mbit: Double?
    let height: Int?
}

struct APIError: LocalizedError, Sendable {
    let status: Int
    let message: String
    var errorDescription: String? { message }
}

struct API: Sendable {
    var base: URL
    var key: String?

    private func request(_ path: String, _ body: [String: Any]? = nil) -> URLRequest {
        var r = URLRequest(url: URL(string: path, relativeTo: base)!.absoluteURL)
        r.timeoutInterval = 75          // a live channel can take a while to tune in
        if let key { r.setValue("Bearer " + key, forHTTPHeaderField: "Authorization") }
        if let body {
            r.httpMethod = "POST"
            r.setValue("application/json", forHTTPHeaderField: "Content-Type")
            r.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        return r
    }

    private func send(_ r: URLRequest) async throws -> (Data, Int) {
        let (data, response) = try await URLSession.shared.data(for: r)
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        if status >= 400 || status == 0 {
            let detail = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any]
            throw APIError(status: status, message: detail?["detail"] as? String ?? "Something went wrong (\(status)).")
        }
        return (data, status)
    }

    private func decode<T: Decodable>(_ r: URLRequest) async throws -> T {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        let (data, _) = try await send(r)
        do { return try d.decode(T.self, from: data) } catch { throw APIError(status: 0, message: "The player sent something this app doesn't understand. It may need an update.") }
    }

    func library() async throws -> Library { try await decode(request("/api/library")) }
    func detail(_ id: Int) async throws -> Detail { try await decode(request("/api/title/\(id)")) }
    func pairStart(_ name: String) async throws -> PairCode { try await decode(request("/api/tv/start", ["name": name])) }
    func pairCollect(_ secret: String) async throws -> PairResult { try await decode(request("/api/tv/collect", ["secret": secret])) }
    func signOut() async { _ = try? await send(request("/api/logout", [:])) }
    func stop(_ sid: String) async { _ = try? await send(request("/api/stop/\(sid)", [:])) }
    /// Posters come from the player. Actors and channel logos come from other sites, which must never be sent the key.
    func image(_ path: String) async throws -> Data {
        guard path.hasPrefix("/") else {
            guard let u = URL(string: path), u.scheme == "https" else { throw APIError(status: 404, message: "No picture.") }
            return try await send(URLRequest(url: u, timeoutInterval: 20)).0
        }
        return try await send(request(path)).0
    }
    func person(_ name: String) async throws -> PersonPage {
        var c = URLComponents()
        c.path = "/api/person"
        c.queryItems = [URLQueryItem(name: "name", value: name)]
        return try await decode(request((c.string ?? "").replacingOccurrences(of: "+", with: "%2B")))
    }
    /// How long a piece of this many megabytes takes to arrive
    func speedPiece(_ mb: Int) async throws -> Double {
        var r = request("/api/speed?mb=\(mb)")
        r.cachePolicy = .reloadIgnoringLocalCacheData
        r.timeoutInterval = 30
        let began = ProcessInfo.processInfo.systemUptime
        _ = try await send(r)
        return ProcessInfo.processInfo.systemUptime - began
    }
    func providerTest() async throws -> ProviderTest { try await decode(request("/api/speed/live")) }
    func testProvider(_ channel: Int) async throws -> ProviderTest { try await decode(request("/api/speed/live", ["channel": channel])) }
    func channels() async throws -> [Channel] {
        struct List: Decodable { let channels: [Channel] }
        let l: List = try await decode(request("/api/live"))
        return l.channels
    }
    func guide(_ channel: Int) async throws -> [Programme] {
        struct Guide: Decodable { let programmes: [Programme] }
        let g: Guide = try await decode(request("/api/live/\(channel)/guide"))
        return g.programmes
    }
    func grid(_ start: Double) async throws -> GuideGrid { try await decode(request("/api/live/guide?start=\(Int(start))")) }
    func recordings() async throws -> RecordingList { try await decode(request("/api/recordings")) }
    func book(_ channel: Int, _ start: Double, series: Bool) async throws { _ = try await send(request("/api/recordings", ["channel": channel, "start": Int(start), "series": series])) }
    func act(_ path: String) async throws { _ = try await send(request(path, [:])) }
    func sport() async throws -> SportFeed { try await decode(request("/api/live/sport")) }
    func findChannels(_ q: String) async throws -> FoundList {
        var c = URLComponents(); c.path = "/api/live/search"; c.queryItems = [URLQueryItem(name: "q", value: q)]
        return try await decode(request(c.string ?? "/api/live/search"))
    }
    func sportCalendar() async throws -> SportCalendar { try await decode(request("/api/sports/calendar")) }
    func whereToWatch(_ g: SportGame) async throws -> [FoundChannel] {
        var c = URLComponents(); c.path = "/api/sports/where"
        c.queryItems = [URLQueryItem(name: "name", value: g.name), URLQueryItem(name: "at", value: String(Int(g.start))), URLQueryItem(name: "timed", value: String(g.timed)),
                        URLQueryItem(name: "league", value: g.league), URLQueryItem(name: "fight", value: String(g.fight))]
        let l: WhereList = try await decode(request((c.string ?? "").replacingOccurrences(of: "+", with: "%2B")))
        return l.channels
    }
    func check(_ channel: Int) async throws -> ChannelCheck { try await decode(request("/api/live/\(channel)/check", [:])) }
    func keepRecording(_ id: Int, _ on: Bool) async throws { _ = try await send(request("/api/recordings/\(id)/keep", ["keep": on])) }
    func downloads() async throws -> Downloads { try await decode(request("/api/downloads")) }
    func notices() async throws -> Notices { try await decode(request("/api/notices")) }
    func noticesSeen() async throws { _ = try await send(request("/api/notices/seen", [:])) }
    func report(file: Int, reason: String) async throws { _ = try await send(request("/api/report", ["file": file, "reason": reason])) }
    func screen() async throws -> ScreenState { try await decode(request("/api/screen")) }
    func favourite(_ channel: Int, _ on: Bool) async throws { _ = try await send(request("/api/live/\(channel)/fav", ["on": on])) }
    /// Which sound the channel sends. The answer can take a few seconds.
    func liveSound(_ sid: String) async throws -> LiveSound { try await decode(request("/api/live/\(sid)/sound")) }
    func watch(_ channel: Int, quality: String, audio: Int? = nil, surround: Bool = false, hdr: Bool = false, replaces: String?) async throws -> LiveInfo {
        var b: [String: Any] = ["quality": quality, "surround": surround, "hdr": hdr]
        if let audio { b["audio"] = audio }
        if let replaces { b["replaces"] = replaces }
        return try await decode(request("/api/live/\(channel)/play", b))
    }
    func calendar() async throws -> CalendarList { try await decode(request("/api/calendar")) }
    func discover() async throws -> Discover { try await decode(request("/api/discover")) }
    func discoverSearch(_ words: String) async throws -> [FoundPick] {
        struct List: Decodable { let items: [FoundPick] }
        var c = URLComponents()
        c.path = "/api/discover/search"
        c.queryItems = [URLQueryItem(name: "q", value: String(words.prefix(100)))]
        let l: List = try await decode(request((c.string ?? "").replacingOccurrences(of: "+", with: "%2B")))
        return l.items
    }
    func discoverTitle(_ ref: String) async throws -> Pick { try await decode(request("/api/discover/title/\(ref)")) }
    func discoverMore(_ key: String) async throws -> PickMore {
        var c = URLComponents()
        c.path = "/api/discover/more"
        c.queryItems = [URLQueryItem(name: "key", value: key)]
        return try await decode(request(c.string ?? ""))
    }
    func keepPick(_ key: String, _ on: Bool) async throws { _ = try await send(request("/api/discover/watchlist", ["key": key, "on": on])) }
    struct AskedNow: Decodable { let state: String; let said: String }
    func ask(_ key: String) async throws -> AskedNow { try await decode(request("/api/discover/request", ["key": key])) }
    func profiles() async throws -> Profiles { try await decode(request("/api/profiles")) }
    func switchProfile(_ name: String, pin: String) async throws { _ = try await send(request("/api/profiles/switch", ["name": name, "pin": pin])) }
    func because() async throws -> [Because] { try await decode(request("/api/home/because")) }
    func seasonRows() async throws -> SeasonRows { try await decode(request("/api/home/season")) }
    func listMake(_ name: String, add: Int) async throws { _ = try await send(request("/api/lists", ["name": name, "add": add])) }
    func listChange(_ list: Int, title: Int, on: Bool) async throws {
        let way = on ? "add" : "drop"
        _ = try await send(request("/api/lists/\(list)", [way: title]))
    }
    func keep(_ id: Int, _ on: Bool) async throws { _ = try await send(request("/api/watchlist/\(id)", ["on": on])) }
    func languages(_ l: Languages) async throws { _ = try await send(request("/api/languages", ["audio": l.audio, "subs": l.subs, "sublang": l.sublang])) }
    func beat(_ sid: String) async throws -> Bool {
        struct Alive: Decodable { let alive: Bool }
        let a: Alive = try await decode(request("/api/beat/\(sid)", [:]))
        return a.alive
    }

    func play(_ file: Int, at: Double, quality: String, audio: Int?, hevc: Bool, hdr: Bool = false, dv: Bool = false, surround: Bool = false, replaces: String?, burn: Int? = nil, sound: String = "normal") async throws -> PlayInfo {
        var b: [String: Any] = ["start": at, "quality": quality, "hevc": hevc, "hevc10": hevc, "hdr": hdr, "dv": dv, "surround": surround, "sound": sound]
        if let audio { b["audio"] = audio }
        if let burn { b["burn"] = burn }      // a picture subtitle (Blu-ray), drawn into the video by the server
        if let replaces { b["replaces"] = replaces }
        return try await decode(request("/api/play/\(file)", b))
    }

    /// Saves the place, and tells the server someone is still watching. False means it has let the video go.
    func progress(_ file: Int, pos: Double, dur: Double, sid: String?) async throws -> Bool {
        struct Alive: Decodable { let alive: Bool }
        var b: [String: Any] = ["pos": max(0, pos), "dur": dur]
        if let sid { b["sid"] = sid }
        let a: Alive = try await decode(request("/api/progress/\(file)", b))
        return a.alive
    }

    func watched(_ id: Int, _ item: Item, _ done: Bool) async throws {
        _ = try await send(request("/api/watched/\(id)", ["season": item.season, "ep": item.ep, "done": done]))
    }
    /// From Continue watching. Unwatched stays in the row, ready to start from the beginning.
    func watched(_ r: Resume, _ done: Bool) async throws {
        _ = try await send(request("/api/watched/\(r.id)", ["season": r.season, "ep": r.ep, "done": done, "keep": !done]))
    }

    /// Out of Continue watching until it's played again. The place is kept.
    func dropContinue(_ id: Int) async throws { _ = try await send(request("/api/continue/\(id)/remove", [:])) }

    /// Every episode of a show. With keep, unwatched goes back to the first episode and stays in Continue watching.
    func watchedAll(_ id: Int, _ done: Bool, keep: Bool = false) async throws {
        _ = try await send(request("/api/watched/\(id)", ["done": done, "whole": true, "keep": keep]))
    }

    /// Nil while the server is still reading them out of the video.
    func subtitles(_ file: Int, _ sub: String) async throws -> [Cue]? {
        do {
            let (data, status) = try await send(request("/api/subs/\(file)/\(sub)?offset=0"))
            return status == 202 ? nil : Cue.parse(String(decoding: data, as: UTF8.self))
        } catch let e as APIError where e.status == 503 { return nil }
    }

    /// AVPlayer fetches the video by itself, so it gets the key as a cookie.
    var cookie: HTTPCookie? {
        guard let key, let host = base.host else { return nil }
        var p: [HTTPCookiePropertyKey: Any] = [.name: "mbp_session", .value: key, .domain: host, .path: "/"]
        if base.scheme == "https" { p[.secure] = "TRUE" }
        return HTTPCookie(properties: p)
    }
}

struct Cue: Sendable, Equatable {
    let start: Double
    let end: Double
    let text: String

    static func parse(_ vtt: String) -> [Cue] {
        func seconds(_ s: Substring) -> Double? {
            let p = s.split(separator: ":").map { Double($0) }
            guard !p.isEmpty, !p.contains(where: { $0 == nil }) else { return nil }
            return p.reduce(0) { $0 * 60 + ($1 ?? 0) }
        }
        var out: [Cue] = [], lines = vtt.split(separator: "\n", omittingEmptySubsequences: false)[...]
        while let line = lines.popFirst() {
            guard let r = line.range(of: " --> "), let a = seconds(line[..<r.lowerBound]),
                  let b = seconds(line[r.upperBound...].prefix { $0 != " " }) else { continue }
            var text: [String] = []
            while let t = lines.first, !t.isEmpty { text.append(String(t)); lines.removeFirst() }
            let plain = text.joined(separator: "\n").replacingOccurrences(of: "<[^>]+>", with: "", options: .regularExpression)
                .replacingOccurrences(of: "&lt;", with: "<").replacingOccurrences(of: "&gt;", with: ">").replacingOccurrences(of: "&nbsp;", with: " ").replacingOccurrences(of: "&amp;", with: "&")
            if !plain.isEmpty { out.append(Cue(start: a, end: b, text: plain)) }
        }
        return out.sorted { $0.start < $1.start }
    }

    static func at(_ t: Double, in cues: [Cue]) -> String {
        cues.lazy.filter { $0.start <= t && t < $0.end }.prefix(3).map(\.text).joined(separator: "\n")
    }
}

func clock(_ s: Double) -> String {
    let t = Int(max(0, s.isFinite ? s : 0)), m = (t % 3600) / 60
    return t >= 3600 ? String(format: "%d:%02d:%02d", t / 3600, m, t % 60) : String(format: "%d:%02d", m, t % 60)
}

/// Who is signed in, and what's in the library.
@MainActor @Observable
final class AppModel {
    enum Phase: Equatable { case starting, pairing, ready, failed(String) }
    var phase = Phase.starting
    var library = Library.empty
    var channels: [Channel] = []
    var api: API
    private(set) var byID: [Int: Title] = [:]
    /// Sleep timer: off, 30, 60, 90 or end. It carries on through the next episode or a change of channel.
    private(set) var sleep = "off"
    private var sleepAt: Date?
    func setSleep(_ s: String, now: Date = Date()) { sleep = s; sleepAt = Double(s).map { now.addingTimeInterval($0 * 60) } }
    /// True once, when it's time to stop.
    func timeToSleep(_ now: Date = Date()) -> Bool {
        guard let at = sleepAt, now >= at else { return false }
        setSleep("off")
        return true
    }
    private let saveKey: (String?) -> Void

    init(base: URL, key: String?, saveKey: @escaping (String?) -> Void) {
        api = API(base: base, key: key)
        self.saveKey = saveKey
    }

    func start() async {
        guard api.key != nil else { phase = .pairing; return }
        phase = .starting
        do { try await reload() } catch { if phase != .pairing { phase = .failed(Self.why(error)) } }
    }

    func reload() async throws {
        do {
            let l = try await api.library()
            library = l
            byID = Dictionary(l.titles.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
            phase = .ready
        } catch let e as APIError where e.status == 401 { forget(); throw e }
    }

    func signedIn(_ key: String) async { api.key = key; saveKey(key); await start() }
    func signOut() async { await api.signOut(); forget() }

    private func forget() {
        api.key = nil
        saveKey(nil)
        library = .empty
        channels = []
        byID = [:]
        phase = .pairing
    }

    func loadChannels() async { if library.live, let l = try? await api.channels() { channels = l } }
    /// Favourites if there are any, else the first channels with something on.
    var onNow: [Channel] { let f = channels.filter(\.fav); return Array((f.isEmpty ? channels.filter { $0.now != nil } : f).prefix(20)) }
    var hasFavourites: Bool { channels.contains(where: \.fav) }
    /// The channels this person watched last, newest first.
    var recent: [Channel] { Array(channels.filter { ($0.seen ?? 0) > 0 }.sorted { ($0.seen ?? 0) > ($1.seen ?? 0) }.prefix(12)) }
    func toggleFavourite(_ c: Channel) async {
        guard (try? await api.favourite(c.id, !c.fav)) != nil, let i = channels.firstIndex(where: { $0.id == c.id }) else { return }
        channels[i].fav.toggle()
    }

    /// Books it, and says how that went.
    func record(_ c: Channel, _ p: Programme, series: Bool) async -> String {
        do {
            try await api.book(c.id, p.start, series: series)
            await loadChannels()
            return series ? "Every new \(p.title) on \(c.name) will be recorded." : p.start <= Date().timeIntervalSince1970 ? "Recording \(p.title) until \(hourMinute(p.stop))." : "\(p.title) will be recorded."
        } catch { return Self.why(error) }
    }

    func isSaved(_ id: Int) -> Bool { library.watchlist?.contains(id) ?? false }
    /// Newest first, as the player sends them.
    var saved: [Saved] {
        let soon = Dictionary(library.soon.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        return (library.watchlist ?? []).compactMap { id in byID[id].map { Saved.title($0) } ?? soon[id].map { Saved.soon($0) } }
    }
    /// Puts it on the watchlist or takes it off, and says how that went.
    func toggleSaved(_ id: Int) async -> String {
        let on = !isSaved(id)
        do {
            try await api.keep(id, on)
            library.watchlist = (on ? [id] : []) + (library.watchlist ?? []).filter { $0 != id }
            return on ? "Added to your watchlist." : "Removed from your watchlist."
        } catch { return Self.why(error) }
    }
    /// Watch as another profile on this Apple TV. Nil when it worked, else why not.
    func switchProfile(_ p: Profile, pin: String) async -> String? {
        do { try await api.switchProfile(p.name, pin: pin); try await reload(); return nil } catch { return Self.why(error) }
    }

    /// Puts a title in a list, or takes it out. A new name makes a new list.
    func list(_ title: Int, in list: Library.OwnList?, newName: String? = nil) async -> String {
        do {
            if let newName { try await api.listMake(newName, add: title) }
            else if let list { try await api.listChange(list.id, title: title, on: !list.items.contains(title)) }
            try await reload()
            if let newName { return "Added to \(newName)." }
            if let list { return list.items.contains(title) ? "Taken out of \(list.name)." : "Added to \(list.name)." }
            return "Saved."
        } catch { return Self.why(error) }
    }

    func setLanguages(_ l: Languages) async -> String {
        do {
            try await api.languages(l)
            library.languages = l
            return "Saved."
        } catch { return Self.why(error) }
    }

    func resume(_ id: Int) -> Resume? { library.continue.first { $0.id == id } }

    static func why(_ e: Error) -> String {
        if let a = e as? APIError { return a.message }
        return "Can't reach the player. Check that the Apple TV is on your home network and the server is on."
    }
}
