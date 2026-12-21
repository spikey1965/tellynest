import SwiftUI

/// What's coming: new episodes of your shows, films coming to cinemas and new series.
struct CalendarList: Decodable, Sendable {
    let items: [Entry]
    struct Entry: Decodable, Hashable, Identifiable, Sendable {
        let when: String
        let kind: String
        let id: Int?
        let title: String
        let sub: String
        let first: Bool
        let poster: String
        let pick: Pick?
        var key: String { "\(kind)\(id ?? 0)\(title)\(when)\(sub)" }
        var day: String { String(niceWhen(when).split(separator: " at ").first ?? "") }
    }
    enum CodingKeys: String, CodingKey { case items }
}

struct CalendarView: View {
    @Environment(AppModel.self) private var model
    @State private var list: CalendarList?
    @State private var problem: String?

    var body: some View {
        Page {
            Text("Calendar").font(.system(size: 44, weight: .bold)).padding(.horizontal, Look.edge).padding(.bottom, 12)
            if let l = list {
                if l.items.isEmpty { Text("Nothing coming up in the next few weeks.").foregroundStyle(Look.quiet).padding(.horizontal, Look.edge) }
                ForEach(days(l.items), id: \.0) { day, entries in
                    Shelf(name: day.prefix(1).uppercased() + day.dropFirst()) { ForEach(entries, id: \.key) { CalendarPoster(entry: $0) } }
                }
            } else {
                Text(problem ?? "Looking…").font(.system(size: 30)).foregroundStyle(Look.quiet).padding(.horizontal, Look.edge)
            }
        }
        .task { do { list = try await model.api.calendar() } catch { problem = AppModel.why(error) } }
    }

    private func days(_ l: [CalendarList.Entry]) -> [(String, [CalendarList.Entry])] {
        var out: [(String, [CalendarList.Entry])] = []
        for e in l {
            if let i = out.firstIndex(where: { $0.0 == e.day }) { out[i].1.append(e) } else { out.append((e.day, [e])) }
        }
        return out
    }
}

struct CalendarPoster: View {
    let entry: CalendarList.Entry
    @Environment(AppModel.self) private var model
    var body: some View {
        VStack(alignment: .leading, spacing: 13) {
            NavigationLink(value: route) {
                Art(path: entry.poster, name: entry.title).frame(width: Poster.width, height: Poster.width * 1.5)
                    .overlay(alignment: .topLeading) { if entry.first { Tag(text: entry.kind == "film" ? "Film" : entry.kind == "show" ? "New series" : "New season") } }
            }
            .buttonStyle(Ring())
            .accessibilityLabel(entry.title)
            Under(name: entry.title, sub: entry.sub + (entry.when.count > 10 ? "  ·  " + (niceWhen(entry.when).components(separatedBy: " at ").last ?? "") : ""))
        }
        .frame(width: Poster.width)
    }
    private var route: Route? {
        if let id = entry.id, let t = model.byID[id] { return .title(t) }
        if let p = entry.pick { return .pick(p, false) }
        return nil
    }
}
