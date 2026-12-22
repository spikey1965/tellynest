import SwiftUI

/// Something to play, handed to the full-screen player.
struct Playing: Identifiable {
    let id = UUID()
    let detail: Detail
    let item: Item
    let file: MediaFile
    let from: Double
    var trailer = false
    var about: String?

    static func recording(_ r: Recording, from: Double) -> Playing {
        let i = Item(season: 0, ep: 0, epEnd: nil, title: "", overview: "", files: [r.file], pos: r.pos, dur: r.dur, done: r.seen)
        return Playing(detail: r.asDetail, item: i, file: r.file, from: from, about: r.chname + ", " + friendlyDay(r.start))
    }

    static func clip(_ d: Detail, _ file: Int) -> Playing {
        let f = MediaFile(id: file, label: "", uhd: 0)
        return Playing(detail: d, item: Item(season: 0, ep: 0, epEnd: nil, title: "", overview: "", files: [f], pos: 0, dur: 0, done: false), file: f, from: 0, trailer: true)
    }
}

struct Hero<Buttons: View>: View {
    let id: Int
    let title: String
    let facts: String
    let overview: String
    var extra = ""
    @ViewBuilder let buttons: Buttons

    var body: some View {
        HStack(alignment: .top, spacing: 44) {
            Art(path: "/api/art/\(id)/poster", name: title).frame(width: 320, height: 480).clipShape(RoundedRectangle(cornerRadius: 12))
            VStack(alignment: .leading, spacing: 18) {
                Text(title).font(.system(size: 48, weight: .bold)).lineLimit(2).minimumScaleFactor(0.7)
                Text(facts).foregroundStyle(Look.quiet)
                Text(overview.isEmpty ? "No description yet." : overview).lineLimit(7).frame(maxWidth: 980, alignment: .leading)
                if !extra.isEmpty { Text(extra).foregroundStyle(Look.quiet) }
                HStack(spacing: 22) { buttons }.padding(.top, 14)
            }
            .font(.system(size: 27))
            Spacer(minLength: 0)
        }
        .padding(.horizontal, Look.edge).padding(.bottom, 44)
        .focusSection()
    }
}

struct TitleView: View {
    let id: Int
    let name: String
    @Environment(AppModel.self) private var model
    @Environment(Stage.self) private var stage
    @State private var detail: Detail?
    @State private var problem: String?
    @State private var season: Int?
    @State private var reading: Detail.Review?
    @State private var asking = false
    @State private var downloading: Badge?          // server 0.49

    var body: some View {
        Page {
            if let d = detail {
                Hero(id: d.id, title: d.title, facts: d.facts, overview: d.overview, extra: [d.scoreLine, d.nextLine, d.directors.isEmpty ? "" : "Directed by " + d.directors.joined(separator: ", ")].filter { !$0.isEmpty }.joined(separator: "\n")) {
                    if let i = d.next(model.resume(d.id)) { buttons(d, i) }
                }
                if d.isShow { episodes(d) }
                people(d)
                reviews("Latest reviews", d.latest)
                reviews("Critics' reviews", d.reviews)
                if !d.extras.isEmpty {
                    Shelf(name: "Extras") {
                        ForEach(d.extras) { x in WideCard(path: "/api/art/\(d.id)/wide", name: x.name, sub: d.title) { stage.showing = .video(.clip(d, x.id)) } }
                    }
                }
                PosterShelf(name: d.isShow ? "Similar shows" : "Similar films", titles: d.similar.compactMap { model.byID[$0] })
            } else {
                Text(problem ?? name).font(.system(size: 44, weight: .bold)).padding(Look.edge)
            }
        }
        .task(id: stage.closed) { await load() }
        .fullScreenCover(item: Binding(get: { reading.map(Reading.init) }, set: { reading = $0?.review })) { r in ReviewPage(review: r.review) }
    }

    private struct Reading: Identifiable { let review: Detail.Review; var id: Detail.Review { review } }

    private func load() async {
        do {
            let d = try await model.api.detail(id)
            detail = d
            downloading = (try? await model.api.downloads())?.byId[String(id)]
            if season == nil { season = d.next(model.resume(d.id))?.season ?? d.seasons.first }
        } catch { if detail == nil { problem = AppModel.why(error) } }
    }

    private func play(_ d: Detail, _ i: Item, _ f: MediaFile? = nil, from: Double? = nil) {
        guard let file = f ?? i.files.first else { return }
        stage.showing = .video(Playing(detail: d, item: i, file: file, from: from ?? (i.started ? i.pos : 0)))
    }

    @ViewBuilder private func buttons(_ d: Detail, _ i: Item) -> some View {
        VStack(alignment: .leading, spacing: 20) {
            HStack(spacing: 22) {
                watching(d, i)
                if !d.isShow { markButton(d, i) }
            }
            HStack(spacing: 22) {
                SaveButton(id: d.id)
                ListButton(id: d.id)
                if !d.isShow { problemMenu(i).menuStyle(.button).buttonStyle(Pill()) }
                if d.isShow {
                    Menu("Whole show") {
                        Button("Mark watched") { markAll(d, true) }
                        Button("Mark unwatched") { asking = true }
                    }
                    .menuStyle(.button).buttonStyle(Pill())
                }
            }
            .confirmationDialog("Mark all of \(d.title) as unwatched?", isPresented: $asking, titleVisibility: .visible) {
                Button("Mark unwatched", role: .destructive) { markAll(d, false) }
            }
            if let b = downloading {
                Label(b.said + (b.state == "downloading" ? " (\(Int(b.pct))%)" : ""), systemImage: b.state == "downloading" ? "arrow.down.circle" : "clock")
                    .font(.system(size: 24)).foregroundStyle(Look.amber)
            }
        }
    }

    /// "Something's wrong": goes to the admin, who can fix it (server 0.50)
    private func problemMenu(_ i: Item) -> some View {
        Menu("Something's wrong") {
            ForEach(problemReasons, id: \.key) { r in
                Button(r.name) {
                    guard let f = i.files.first else { return }
                    Task {
                        do { try await model.api.report(file: f.id, reason: r.key); stage.say("Thanks. It's been passed on, and you'll hear when it's fixed.") } catch { stage.say(AppModel.why(error)) }
                    }
                }
            }
        }
    }

    @ViewBuilder private func watching(_ d: Detail, _ i: Item) -> some View {
        Button(d.playLabel(i)) { play(d, i) }.buttonStyle(Pill(main: true))
        if let t = d.extras.first(where: { $0.name == "Trailer" }) { Button("Trailer") { stage.showing = .video(.clip(d, t.id)) }.buttonStyle(Pill()) }
        if i.started { Button("Start again") { play(d, i, from: 0) }.buttonStyle(Pill()) }
        if i.files.count > 1 {
            Menu("Version") { ForEach(i.files) { f in Button((f.uhd > 0 ? "4K · " : "") + f.label) { play(d, i, f) } } }.menuStyle(.button).buttonStyle(Pill())
        }
    }

    /// "✓ Mark watched", or "✓ Watched" in amber once it is: press again to undo
    private func markButton(_ d: Detail, _ i: Item) -> some View {
        Button { mark(d, i) } label: { Label(i.done ? "Watched" : "Mark watched", systemImage: i.done ? "checkmark.circle.fill" : "checkmark") }
            .buttonStyle(Pill(main: i.done))
            .accessibilityHint(i.done ? "Marks it unwatched" : "Marks it watched")
    }

    private func markAll(_ d: Detail, _ done: Bool) {
        Task {
            do { try await model.api.watchedAll(d.id, done); try await model.reload(); await load() } catch { stage.say(AppModel.why(error)) }
        }
    }
    private func mark(_ d: Detail, _ i: Item) {
        Task { try? await model.api.watched(d.id, i, !i.done); try? await model.reload(); await load() }
    }

    /// Season cards from the server, or plain ones made here for an older server.
    private func cards(_ d: Detail) -> [Detail.SeasonCard] {
        if let c = d.seasonCards { return c }
        var out: [Detail.SeasonCard] = []
        for n in d.seasons {
            let eps: Int = d.items.filter { $0.season == n }.count
            out.append(Detail.SeasonCard(season: n, eps: eps, watched: 0, poster: "/api/art/\(d.id)/poster"))
        }
        return out
    }

    @ViewBuilder private func episodes(_ d: Detail) -> some View {
        if d.seasons.count > 1 {
            ScrollView(.horizontal, showsIndicators: false) {
                LazyHStack(alignment: .top, spacing: 26) {
                    ForEach(cards(d), id: \.season) { c in
                        SeasonPoster(card: c, on: season == c.season) { season = c.season }
                    }
                }
                .padding(.horizontal, Look.edge).padding(.vertical, 20)
            }
            .focusSection()
        }
        Text(season == 0 ? "Specials" : "Season \(season ?? 1)").font(.system(size: 34, weight: .bold)).padding(.horizontal, Look.edge).padding(.top, 10)
        LazyVStack(spacing: 14) {
            ForEach(d.items.filter { $0.season == season }) { i in
                HStack(alignment: .center, spacing: 24) {
                    Button { play(d, i) } label: { row(i) }
                        .buttonStyle(RowLook())
                        .contextMenu {
                            Button(i.done ? "Mark unwatched" : "Mark watched") { mark(d, i) }
                            problemMenu(i)
                        }
                    markButton(d, i)
                }
                .focusSection()
            }
        }
        .padding(.horizontal, Look.edge).padding(.top, 14).padding(.bottom, 44)
        .focusSection()
    }

    private func row(_ i: Item) -> some View {
        HStack(alignment: .top, spacing: 24) {
            Text("\(i.ep)" + ((i.epEnd ?? 0) > i.ep ? "–\(i.epEnd ?? 0)" : "")).font(.system(size: 30, weight: .bold)).foregroundStyle(Look.quiet).frame(width: 70, alignment: .leading)
            Art(path: i.still ?? "", name: i.title).frame(width: 300, height: 169).clipShape(RoundedRectangle(cornerRadius: 10))
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 16) {
                    Text(i.title.isEmpty ? "Episode \(i.ep)" : i.title).font(.system(size: 27, weight: .semibold))
                    if i.done { Text("Watched").font(Look.small).foregroundStyle(Look.quiet) }
                }
                if !i.overview.isEmpty { Text(i.overview).font(.system(size: 23)).foregroundStyle(Look.quiet).lineLimit(2) }
                if i.started, i.dur > 0 { ProgressView(value: min(1, i.pos / i.dur)).tint(Look.amber).frame(maxWidth: 300) }
            }
            Spacer(minLength: 0)
        }
        .multilineTextAlignment(.leading)
    }

    @ViewBuilder private func people(_ d: Detail) -> some View {
        if !d.cast.isEmpty {
            Shelf(name: d.isShow ? "Cast" : "Actors") {
                ForEach(Array(d.cast.enumerated()), id: \.offset) { _, p in
                    VStack(spacing: 12) {
                        NavigationLink(value: Route.person(p.name)) { Face(name: p.name, photo: p.photo, size: 160) }.buttonStyle(Ring(round: true)).accessibilityLabel(p.name)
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

    @ViewBuilder private func reviews(_ name: String, _ list: [Detail.Review]) -> some View {
        if !list.isEmpty {
            Shelf(name: name) {
                ForEach(Array(list.enumerated()), id: \.offset) { _, r in
                    Button { reading = r } label: {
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
}

/// Puts something on the watchlist, or takes it off.
struct SaveButton: View {
    let id: Int
    @Environment(AppModel.self) private var model
    @Environment(Stage.self) private var stage
    var body: some View {
        if model.library.watchlist != nil {
            Button(model.isSaved(id) ? "Remove from watchlist" : "Add to watchlist") { Task { stage.say(await model.toggleSaved(id)) } }.buttonStyle(Pill())
        }
    }
}

/// Add to one of this person's own lists, take it out, or start a new list with it.
struct ListButton: View {
    let id: Int
    @Environment(AppModel.self) private var model
    @Environment(Stage.self) private var stage
    @State private var naming = false
    @State private var name = ""
    var body: some View {
        if let lists = model.library.lists {
            Menu("Add to list") {
                ForEach(lists) { l in
                    Button { Task { stage.say(await model.list(id, in: l)) } } label: {
                        Label(l.name, systemImage: l.items.contains(id) ? "checkmark.circle.fill" : "circle")
                    }
                }
                Button { naming = true } label: { Label("New list…", systemImage: "plus") }
            }
            .menuStyle(.button).buttonStyle(Pill())
            .alert("New list", isPresented: $naming) {
                TextField("Name", text: $name)
                Button("Make it") {
                    let n = name.trimmingCharacters(in: .whitespaces)
                    name = ""
                    if !n.isEmpty { Task { stage.say(await model.list(id, in: nil, newName: n)) } }
                }
                Button("Cancel", role: .cancel) { name = "" }
            }
        }
    }
}

struct ReviewHead: View {
    let review: Detail.Review
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(review.by).font(Look.name)
            Text(review.about).font(Look.small).foregroundStyle(Look.quiet)
            if let good = review.good { Text(good ? "Positive" : "Negative").font(Look.small).foregroundStyle(good ? Color(red: 0.49, green: 0.85, blue: 0.6) : Color(red: 1, green: 0.62, blue: 0.54)) }
        }
    }
}

/// The whole review. Back closes it.
struct ReviewPage: View {
    let review: Detail.Review
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ZStack {
            Look.back.ignoresSafeArea()
            VStack(alignment: .leading, spacing: 30) {
                ReviewHead(review: review)
                Text(review.text).font(.system(size: 32)).minimumScaleFactor(0.5)
                Button("Close") { dismiss() }.buttonStyle(Pill())
            }
            .frame(maxWidth: 1400, maxHeight: 900, alignment: .leading)
        }
        .foregroundStyle(Look.text)
    }
}

struct SoonView: View {
    let soon: Soon
    @Environment(Stage.self) private var stage

    var body: some View {
        Page {
            Hero(id: soon.id, title: soon.title, facts: soon.facts, overview: soon.overview, extra: soon.when().isEmpty ? "No release date yet" : soon.when().joined(separator: "  ·  ")) {
                Button("Play trailer") { stage.showing = .video(.clip(soon.asDetail, soon.file)) }.buttonStyle(Pill(main: true))
                SaveButton(id: soon.id)
            }
        }
    }
}

/// One season of a show, with its own poster when there is one.
struct SeasonPoster: View {
    let card: Detail.SeasonCard
    let on: Bool
    let pick: () -> Void
    private var name: String { card.season == 0 ? "Specials" : "Season \(card.season)" }
    var body: some View {
        VStack(alignment: .leading, spacing: 13) {
            Button(action: pick) {
                Art(path: card.poster, name: name).frame(width: 180, height: 270)
                    .overlay { if on { RoundedRectangle(cornerRadius: 12).stroke(Look.amber, lineWidth: 5) } }
                    .overlay(alignment: .topLeading) { if card.watched > 0 && card.watched == card.eps { Tag(text: "Watched") } }
            }
            .buttonStyle(Ring())
            .accessibilityLabel(name)
            Under(name: name, sub: card.eps == 1 ? "1 episode" : "\(card.eps) episodes")
        }
        .frame(width: 180)
    }
}
