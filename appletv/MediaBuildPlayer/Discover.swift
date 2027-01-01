import SwiftUI

/// The latest films and series, whether they're in the library or not. The NAS makes the lists each morning.
struct Discover: Decodable, Sendable {
    let rows: [Row]
    let mayRequest: Bool
    struct Row: Decodable, Sendable, Identifiable {
        let name: String
        let items: [Pick]
        var id: String { name }
    }
}

struct Pick: Decodable, Hashable, Identifiable, Sendable {
    let key: String
    let kind: String
    let title: String
    let year: Int?
    let overview: String
    let genres: [String]
    let rating: Double?
    let cert: String?
    let runtime: Int?
    let cinema: String?
    let home: String?
    let seasons: Int?
    let latest: String?
    let network: String?
    let cast: [Person]
    let poster: String
    let inLibrary: Int?
    var saved: Bool?
    var request: Asked?
    var id: String { key }

    struct Person: Decodable, Hashable, Sendable { let name: String }
    struct Asked: Decodable, Hashable, Sendable {
        let state: String
        let said: String
        var note: String?
    }
    enum CodingKeys: String, CodingKey {
        case key, kind, title, year, overview, genres, rating, cert, runtime, cinema, home, seasons, latest, network, cast, poster, saved, request
        case inLibrary = "id"
    }

    var facts: String {
        [year.map { String($0) }, cert.flatMap { $0.isEmpty ? nil : $0 }, kind == "film" ? runtime.map { "\($0) min" } : seasons.map { $0 == 1 ? "1 season" : "\($0) seasons" },
         rating.map { "★ " + String(format: "%.1f", $0) }, genres.isEmpty ? nil : genres.joined(separator: ", ")].compactMap { $0 }.joined(separator: "  ·  ")
    }
    var when: String {
        func nice(_ d: String) -> String { shortDate(String(d.prefix(10)), year: true) }
        let parts: [String?] = kind == "film"
            ? [cinema.flatMap { $0.isEmpty ? nil : "In cinemas " + nice($0) }, home.flatMap { $0.isEmpty ? nil : "To stream or buy " + nice($0) }]
            : [network.flatMap { $0.isEmpty ? nil : $0 }, latest.flatMap { $0.isEmpty ? nil : "Latest: " + $0 }]
        return parts.compactMap { $0 }.joined(separator: "  ·  ")
    }
}

/// One answer from the search of every film and series (server 0.76). Its page is fetched when it's opened.
struct FoundPick: Decodable, Hashable, Identifiable, Sendable {
    let ref: String
    let kind: String
    let title: String
    let year: Int?
    let poster: String                  // a path at TMDB, not at the player
    let inLibrary: Int?
    let state: String
    var id: String { ref }
    enum CodingKeys: String, CodingKey {
        case ref, kind, title, year, poster, state
        case inLibrary = "id"
    }
    /// The whole address: a path on its own would go to the player, with the key
    var picture: String { poster.hasPrefix("/") ? "https://image.tmdb.org/t/p/w342" + poster : "" }
    var sub: String { [year.map { String($0) }, kind == "show" ? "Series" : "Film"].compactMap { $0 }.joined(separator: "  ·  ") }
}

struct DiscoverView: View {
    @Environment(AppModel.self) private var model
    @State private var found: Discover?
    @State private var problem: String?
    @State private var query = ""
    @State private var hits: [FoundPick]?
    @State private var searching = false
    @State private var wrong: String?

    var body: some View {
        Page {
            Text("Discover").font(.system(size: 44, weight: .bold)).padding(.horizontal, Look.edge).padding(.bottom, 12)
            search
            if let hits { results(hits) }
            if let d = found {
                if d.rows.isEmpty { Text("Nothing here yet. Discover fills in each morning.").foregroundStyle(Look.quiet).padding(.horizontal, Look.edge) }
                ForEach(d.rows) { r in
                    Shelf(name: r.name) { ForEach(r.items) { PickPoster(pick: $0, mayRequest: d.mayRequest) } }
                }
            } else {
                Text(problem ?? "Looking…").font(.system(size: 30)).foregroundStyle(Look.quiet).padding(.horizontal, Look.edge)
            }
        }
        .task { await load() }
    }

    // ---------- any film or series, in the library or not ----------
    private var search: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 22) {
                TextField("Search any film or series", text: $query)
                    .onSubmit { find() }
                    .frame(maxWidth: 1000)
                if searching { ProgressView() }
                if hits != nil || wrong != nil { Button("Clear") { query = ""; hits = nil; wrong = nil }.buttonStyle(Pill()) }
            }
            if let wrong { Text(wrong).font(Look.small).foregroundStyle(Look.amber) }
        }
        .padding(.horizontal, Look.edge).padding(.bottom, 26)
        .focusSection()
    }

    @ViewBuilder private func results(_ l: [FoundPick]) -> some View {
        if l.isEmpty {
            Text("Nothing found. Check the spelling, or try fewer words.").foregroundStyle(Look.quiet).padding(.horizontal, Look.edge).padding(.bottom, 34)
        } else {
            Shelf(name: "Search results") { ForEach(l) { FoundPoster(found: $0) } }
        }
    }

    private func find() {
        let q = query.trimmingCharacters(in: .whitespaces)
        guard !searching else { return }
        guard q.count >= 2 else { wrong = "Type 2 letters or more."; hits = nil; return }
        wrong = nil
        searching = true
        Task {
            do { hits = try await model.api.discoverSearch(q) } catch { wrong = AppModel.why(error); hits = nil }
            searching = false
        }
    }

    private func load() async {
        do { found = try await model.api.discover() } catch { problem = AppModel.why(error) }
    }
}

struct PickPoster: View {
    let pick: Pick
    var mayRequest = false
    var body: some View {
        VStack(alignment: .leading, spacing: 13) {
            NavigationLink(value: Route.pick(pick, mayRequest)) {
                Art(path: pick.poster, name: pick.title).frame(width: Poster.width, height: Poster.width * 1.5)
                    .overlay(alignment: .topLeading) {
                        if pick.inLibrary != nil { Tag(text: "In library") } else if pick.request != nil { Tag(text: "Requested") }
                    }
            }
            .buttonStyle(Ring())
            .accessibilityLabel(pick.title)
            Under(name: pick.title, sub: [pick.year.map { String($0) }, pick.kind == "show" ? "Series" : "Film"].compactMap { $0 }.joined(separator: "  ·  "))
        }
        .frame(width: Poster.width)
    }
}

struct FoundPoster: View {
    let found: FoundPick
    var body: some View {
        VStack(alignment: .leading, spacing: 13) {
            NavigationLink(value: Route.lookup(found)) {
                Art(path: found.picture, name: found.title).frame(width: Poster.width, height: Poster.width * 1.5)
                    .overlay(alignment: .topLeading) {
                        if found.inLibrary != nil { Tag(text: "In library") } else if !found.state.isEmpty { Tag(text: "Requested") }
                    }
            }
            .buttonStyle(Ring())
            .accessibilityLabel(found.title)
            Under(name: found.title, sub: found.sub)
        }
        .frame(width: Poster.width)
    }
}

/// Fetches the page of something found by the search
struct LookupView: View {
    let found: FoundPick
    @Environment(AppModel.self) private var model
    @State private var pick: Pick?
    @State private var problem: String?

    var body: some View {
        if let pick {
            PickView(pick: pick, mayRequest: false)
        } else {
            Page {
                Text(found.title).font(.system(size: 48, weight: .bold)).padding(.horizontal, Look.edge).padding(.bottom, 18)
                if let problem {
                    Text(problem).font(.system(size: 28)).padding(.horizontal, Look.edge).padding(.bottom, 16)
                    Button("Try again") { Task { await load() } }.buttonStyle(Pill(main: true)).padding(.horizontal, Look.edge)
                } else {
                    HStack(spacing: 18) { ProgressView(); Text("Getting the details…").foregroundStyle(Look.quiet) }.padding(.horizontal, Look.edge)
                }
            }
            .task { await load() }
        }
    }

    private func load() async {
        problem = nil
        do { pick = try await model.api.discoverTitle(found.ref) } catch { if !Task.isCancelled { problem = AppModel.why(error) } }
    }
}

struct PickView: View {
    @State var pick: Pick
    let mayRequest: Bool
    @Environment(AppModel.self) private var model
    @Environment(Stage.self) private var stage
    @State private var said = ""
    @State private var more: PickMore?
    @State private var reading: Reading?
    private struct Reading: Identifiable { let review: Detail.Review; var id: Detail.Review { review } }

    var body: some View {
        Page {
            HStack(alignment: .top, spacing: 44) {
                Art(path: pick.poster, name: pick.title).frame(width: 320, height: 480).clipShape(RoundedRectangle(cornerRadius: 12))
                VStack(alignment: .leading, spacing: 18) {
                    Text(pick.title).font(.system(size: 48, weight: .bold)).lineLimit(2).minimumScaleFactor(0.7)
                    Text(pick.facts).foregroundStyle(Look.quiet)
                    if !pick.when.isEmpty { Text(pick.when).foregroundStyle(Look.quiet) }
                    Text(pick.overview.isEmpty ? "No description yet." : pick.overview).lineLimit(7).frame(maxWidth: 980, alignment: .leading)
                    if let s = more.map({ Detail.line($0.scores) }), !s.isEmpty { Text(s).font(.system(size: 25, weight: .semibold)).lineLimit(1) }
                    if !pick.cast.isEmpty, more?.cast.isEmpty ?? true { Text("Starring " + pick.cast.prefix(6).map(\.name).joined(separator: ", ")).foregroundStyle(Look.quiet).lineLimit(2) }
                    HStack(spacing: 22) {
                        if let id = pick.inLibrary, let t = model.byID[id] {
                            NavigationLink("Play", value: Route.title(t)).buttonStyle(Pill(main: true))
                        } else if pick.inLibrary == nil, mayRequest && (pick.request == nil || pick.request?.state == "failed") {
                            Button("Request") { ask() }.buttonStyle(Pill(main: true))
                        }
                        Button(pick.saved == true ? "Remove from watchlist" : "Add to watchlist") { keep() }.buttonStyle(Pill())
                    }
                    .padding(.top, 14)
                    let status = said.isEmpty ? (pick.request.map { $0.said + (($0.note ?? "").isEmpty ? "" : ": " + ($0.note ?? "")) } ?? "") : said
                    if !status.isEmpty { Text(status).foregroundStyle(Look.quiet) }
                }
                .font(.system(size: 27))
                Spacer(minLength: 0)
            }
            .padding(.horizontal, Look.edge).padding(.bottom, 44)
            .focusSection()
            if let more {
                stars(more.cast)
                reviews(more.latest)
            }
        }
        .task { if more == nil { more = try? await model.api.discoverMore(pick.key) } }          // a server before 0.76.0-beta4 doesn't have it: the page stays as it was
        .fullScreenCover(item: $reading) { r in ReviewPage(review: r.review) }
    }

    @ViewBuilder private func stars(_ l: [PickMore.Star]) -> some View {
        if !l.isEmpty {
            Shelf(name: pick.kind == "show" ? "Cast" : "Actors") {
                ForEach(Array(l.enumerated()), id: \.offset) { _, p in
                    VStack(spacing: 12) {
                        if p.known {
                            NavigationLink(value: Route.person(p.name)) { Face(name: p.name, photo: p.photo, size: 160) }.buttonStyle(Ring(round: true)).accessibilityLabel(p.name)
                        } else {
                            Button { stage.say("Nothing else with \(p.name) in your library.") } label: { Face(name: p.name, photo: p.photo, size: 160) }.buttonStyle(Ring(round: true)).accessibilityLabel(p.name)
                        }
                        VStack(spacing: 3) {
                            Text(p.name).font(Look.name).lineLimit(2)
                            Text(p.role).font(Look.small).foregroundStyle(Look.quiet).lineLimit(1)
                        }
                        .multilineTextAlignment(.center)
                    }
                    .frame(width: 206)
                }
            }
        }
    }

    @ViewBuilder private func reviews(_ l: [Detail.Review]) -> some View {
        if !l.isEmpty {
            Shelf(name: "Reviews") {
                ForEach(Array(l.enumerated()), id: \.offset) { _, r in
                    Button { reading = Reading(review: r) } label: {
                        VStack(alignment: .leading, spacing: 10) {
                            ReviewHead(review: r)
                            Text(r.text).font(.system(size: 23)).lineLimit(8)
                            Spacer(minLength: 0)
                        }
                        .multilineTextAlignment(.leading)
                        .padding(22)
                        .frame(width: 440, height: 400, alignment: .topLeading)
                        .background(Look.panel)
                    }
                    .buttonStyle(Ring())
                }
            }
        }
    }

    private func ask() {
        Task {
            do {
                let r = try await model.api.ask(pick.key)
                pick.request = Pick.Asked(state: r.state, said: r.said)
                said = r.said + "."
            } catch { stage.say(AppModel.why(error)) }
        }
    }

    private func keep() {
        let on = pick.saved != true
        Task {
            do {
                try await model.api.keepPick(pick.key, on)
                pick.saved = on
                try? await model.reload()
                stage.say(on ? "Added to your watchlist." : "Removed from your watchlist.")
            } catch { stage.say(AppModel.why(error)) }
        }
    }
}
