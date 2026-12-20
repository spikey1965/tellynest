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

struct DiscoverView: View {
    @Environment(AppModel.self) private var model
    @State private var found: Discover?
    @State private var problem: String?

    var body: some View {
        Page {
            Text("Discover").font(.system(size: 44, weight: .bold)).padding(.horizontal, Look.edge).padding(.bottom, 12)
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

struct PickView: View {
    @State var pick: Pick
    let mayRequest: Bool
    @Environment(AppModel.self) private var model
    @Environment(Stage.self) private var stage
    @State private var said = ""

    var body: some View {
        Page {
            HStack(alignment: .top, spacing: 44) {
                Art(path: pick.poster, name: pick.title).frame(width: 320, height: 480).clipShape(RoundedRectangle(cornerRadius: 12))
                VStack(alignment: .leading, spacing: 18) {
                    Text(pick.title).font(.system(size: 48, weight: .bold)).lineLimit(2).minimumScaleFactor(0.7)
                    Text(pick.facts).foregroundStyle(Look.quiet)
                    if !pick.when.isEmpty { Text(pick.when).foregroundStyle(Look.quiet) }
                    Text(pick.overview.isEmpty ? "No description yet." : pick.overview).lineLimit(7).frame(maxWidth: 980, alignment: .leading)
                    if !pick.cast.isEmpty { Text("Starring " + pick.cast.prefix(6).map(\.name).joined(separator: ", ")).foregroundStyle(Look.quiet).lineLimit(2) }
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
        }
    }

    private func ask() {
        Task {
            do {
                let r = try await model.api.ask(pick.key)
                pick.request = Pick.Asked(state: r.state, said: r.said)
                said = r.said + ". It reaches Seerr within a minute."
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
