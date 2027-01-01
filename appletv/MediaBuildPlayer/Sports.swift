import SwiftUI

/// Live sport from the TV guide (with Boxing and UFC), a search across every channel, sport recorded from TV, and Sportarr's leagues.
struct SportsView: View {
    @Environment(AppModel.self) private var model
    @Environment(Stage.self) private var stage
    @State private var feed: SportFeed?
    @State private var query = ""
    @State private var found: FoundList?
    @State private var searching = false
    @State private var problem: String?
    @State private var kind = ""
    @State private var coming: SportCalendar?
    @State private var tab = "tv"

    var body: some View {
        Page {
            Text("My Sports").font(.system(size: 44, weight: .bold)).padding(.horizontal, Look.edge).padding(.bottom, 12)
            if model.library.live {
                mine
                if coming != nil { tabs }
                if tab == "games", let c = coming { games(c) } else {
                    recordedTiles
                    search
                    if let found { results(found) }
                    liveSport
                }
            }
            let library = model.library.titles.filter { ($0.sport ?? 0) > 0 }.sorted { ($0.newest ?? 0) > ($1.newest ?? 0) }
            if !library.isEmpty, tab == "tv" {
                if model.library.live { heading("My sport library") }
                PosterGrid(titles: library)
            }
        }
        .task(id: stage.closed) { await load() }
    }

    private func load() async {
        guard model.library.live else { return }
        if let f = try? await model.api.sport() { feed = f }
        if let c = try? await model.api.sportCalendar() { coming = c }          // a server before 0.61.4 doesn't let a TV ask: no tabs then
    }

    // ---------- what this person follows, and their folder ----------
    @ViewBuilder private var mine: some View {
        if let f = feed {
            VStack(alignment: .leading, spacing: 8) {
                if let l = f.following {
                    Text(l.isEmpty ? "Showing every sport. Pick your leagues and teams on the website, and only those show here." : "Following " + l.map(\.said).joined(separator: ", "))
                        .font(.system(size: 24)).foregroundStyle(Look.quiet).lineLimit(2)
                }
                if let b = f.folder {
                    HStack(spacing: 18) {
                        Text("My sports folder").font(.system(size: 24, weight: .semibold))
                        if b.limit > 0 { ProgressView(value: b.full).tint(Look.amber).frame(width: 360) }
                        Text(b.said).font(.system(size: 22)).foregroundStyle(Look.quiet)
                    }
                }
            }
            .padding(.horizontal, Look.edge).padding(.bottom, 16)
        }
    }

    private var tabs: some View {
        HStack(spacing: 18) {
            Button("On TV") { tab = "tv" }.buttonStyle(Pill(main: tab == "tv"))
            Button("Coming games") { tab = "games" }.buttonStyle(Pill(main: tab == "games"))
        }
        .padding(.horizontal, Look.edge).padding(.bottom, 18)
        .focusSection()
    }

    // ---------- the sports calendar, as a list ----------
    @ViewBuilder private func games(_ c: SportCalendar) -> some View {
        let days = c.days
        if c.following.isEmpty {
            small("Pick the leagues or teams you like on the website (My Sports, + Add league), and their games show here.")
        } else if days.isEmpty {
            small("No games found yet for what you follow.")
        }
        if !c.looking.isEmpty { small("Still getting games for " + c.looking.joined(separator: ", ") + ". Look again in a few minutes.") }
        if c.nokey ?? false { small("Only games in the TV guide show here.") }
        ForEach(days, id: \.0) { d in
            sub(d.0)
            ForEach(d.1) { g in gameLine(g) }
        }
    }

    private func gameLine(_ g: SportGame) -> some View {
        HStack(spacing: 22) {
            Text(g.timed ? hourMinute(g.start) : "Time later").font(.system(size: 26, weight: .semibold)).foregroundStyle(Look.quiet).frame(width: 140, alignment: .leading)
            TeamLogos(sides: g.sides, league: g.league, badge: g.badge, size: 60).frame(width: 136)
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 12) {
                    Text(g.name).font(.system(size: 28, weight: .semibold)).lineLimit(1)
                    if g.timed { Countdown(to: g.start) }
                }
                Text(gameSub(g)).font(.system(size: 22)).foregroundStyle(Look.quiet).lineLimit(1)
            }
            Spacer(minLength: 20)
            if g.booked { Text("● Booked").font(.system(size: 22)).foregroundStyle(Look.amber) }
            NavigationLink(value: Route.whereToWatch(g)) { Text("Where to watch") }.buttonStyle(Pill(main: g.soon(Date().timeIntervalSince1970)))
        }
        .padding(.horizontal, 22).padding(.vertical, 16)
        .background(Look.panel.opacity(0.6), in: RoundedRectangle(cornerRadius: 12))
        .padding(.horizontal, Look.edge).padding(.bottom, 12)
        .focusSection()
    }

    private func gameSub(_ g: SportGame) -> String {
        let on: String = g.channels.isEmpty ? "not in the TV guide yet" : g.channels.prefix(3).map(\.name).joined(separator: ", ")
        return g.league + "  ·  " + on
    }

    private func small(_ t: String) -> some View {
        Text(t).font(.system(size: 24)).foregroundStyle(Look.quiet).padding(.horizontal, Look.edge).padding(.bottom, 12)
    }

    // ---------- search every channel ----------
    private var search: some View {
        HStack(spacing: 22) {
            TextField("Search every channel: a team, a fighter, a league", text: $query)
                .onSubmit { find() }
                .frame(maxWidth: 1000)
            if searching { ProgressView() }
            if found != nil || problem != nil { Button("Clear") { query = ""; found = nil; problem = nil }.buttonStyle(Pill()) }
        }
        .padding(.horizontal, Look.edge).padding(.bottom, 10)
        .overlay(alignment: .bottomLeading) {
            if let problem { Text(problem).font(Look.small).foregroundStyle(Look.amber).padding(.horizontal, Look.edge).offset(y: 34) }
        }
        .padding(.bottom, problem == nil ? 0 : 34)
        .focusSection()
    }

    private func find() {
        let q = query.trimmingCharacters(in: .whitespaces)
        guard q.count >= 3 else { problem = "Type 3 letters or more."; found = nil; return }
        problem = nil
        searching = true
        Task {
            do { found = try await model.api.findChannels(q) } catch { problem = AppModel.why(error); found = nil }
            searching = false
        }
    }

    @ViewBuilder private func results(_ f: FoundList) -> some View {
        Text(summary(f))
            .font(Look.small).foregroundStyle(Look.quiet).padding(.horizontal, Look.edge).padding(.top, 16).padding(.bottom, 8)
        ForEach(f.events) { e in
            VStack(alignment: .leading, spacing: 8) {
                Text(e.name + (e.sub.isEmpty ? "" : "  " + e.sub)).font(.system(size: 28, weight: .semibold)).lineLimit(1)
                Text([when(e.start, e.stop), e.from == "channel" ? "from the channel name" : "from the TV guide"].joined(separator: "  ·  "))
                    .font(.system(size: 22)).foregroundStyle(Look.quiet)
                ForEach(Array(e.channels.prefix(8).enumerated()), id: \.element.id) { i, c in
                    HStack(spacing: 18) {
                        Text(c.name).font(.system(size: 24)).lineLimit(1)
                        ForEach(c.tags, id: \.self) { tag($0, warn: false) }
                        Spacer(minLength: 20)
                        Button("Watch") { watch(e, from: i) }.buttonStyle(Pill(main: i == 0))
                        if model.library.record, c.guide, let start = c.start, (c.stop ?? 0) > Date().timeIntervalSince1970 {
                            if c.rec ?? false { Text("● Booked").font(.system(size: 22)).foregroundStyle(Look.amber) }
                            else { Button("Record") { book(c.id, start, e.name) }.buttonStyle(Pill()) }
                        }
                    }
                    .focusSection()
                }
                if e.channels.count > 8 { Text("and \(e.channels.count - 8) more channels").font(.system(size: 20)).foregroundStyle(Look.quiet) }
            }
            .padding(.horizontal, 22).padding(.vertical, 16)
            .background(Look.panel.opacity(0.6), in: RoundedRectangle(cornerRadius: 12))
            .padding(.horizontal, Look.edge).padding(.bottom, 12)
        }
    }

    private func summary(_ f: FoundList) -> String {
        if f.events.isEmpty { return "Nothing found in the guide or the channel names." }
        let n = "\(f.events.count) result" + (f.events.count == 1 ? "" : "s") + (f.more ? " (the first 100)" : "")
        let which = f.all ? "Every channel, switched-off ones too." : "Channels in your list."
        return n + ". " + which + " Your list first, then UK channels, then the best picture."
    }

    private func about(_ e: SportEvent, more: Int) -> String {
        let on = e.start <= Date().timeIntervalSince1970
        var l = [e.kind, on ? "on now, until " + hourMinute(e.stop) : hourMinute(e.start) + "–" + hourMinute(e.stop), e.channels.map(\.name).joined(separator: ", ")]
        if more > 0 { l.append("\(more) more showing" + (more > 1 ? "s" : "") + " that day") }
        return l.filter { !$0.isEmpty }.joined(separator: "  ·  ")
    }

    private func chans(_ e: SportEvent) -> [Channel] {
        e.channels.map { sportChannel(id: $0.id, name: $0.name, logo: $0.logo, title: e.name, start: $0.start ?? e.start, stop: $0.stop ?? e.stop, booked: $0.rec ?? false) }
    }

    /// Plays one channel; "Try another channel" goes on down the list
    private func watch(_ e: FoundEvent, from i: Int) {
        let l: [FoundChannel] = Array(e.channels[i...]) + Array(e.channels[..<i])
        let picked: [Channel] = l.map { sportChannel(id: $0.id, name: $0.name, logo: $0.logo, title: e.name, start: $0.start ?? e.start, stop: $0.stop ?? e.stop, booked: $0.rec ?? false) }
        stage.watch(picked[0], app: model, alts: Array(picked.dropFirst()))
    }

    private func book(_ channel: Int, _ start: Double, _ name: String) {
        Task {
            do {
                try await model.api.book(channel, start, series: false)
                stage.say("\(name) will be recorded.")
                if !query.isEmpty, found != nil { find() }
                await load()
            } catch { stage.say(AppModel.why(error)) }
        }
    }

    // ---------- live sport from the TV guide ----------
    @ViewBuilder private var liveSport: some View {
        let now = Date().timeIntervalSince1970
        let all = (feed?.wanted ?? []).filter { $0.stop > now }
        let kinds = Array(Set(all.filter { !($0.fight ?? false) }.map(\.kind))).sorted()
        let main = all.filter { !($0.fight ?? false) && (kind.isEmpty || $0.kind == kind) }, fights = all.filter { $0.fight ?? false }
        heading("Live sport on TV")
        if feed == nil {
            Text("Loading the TV guide…").foregroundStyle(Look.quiet).padding(.horizontal, Look.edge)
        } else if all.isEmpty {
            Text((feed?.following ?? []).isEmpty ? "No live sport in the TV guide for the next week." : "Nothing you follow is in the TV guide this week.").foregroundStyle(Look.quiet).padding(.horizontal, Look.edge)
        }
        if kinds.count > 1 {
            ScrollView(.horizontal) {
                HStack(spacing: 18) {
                    ForEach([""] + kinds, id: \.self) { k in Button(k.isEmpty ? "All" : k) { kind = k }.buttonStyle(Pill(main: k == kind)) }
                }
                .padding(.horizontal, Look.edge).padding(.vertical, 14)
            }
            .scrollClipDisabled()
            .focusSection()
        }
        let onNow = main.filter { $0.start <= now }
        if !onNow.isEmpty { sub("On now"); ForEach(onNow) { line($0) } }
        ForEach(days(main.filter { $0.start > now }), id: \.0) { d in sub(d.0); ForEach(d.1) { line($0) } }
        if !fights.isEmpty {
            heading("Boxing and UFC")
            let fNow = fights.filter { $0.start <= now }
            if !fNow.isEmpty { sub("On now"); ForEach(fNow) { line($0) } }
            sub("Upcoming fights")
            let later = days(fights.filter { $0.start > now })
            if later.isEmpty { Text("No more fights in the TV guide this week.").foregroundStyle(Look.quiet).padding(.horizontal, Look.edge) }
            ForEach(later, id: \.0) { d in
                Text(d.0).font(.system(size: 24, weight: .semibold)).foregroundStyle(Look.quiet).padding(.horizontal, Look.edge).padding(.vertical, 8)
                ForEach(once(d.1), id: \.0.id) { e, more in line(e, more: more) }
            }
        }
        if let rec = feed?.recorded, !rec.isEmpty {
            heading("Recorded from TV")
            ForEach(rec) { r in recordedLine(r) }
        }
    }

    /// The same fight shown again that day is one line with "N more showings"
    private func once(_ l: [SportEvent]) -> [(SportEvent, Int)] {
        var out: [(SportEvent, Int)] = []
        for e in l {
            if let i = out.firstIndex(where: { $0.0.name.lowercased() == e.name.lowercased() }) { out[i].1 += 1 } else { out.append((e, 0)) }
        }
        return out
    }

    private func days(_ l: [SportEvent]) -> [(String, [SportEvent])] {
        var out: [(String, [SportEvent])] = []
        for e in l.sorted(by: { $0.start < $1.start }) {
            let d = friendlyDay(e.start)
            if out.last?.0 == d { out[out.count - 1].1.append(e) } else { out.append((d, [e])) }
        }
        return out
    }

    private func line(_ e: SportEvent, more: Int = 0) -> some View {
        let on = e.start <= Date().timeIntervalSince1970
        return HStack(spacing: 22) {
            if e.pic == nil, let s = e.sides, !s.isEmpty {
                TeamLogos(sides: s, size: 78).frame(width: 200, height: 112).background(Look.panel, in: RoundedRectangle(cornerRadius: 10))
            } else {
                Art(path: e.picture, name: String((e.channels.first?.name ?? e.name).prefix(3)), fit: e.pic == nil, space: 12)
                    .frame(width: 200, height: 112).clipShape(RoundedRectangle(cornerRadius: 10))
            }
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 12) {
                    if e.pic != nil, let s = e.sides, !s.isEmpty { TeamLogos(sides: s, size: 38) }
                    Text(e.name).font(.system(size: 28, weight: .semibold)).lineLimit(1)
                    if e.fight ?? false { liveTag(e.live ?? false) }
                    Countdown(to: e.start)
                }
                Text(about(e, more: more))
                    .font(.system(size: 22)).foregroundStyle(Look.quiet).lineLimit(1)
            }
            Spacer(minLength: 20)
            if on, !e.channels.isEmpty {
                Button((e.live ?? false) || !(e.fight ?? false) ? "Watch live" : "Watch") {
                    let l = chans(e)
                    stage.watch(l[0], app: model, alts: Array(l.dropFirst()), auto: true)
                }.buttonStyle(Pill(main: true))
            }
            if coming != nil, e.live ?? true { NavigationLink(value: Route.whereToWatch(asGame(e))) { Text("Channels") }.buttonStyle(Pill()) }
            if model.library.record, let c = e.channels.first {
                if e.booked { Text("● Booked").font(.system(size: 22)).foregroundStyle(Look.amber) } else { Button("Record") { book(c.id, e.start, e.name) }.buttonStyle(Pill()) }
            }
        }
        .padding(.horizontal, 18).padding(.vertical, 12)
        .background(Look.panel.opacity(0.6), in: RoundedRectangle(cornerRadius: 12))
        .padding(.horizontal, Look.edge).padding(.bottom, 12)
        .focusSection()
    }

    /// "UFC" with "Holloway v Oliveira" under it: the fight's own name finds more channels
    private func asGame(_ e: SportEvent) -> SportGame {
        let s = e.sub ?? "", paired = e.name.range(of: " (v|vs|vs\\.|versus) ", options: [.regularExpression, .caseInsensitive]) != nil
        return SportGame(name: paired || s.isEmpty ? e.name : s, start: e.start, stop: e.stop, timed: true, league: (e.mine ?? []).first ?? "", fight: e.fight ?? false, channels: e.channels, sides: e.sides)
    }

    /// Recordings with a picture of their own, as posters
    @ViewBuilder private var recordedTiles: some View {
        let l = (feed?.folder?.items ?? []).filter(\.shown)
        if !l.isEmpty {
            Shelf(name: "Recorded matches") {
                ForEach(l) { r in
                    VStack(alignment: .leading, spacing: 13) {
                        Button { stage.showing = .video(.recording(asRecording(r), from: 0)) } label: { Art(path: r.pic ?? "", name: r.title).frame(width: Poster.width, height: Poster.width * 1.5) }
                            .buttonStyle(Ring())
                            .accessibilityLabel("Play " + r.title)
                        Under(name: r.title, sub: r.sub.isEmpty ? friendlyDay(r.start) : r.sub)
                    }
                    .frame(width: Poster.width)
                }
            }
        }
    }

    private func recordedLine(_ r: SportRecorded) -> some View {
        HStack(spacing: 22) {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 12) {
                    Text(r.name).font(.system(size: 28, weight: .semibold)).lineLimit(1)
                    if let t = goesIn(r.deletes) { tag(t, warn: true) } else if r.kept ?? false { tag("Kept", warn: false) }
                }
                Text("\(r.kind)  ·  \(friendlyDay(r.start))  ·  \(r.chname)").font(.system(size: 22)).foregroundStyle(Look.quiet).lineLimit(1)
            }
            Spacer(minLength: 20)
            Button("Play") { stage.showing = .video(.recording(asRecording(r), from: 0)) }.buttonStyle(Pill(main: true))
            if (r.sport ?? false), (r.mine ?? false) || model.library.role == "admin" {
                Button((r.kept ?? false) ? "✓ Kept" : "Keep") { keep(r.id, !(r.kept ?? false)) }.buttonStyle(Pill(main: r.kept ?? false))
            }
        }
        .padding(.horizontal, 22).padding(.vertical, 16)
        .background(Look.panel.opacity(0.6), in: RoundedRectangle(cornerRadius: 12))
        .padding(.horizontal, Look.edge).padding(.bottom, 12)
        .focusSection()
    }

    private func asRecording(_ r: SportFolder.Kept) -> Recording {
        Recording(id: r.id, username: model.library.user, chname: r.chname, title: r.title, sub: r.sub, descr: "", start: r.start, stop: r.start + r.dur, status: "done", error: "",
                  size: 0, dur: r.dur, pos: 0, seen: false, sport: true, kept: nil, deletes: nil)
    }

    private func asRecording(_ r: SportRecorded) -> Recording {
        Recording(id: r.id, username: model.library.user, chname: r.chname, title: r.name, sub: "", descr: "", start: r.start, stop: r.stop, status: "done", error: "",
                  size: 0, dur: r.stop - r.start, pos: 0, seen: false, sport: r.sport, kept: r.kept, deletes: r.deletes)
    }

    private func keep(_ id: Int, _ on: Bool) {
        Task {
            do { try await model.api.keepRecording(id, on); stage.say(on ? "Kept. It won't be deleted." : "It'll be deleted with the other sport recordings.") } catch { stage.say(AppModel.why(error)) }
            await load()
        }
    }

    private func liveTag(_ live: Bool) -> some View {
        Text(live ? "Live" : "Replay").font(.system(size: 18, weight: .semibold)).padding(.horizontal, 10).padding(.vertical, 4)
            .background(live ? Look.amber : Look.raised, in: Capsule()).foregroundStyle(live ? Look.back : Look.text)
    }

    private func tag(_ t: String, warn: Bool) -> some View {
        Text(t).font(.system(size: 18, weight: .semibold)).padding(.horizontal, 10).padding(.vertical, 4)
            .background(warn ? Color(red: 0.85, green: 0.35, blue: 0.3) : Look.raised, in: Capsule())
    }

    private func when(_ start: Double?, _ stop: Double?) -> String {
        guard let start else { return "time not given" }
        let now = Date().timeIntervalSince1970
        return start <= now ? "on now" + (stop.map { ", until " + hourMinute($0) } ?? "") : friendlyDay(start) + " " + hourMinute(start)
    }

    private func heading(_ name: String) -> some View {
        Text(name).font(Look.heading).padding(.horizontal, Look.edge).padding(.top, 30).padding(.bottom, 12)
    }
    private func sub(_ name: String) -> some View {
        Text(name).font(.system(size: 26, weight: .semibold)).foregroundStyle(Look.quiet).padding(.horizontal, Look.edge).padding(.top, 12).padding(.bottom, 10)
    }
}

/// A game's two teams side by side. Without their logos: the league's.
struct TeamLogos: View {
    var sides: [SportSide]?
    var league = ""
    var badge: String?
    let size: CGFloat

    var body: some View {
        HStack(spacing: size / 6) {
            if let sides, !sides.isEmpty {
                ForEach(Array(sides.prefix(2).enumerated()), id: \.offset) { _, s in one(s.badge, s.name) }
            } else if let badge, !badge.isEmpty {
                one(badge, league)
            }
        }
        .accessibilityHidden(true)
    }

    @ViewBuilder private func one(_ path: String, _ name: String) -> some View {
        if path.isEmpty {
            Text(initials(name)).font(.system(size: size * 0.4, weight: .bold)).foregroundStyle(Look.quiet).lineLimit(1).frame(width: size, height: size)
        } else {
            Art(path: path, fit: true, space: 0, back: .clear).frame(width: size, height: size)
        }
    }

    private func initials(_ name: String) -> String { String(name.split(separator: " ").prefix(2).compactMap(\.first)).uppercased() }
}

/// "in 2 h 10 min", kept up to date while the page is open
struct Countdown: View {
    let to: Double
    var body: some View {
        TimelineView(.periodic(from: .now, by: 20)) { t in
            let s = inTime(to, t.date.timeIntervalSince1970)
            if !s.isEmpty {
                Text(s).font(.system(size: 20, weight: .semibold)).lineLimit(1).padding(.horizontal, 12).padding(.vertical, 4).background(Look.raised, in: RoundedRectangle(cornerRadius: 14))
            }
        }
    }
}
