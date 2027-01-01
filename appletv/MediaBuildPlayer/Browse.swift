import SwiftUI

enum Route: Hashable {
    case title(Title)
    case soon(Soon)
    case person(String)
    case group(kind: String, name: String, collection: Bool)
    case pick(Pick, Bool)
    case lookup(FoundPick)
    case whereToWatch(SportGame)
}

/// What's playing on top of everything.
@MainActor @Observable
final class Stage {
    enum Showing: Identifiable {
        case video(Playing), live(LiveModel)
        var id: String {
            switch self {
            case .video(let p): p.id.uuidString
            case .live: "live"
            }
        }
    }
    var showing: Showing?
    private(set) var message: String?
    @ObservationIgnored private var clear: Task<Void, Never>?
    /// A short message at the bottom of the screen.
    func say(_ t: String) {
        message = t
        clear?.cancel()
        clear = Task {
            try? await Task.sleep(for: .seconds(5))
            if !Task.isCancelled { message = nil }
        }
    }
    /// The channel being watched. On the Live TV page it carries on in the corner until another one is picked.
    private(set) var live: LiveModel?
    var corner = false          // the Live TV page is open, so there is a corner

    func watch(_ c: Channel, app: AppModel, big: Bool = true, alts: [Channel] = [], auto: Bool = false) {
        let m: LiveModel
        if let l = live, !l.closed {
            m = l
            m.alts = alts
            m.auto = auto
            if l.channel.id != c.id || !l.tuned { l.tune(c) }
        } else {
            m = LiveModel(c, app: app)
            m.alts = alts
            m.auto = auto
            live = m
            m.begin()
        }
        if big { showing = .live(m) }
    }
    /// Stops the channel, so it doesn't hold one of the few streams.
    func quiet() {
        guard let l = live else { return }
        live = nil
        Task { await l.close() }
    }
    var closed = 0              // goes up when a video closes, so pages know to look again
}

/// A section's own stack of pages, so Back works inside it.
struct Pages<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        NavigationStack {
            content.navigationDestination(for: Route.self) { r in
                switch r {
                case .title(let t): TitleView(id: t.id, name: t.title)
                case .soon(let s): SoonView(soon: s)
                case .person(let n): PersonView(name: n)
                case .group(let kind, let name, let collection): GroupView(kind: kind, name: name, collection: collection)
                case .pick(let p, let may): PickView(pick: p, mayRequest: may)
                case .lookup(let f): LookupView(found: f)
                case .whereToWatch(let g): WhereView(game: g)
                }
            }
        }
        .ignoresSafeArea()
    }
}

struct PosterShelf: View {
    let name: String
    let titles: [Title]
    var body: some View {
        if !titles.isEmpty { Shelf(name: name) { ForEach(titles) { Poster(title: $0) } } }
    }
}

struct ContinueShelf: View {
    var kind: String?
    @State private var asking: Title?
    @Environment(AppModel.self) private var model
    @Environment(Stage.self) private var stage

    private var list: [(Title, Resume)] {
        model.library.continue.compactMap { r in model.byID[r.id].flatMap { kind == nil || $0.kind == kind ? ($0, r) : nil } }
    }

    var body: some View {
        if !list.isEmpty {
            Shelf(name: "Continue watching") {
                ForEach(list, id: \.0.id) { t, r in
                    WideCard(path: "/api/art/\(t.id)/wide", name: t.title, sub: left(t, r), done: r.dur > 0 ? r.pos / r.dur : nil, mark: { mark(r, $0) },
                             markAll: t.isShow ? { if $0 { markAll(t, true) } else { asking = t } } : nil, drop: { drop(t) }) { play(t, r) }
                }
            }
            .confirmationDialog("Mark all of \(asking?.title ?? "") as unwatched?", isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } }), titleVisibility: .visible) {
                if let t = asking { Button("Mark unwatched", role: .destructive) { markAll(t, false) } }
            }
        }
    }

    private func drop(_ t: Title) {
        Task {
            do { try await model.api.dropContinue(t.id); try await model.reload() } catch { stage.say(AppModel.why(error)) }
        }
    }
    private func markAll(_ t: Title, _ done: Bool) {
        Task {
            do { try await model.api.watchedAll(t.id, done, keep: !done); try await model.reload() } catch { stage.say(AppModel.why(error)) }
        }
    }
    private func mark(_ r: Resume, _ done: Bool) {
        Task {
            do { try await model.api.watched(r, done); try await model.reload() } catch { stage.say(AppModel.why(error)) }
        }
    }
    private func left(_ t: Title, _ r: Resume) -> String {
        let time = r.dur > 0 ? "\(max(1, Int((r.dur - r.pos) / 60))) min left" : "Up next"
        return t.isShow ? "S\(r.season) E\(r.ep)  ·  " + time : time
    }
    private func play(_ t: Title, _ r: Resume) {
        Task {
            guard let d = try? await model.api.detail(t.id), let i = d.next(r), let f = i.files.first else { return }
            stage.showing = .video(Playing(detail: d, item: i, file: f, from: i.started ? i.pos : 0))
        }
    }
}

struct SoonShelf: View {
    var kind: String?
    @Environment(AppModel.self) private var model

    var body: some View {
        let l = model.library.soon.filter { kind == nil || $0.kind == kind }
        if !l.isEmpty {
            Shelf(name: "Coming soon") {
                ForEach(l) { SoonPoster(soon: $0) }
            }
        }
    }
}

struct SoonPoster: View {
    let soon: Soon
    var body: some View {
        VStack(alignment: .leading, spacing: 13) {
            NavigationLink(value: Route.soon(soon)) {
                Art(path: "/api/art/\(soon.id)/poster", name: soon.title).frame(width: Poster.width, height: Poster.width * 1.5)
                    .overlay(alignment: .topLeading) { Tag(text: "Trailer") }
            }
            .buttonStyle(Ring())
            .accessibilityLabel(soon.title)
            Under(name: soon.title, sub: soon.when().first ?? "No date yet")
        }
        .frame(width: Poster.width)
    }
}

struct HomeView: View {
    let open: (RootView.Part) -> Void
    @Environment(AppModel.self) private var model
    @Environment(Stage.self) private var stage
    @State private var because: [Because] = []
    @State private var seasonal: SeasonRows?
    @State private var notices: [Notice] = []          // the bell (server 0.49): "Ready to watch" and the like

    var body: some View {
        let films = Picks(titles: model.library.titles, kind: "film"), shows = Picks(titles: model.library.titles, kind: "show")
        let nf = films.newest.filter { !$0.watched }, ns = shows.newest
        Page(top: 0) {
            Feature(picks: [nf.first, ns.first, nf.dropFirst().first, ns.dropFirst().first, nf.dropFirst(2).first].compactMap { $0 })
            if !notices.isEmpty {
                Shelf(name: "New for you") {
                    ForEach(notices) { n in
                        if let id = n.titleId, let t = model.byID[id] {
                            NavigationLink(value: Route.title(t)) { Text(n.text).lineLimit(2).frame(maxWidth: 560, alignment: .leading) }.buttonStyle(Pill())
                        } else {
                            Text(n.text).font(.system(size: 24)).lineLimit(2).frame(maxWidth: 560, alignment: .leading).padding(16).background(Look.panel, in: RoundedRectangle(cornerRadius: 12))
                        }
                    }
                    Button("Clear") { Task { try? await model.api.noticesSeen(); notices = [] } }.buttonStyle(Pill())
                }
            }
            ContinueShelf()
            if !model.recent.isEmpty { channels("Recently watched channels", model.recent) }
            if model.hasFavourites { onNow }
            if let s = seasonal, let name = s.name { PosterShelf(name: name, titles: (s.films ?? []).compactMap { model.byID[$0] }) }
            if let s = seasonal, let name = s.episodesName, let eps = s.episodes, !eps.isEmpty {
                Shelf(name: name) {
                    ForEach(eps, id: \.key) { e in
                        WideCard(path: "/api/art/\(e.id)/e\(e.season)x\(e.ep)", name: e.name, sub: "\(e.show)  ·  S\(e.season) E\(e.ep)") { playEpisode(e) }
                    }
                }
            }
            if !model.saved.isEmpty { Shelf(name: "Watchlist") { ForEach(model.saved.prefix(20)) { SavedPoster(item: $0) } } }
            ForEach(because) { b in PosterShelf(name: "Because you watched \(b.title)", titles: b.items.compactMap { model.byID[$0] }) }
            ForEach(model.library.lists ?? []) { l in PosterShelf(name: l.name, titles: l.items.compactMap { model.byID[$0] }) }
            if !model.hasFavourites { onNow }
            PosterShelf(name: "Newest films", titles: films.newest)
            PosterShelf(name: "Newest TV", titles: shows.newest)
            SoonShelf()
            PosterShelf(name: "Highly rated films you haven't watched", titles: films.rated)
            ForEach(films.genreShelves(1), id: \.name) { PosterShelf(name: "\($0.name) films to try", titles: $0.titles) }
        }
        .task { because = (try? await model.api.because()) ?? [] }
        .task { seasonal = try? await model.api.seasonRows() }
        .task(id: stage.closed) { notices = ((try? await model.api.notices())?.items ?? []).filter { !$0.seen } }
        .task {
            while !Task.isCancelled {
                if stage.showing == nil { await model.loadChannels() }
                try? await Task.sleep(for: .seconds(60))
            }
        }
    }

    /// High up when they're favourites, lower down when it's just the first channels in the list
    @ViewBuilder private var onNow: some View {
        if !model.onNow.isEmpty { channels(model.hasFavourites ? "On now: your favourites" : "On now", model.onNow) }
    }
    private func channels(_ name: String, _ list: [Channel]) -> some View {
        Shelf(name: name) {
            ForEach(list) { c in
                WideCard(path: c.logo, name: c.now?.title ?? c.name, sub: c.now.map { "\(c.name)  ·  until \(hourMinute($0.stop))" } ?? "No guide for this channel",
                         done: c.now.map { $0.done(Date().timeIntervalSince1970) }, logo: true) { stage.watch(c, app: model) }
            }
            VStack { Button("All channels") { open(.live) }.buttonStyle(Pill()) }.frame(height: 208)
        }
    }

    /// An episode from a seasonal row, like "Merry Christmas, Mr. Bean"
    private func playEpisode(_ e: SeasonRows.Episode) {
        Task {
            guard let d = try? await model.api.detail(e.id) else { return }
            guard let i = d.items.first(where: { $0.season == e.season && $0.ep == e.ep }), let f = i.files.first else { return }
            stage.showing = .video(Playing(detail: d, item: i, file: f, from: i.started ? i.pos : 0))
        }
    }
}

/// The big picture at the top of Home.
struct Feature: View {
    let picks: [Title]
    @Environment(AppModel.self) private var model
    @Environment(Stage.self) private var stage
    @State private var at = 0
    @State private var detail: Detail?

    var body: some View {
        let height: CGFloat = 690
        ZStack(alignment: .bottomLeading) {
            if let d = detail {
                Art(path: "/api/art/\(d.id)/fanart", back: Look.back)
                LinearGradient(stops: [.init(color: Look.back, location: 0), .init(color: Look.back.opacity(0.75), location: 0.3), .init(color: .clear, location: 0.75)], startPoint: .leading, endPoint: .trailing)
                LinearGradient(stops: [.init(color: .clear, location: 0.55), .init(color: Look.back, location: 1)], startPoint: .top, endPoint: .bottom)
                VStack(alignment: .leading, spacing: 14) {
                    Text(d.isShow ? "New on TV" : "New film").foregroundStyle(Look.amber)
                    Text(d.title).font(.system(size: 66, weight: .bold)).lineLimit(2).minimumScaleFactor(0.6)
                    Text(d.facts)
                    Text(d.overview).lineLimit(3).padding(.top, 4)
                    HStack(spacing: 22) {
                        if let i = d.next(model.resume(d.id)), let f = i.files.first {
                            Button(d.playLabel(i)) { stage.showing = .video(Playing(detail: d, item: i, file: f, from: i.started ? i.pos : 0)) }.buttonStyle(Pill(main: true))
                        }
                        if let t = model.byID[d.id] { NavigationLink("More info", value: Route.title(t)).buttonStyle(Pill()) }
                    }
                    .padding(.top, 14)
                }
                .font(.system(size: 26))
                .frame(maxWidth: 820, alignment: .leading)
                .padding(.leading, Look.edge).padding(.bottom, 50)
            }
        }
        .frame(maxWidth: .infinity, minHeight: height, maxHeight: height, alignment: .bottomLeading)
        .overlay(alignment: .bottomTrailing) {
            HStack(spacing: 12) {
                ForEach(picks.indices, id: \.self) { i in
                    Button { at = i } label: { Circle().fill(i == at ? Look.amber : Look.quiet.opacity(0.6)).frame(width: 16, height: 16).padding(10) }
                        .buttonStyle(Ring(round: true))
                        .accessibilityLabel(picks[i].title)
                }
            }
            .padding(.trailing, 60).padding(.bottom, 56)
        }
        .clipped()
        .focusSection()
        .padding(.bottom, 20)
        .task(id: "\(picks.indices.contains(at) ? picks[at].id : 0) \(stage.closed)") {
            guard picks.indices.contains(at) else { return }
            if let d = try? await model.api.detail(picks[at].id) { detail = d }
        }
    }
}

struct BrowseView: View {
    let kind: String
    @Environment(AppModel.self) private var model
    @State private var tab = "Recommended"
    @State private var genre = ""
    @State private var only = ""
    @State private var order = "name"

    private var word: String { kind == "film" ? "films" : "shows" }

    var body: some View {
        let picks = Picks(titles: model.library.titles, kind: kind)
        Page {
            HStack(alignment: .center, spacing: 10) {
                Text(kind == "film" ? "Films" : "TV Shows").font(.system(size: 44, weight: .bold)).padding(.trailing, 24)
                ForEach(["Recommended", "Library"] + (kind == "film" ? ["Box sets"] : []) + ["Categories"], id: \.self) { t in
                    Button(t) { tab = t }.buttonStyle(TabLook(on: tab == t))
                }
                Spacer()
            }
            .padding(.horizontal, Look.edge)
            .focusSection()
            Rectangle().fill(Look.line).frame(height: 1).padding(.horizontal, Look.edge).padding(.bottom, 30)
            switch tab {
            case "Library": library(picks)
            case "Box sets": collections(picks)
            case "Categories": categories(picks)
            default: recommended(picks)
            }
        }
    }

    @ViewBuilder private func recommended(_ p: Picks) -> some View {
        ContinueShelf(kind: kind)
        PosterShelf(name: kind == "film" ? "Newest films" : "Newest TV", titles: p.newest)
        PosterShelf(name: kind == "film" ? "Latest releases" : "Latest shows", titles: p.latest)
        PosterShelf(name: kind == "film" ? "Highly rated films you haven't watched" : "Highly rated shows", titles: p.rated)
        if let c = p.collectionShelf { PosterShelf(name: (kind == "film" ? "Box set: " : "From ") + c.name, titles: Array(c.titles.prefix(20))) }
        ForEach(p.genreShelves(3), id: \.name) { g in PosterShelf(name: "\(g.name) \(word) to try", titles: g.titles) }
        SoonShelf(kind: kind)
    }

    private func shown(_ p: Picks) -> [Title] {
        let l = p.all.filter { (genre.isEmpty || $0.genres.contains(genre)) && (only.isEmpty || (only == "4k" ? $0.uhd > 0 : !$0.watched)) }
        switch order {
        case "new": return l.sorted { $0.added > $1.added }
        case "rating": return Picks.best(l)
        case "year": return l.sorted { ($0.year ?? 0) > ($1.year ?? 0) }
        default: return l
        }
    }

    @ViewBuilder private func library(_ p: Picks) -> some View {
        let l = shown(p)
        HStack(spacing: 20) {
            Text("All \(word)").font(Look.heading)
            Text("\(l.count)").font(Look.heading).foregroundStyle(Look.quiet)
            Spacer()
            choice(genre.isEmpty ? "All genres" : genre, $genre, [("", "All genres")] + p.genres.map { ($0.name, $0.name) })
            choice(only == "4k" ? "4K only" : only == "new" ? "Not watched" : "Everything", $only, [("", "Everything"), ("4k", "4K only")] + (kind == "film" ? [("new", "Not watched")] : []))
            choice("Sort", $order, [("name", "A to Z"), ("new", "Newest added"), ("year", "Release year"), ("rating", "Highest rated")])
        }
        .padding(.horizontal, Look.edge).padding(.bottom, 16)
        .focusSection()
        if l.isEmpty { Text("Nothing matches these filters.").foregroundStyle(Look.quiet).padding(Look.edge) }
        PosterGrid(titles: l)
    }

    private func choice(_ label: String, _ value: Binding<String>, _ options: [(String, String)]) -> some View {
        Choice(label: label, value: value, options: options)
    }

    private func film(_ l: [Title]) -> String { "/api/art/\(l.first?.id ?? 0)/poster" }

    @ViewBuilder private func collections(_ p: Picks) -> some View {
        let l = p.collections
        HStack(spacing: 16) {
            Text("Box sets").font(Look.heading)
            Text("\(l.count)").font(Look.heading).foregroundStyle(Look.quiet)
        }
        .padding(.horizontal, Look.edge).padding(.bottom, 10)
        LazyVGrid(columns: PosterGrid.columns, alignment: .leading, spacing: 34) {
            ForEach(l, id: \.name) { c in
                VStack(alignment: .leading, spacing: 13) {
                    NavigationLink(value: Route.group(kind: kind, name: c.name, collection: true)) {
                        Art(path: model.library.boxset(c.name) ?? film(c.titles), name: c.name, other: film(c.titles))
                            .frame(width: Poster.width, height: Poster.width * 1.5)
                            .overlay(alignment: .topTrailing) { Tag(text: "\(c.titles.count)") }
                    }
                    .buttonStyle(Ring())
                    .accessibilityLabel(c.name)
                    Under(name: c.name, sub: Picks.count(c.titles.count, kind))
                }
                .frame(width: Poster.width)
            }
        }
        .padding(.horizontal, Look.edge).padding(.top, 14)
        .focusSection()
    }

    @ViewBuilder private func categories(_ p: Picks) -> some View {
        LazyVGrid(columns: [GridItem(.adaptive(minimum: 350, maximum: 480), spacing: 26)], alignment: .leading, spacing: 30) {
            ForEach(p.genres, id: \.name) { g in
                NavigationLink(value: Route.group(kind: kind, name: g.name, collection: false)) {
                    Art(path: "/api/art/\(Picks.best(g.titles).first?.id ?? 0)/wide").frame(height: 200)
                        .overlay { LinearGradient(colors: [.clear, Look.back.opacity(0.92)], startPoint: .top, endPoint: .bottom) }
                        .overlay(alignment: .bottomLeading) { Under(name: g.name, sub: Picks.count(g.titles.count, kind)).padding(18) }
                }
                .buttonStyle(Ring())
            }
        }
        .padding(.horizontal, Look.edge).padding(.top, 8)
        .focusSection()
    }
}

/// A button that opens a list to pick from.
struct Choice: View {
    let label: String
    let value: Binding<String>
    let options: [(String, String)]
    var body: some View {
        Menu(label) {
            Picker(label, selection: value) { ForEach(options, id: \.0) { Text($0.1).tag($0.0) } }
        }
        .menuStyle(.button)
        .buttonStyle(Pill())
    }
}

struct SavedPoster: View {
    let item: Saved
    var body: some View {
        switch item {
        case .title(let t): Poster(title: t)
        case .soon(let s): SoonPoster(soon: s)
        }
    }
}

struct WatchlistView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let l = model.saved
        Page {
            HStack(spacing: 16) {
                Text("Watchlist")
                if !l.isEmpty { Text("\(l.count)").foregroundStyle(Look.quiet) }
            }
            .font(.system(size: 44, weight: .bold)).padding(.horizontal, Look.edge).padding(.bottom, 12)
            Text(l.isEmpty ? "Nothing here yet. Open a film or show and choose Add to watchlist." : "Films leave the list once you've watched them.")
                .font(.system(size: 26)).foregroundStyle(Look.quiet).padding(.horizontal, Look.edge).padding(.bottom, 20)
            LazyVGrid(columns: PosterGrid.columns, alignment: .leading, spacing: 34) { ForEach(l) { SavedPoster(item: $0) } }
                .padding(.horizontal, Look.edge).padding(.top, 14)
                .focusSection()
            let more = model.library.watchlistMore ?? []
            if !more.isEmpty {
                Text("From Discover, not in the library yet").font(.system(size: 30, weight: .semibold)).padding(.horizontal, Look.edge).padding(.top, 34)
                LazyVGrid(columns: PosterGrid.columns, alignment: .leading, spacing: 34) { ForEach(more) { PickPoster(pick: $0) } }
                    .padding(.horizontal, Look.edge).padding(.top, 14)
                    .focusSection()
            }
        }
    }
}

struct GroupView: View {
    let kind: String
    let name: String
    let collection: Bool
    @Environment(AppModel.self) private var model

    var body: some View {
        let p = Picks(titles: model.library.titles, kind: kind)
        let l = (collection ? p.collections : p.genres).first { $0.name == name }?.titles ?? []
        Page {
            HStack(spacing: 16) {
                Text(name)
                Text("\(l.count)").foregroundStyle(Look.quiet)
            }
            .font(.system(size: 44, weight: .bold)).padding(.horizontal, Look.edge).padding(.bottom, 20)
            PosterGrid(titles: collection ? l : Picks.best(l))
        }
    }
}

struct SearchView: View {
    @Environment(AppModel.self) private var model
    @State private var text = ""

    private var found: [Title] {
        let words = text.split(separator: " ").map(String.init)
        guard !words.isEmpty else { return [] }
        return Array(model.library.titles.filter { t in words.allSatisfy { w in t.title.localizedStandardContains(w) || String(t.year ?? 0) == w } }.prefix(100))
    }

    var body: some View {
        Page {
            TextField("Search films and TV shows", text: $text).frame(maxWidth: 900).padding(.horizontal, Look.edge).padding(.bottom, 26).focusSection()
            if found.isEmpty, !text.isEmpty { Text("Nothing found. Check the spelling, or try one word of the title.").foregroundStyle(Look.quiet).padding(Look.edge) }
            PosterGrid(titles: found)
        }
    }
}

struct PersonView: View {
    let name: String
    @Environment(AppModel.self) private var model
    @State private var page: PersonPage?

    var body: some View {
        let parts = page?.titles.filter { model.byID[$0.id] != nil } ?? []
        Page {
            HStack(spacing: 34) {
                Face(name: name, photo: page?.photo ?? "", size: 190)
                VStack(alignment: .leading, spacing: 8) {
                    Text(name).font(.system(size: 44, weight: .bold))
                    if page != nil { Text("\(parts.count) \(parts.count == 1 ? "title" : "titles") in your library").font(.system(size: 26)).foregroundStyle(Look.quiet) }
                }
            }
            .padding(.horizontal, Look.edge).padding(.bottom, 34)
            PosterGrid(titles: parts.compactMap { model.byID[$0.id] }, roles: Dictionary(parts.map { ($0.id, $0.role) }, uniquingKeysWith: { a, _ in a }))
        }
        .task { page = try? await model.api.person(name) }
    }
}

struct Face: View {
    let name: String
    let photo: String
    let size: CGFloat
    var body: some View {
        Art(path: photo, name: name.split(separator: " ").prefix(2).compactMap { $0.first.map { String($0) } }.joined()).frame(width: size, height: size).clipShape(Circle())
    }
}
