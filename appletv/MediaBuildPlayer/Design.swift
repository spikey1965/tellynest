import SwiftUI
import UIKit

/// The website's colours, with everything a little bigger for a sofa.
enum Look {
    static let back = Color(red: 17 / 255, green: 21 / 255, blue: 28 / 255)
    static let panel = Color(red: 26 / 255, green: 32 / 255, blue: 42 / 255)
    static let raised = Color(red: 43 / 255, green: 52 / 255, blue: 66 / 255)
    static let line = Color(red: 43 / 255, green: 52 / 255, blue: 66 / 255)
    static let text = Color(red: 238 / 255, green: 241 / 255, blue: 245 / 255)
    static let quiet = Color(red: 163 / 255, green: 173 / 255, blue: 187 / 255)
    static let amber = Color(red: 240 / 255, green: 166 / 255, blue: 58 / 255)
    static let menu: CGFloat = 330
    static let edge: CGFloat = 46
    static let heading = Font.system(size: 32, weight: .bold)
    static let name = Font.system(size: 24, weight: .semibold)
    static let small = Font.system(size: 21)
}

/// Pictures: an orange ring when it's the one you're on.
struct Ring: ButtonStyle {
    var round = false
    func makeBody(configuration: Configuration) -> some View { Drawn(configuration: configuration, round: round) }

    private struct Drawn: View {
        let configuration: ButtonStyleConfiguration
        let round: Bool
        @Environment(\.isFocused) private var focused

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: round ? 500 : 12)
            configuration.label
                .clipShape(shape)
                .overlay { shape.inset(by: -5).stroke(focused ? Look.amber : .clear, lineWidth: 5) }
                .scaleEffect(configuration.isPressed ? 0.98 : focused ? 1.05 : 1)
                .animation(.easeOut(duration: 0.15), value: focused)
        }
    }
}

struct Pill: ButtonStyle {
    var main = false
    func makeBody(configuration: Configuration) -> some View { Drawn(configuration: configuration, main: main) }

    private struct Drawn: View {
        let configuration: ButtonStyleConfiguration
        let main: Bool
        @Environment(\.isFocused) private var focused

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: 12)
            configuration.label
                .font(.system(size: 27, weight: .semibold))
                .lineLimit(1)
                .foregroundStyle(main ? Look.back : Look.text)
                .padding(.horizontal, 28).padding(.vertical, 16)
                .background(main ? Look.amber : focused ? Look.raised : Look.panel, in: shape)
                .overlay { shape.inset(by: -5).stroke(!focused ? Color.clear : main ? Look.text : Look.amber, lineWidth: 4) }
                .opacity(configuration.isPressed ? 0.8 : 1)
        }
    }
}

struct MenuItem: ButtonStyle {
    let on: Bool
    func makeBody(configuration: Configuration) -> some View { Drawn(configuration: configuration, on: on) }

    private struct Drawn: View {
        let configuration: ButtonStyleConfiguration
        let on: Bool
        @Environment(\.isFocused) private var focused

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: 12)
            configuration.label
                .font(.system(size: 28, weight: on ? .semibold : .regular))
                .foregroundStyle(on || focused ? Look.text : Look.quiet)
                .padding(.horizontal, 14).padding(.vertical, 16)
                .background(focused ? Look.raised : on ? Look.panel : .clear, in: shape)
                .overlay { shape.stroke(focused ? Look.amber : .clear, lineWidth: 4) }
        }
    }
}

/// Recommended, Library, Collections, Categories: underlined in orange.
struct TabLook: ButtonStyle {
    let on: Bool
    func makeBody(configuration: Configuration) -> some View { Drawn(configuration: configuration, on: on) }

    private struct Drawn: View {
        let configuration: ButtonStyleConfiguration
        let on: Bool
        @Environment(\.isFocused) private var focused

        var body: some View {
            configuration.label
                .font(.system(size: 27, weight: on ? .semibold : .regular))
                .foregroundStyle(on || focused ? Look.text : Look.quiet)
                .padding(.horizontal, 20).padding(.vertical, 14)
                .background(focused ? Look.raised : .clear, in: RoundedRectangle(cornerRadius: 10))
                .overlay(alignment: .bottom) { Rectangle().fill(on ? Look.amber : .clear).frame(height: 4) }
        }
    }
}

/// A line in a list: episodes and channels.
struct RowLook: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View { Drawn(configuration: configuration) }

    private struct Drawn: View {
        let configuration: ButtonStyleConfiguration
        @Environment(\.isFocused) private var focused

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: 12)
            configuration.label
                .padding(.horizontal, 22).padding(.vertical, 18)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(focused ? Look.raised : Look.panel.opacity(0.6), in: shape)
                .overlay { shape.stroke(focused ? Look.amber : .clear, lineWidth: 4) }
        }
    }
}

/// A picture. The ones from the player need the key, so AsyncImage can't fetch them.
struct Art: View {
    let path: String
    var name = ""
    var fit = false
    var space: CGFloat = 28
    var back = Look.panel
    var other = ""                      // shown when the first one can't be had
    @Environment(AppModel.self) private var model
    @State private var image: UIImage?
    private static let cache: NSCache<NSString, UIImage> = {
        let c = NSCache<NSString, UIImage>()
        c.totalCostLimit = 180_000_000
        return c
    }()

    var body: some View {
        back.overlay {
            if let image {
                if fit { Image(uiImage: image).resizable().scaledToFit().padding(space) } else { Image(uiImage: image).resizable().scaledToFill() }
            } else {
                Text(name).font(Look.small).multilineTextAlignment(.center).foregroundStyle(Look.quiet).padding(14)
            }
        }
        .clipped()
        .task(id: path) {
            if let hit = Self.cache.object(forKey: path as NSString) { image = hit; return }
            image = nil
            guard !path.isEmpty else { return }
            var found = (try? await model.api.image(path)).flatMap { UIImage(data: $0) }
            if found == nil, !other.isEmpty, other != path, !Task.isCancelled { found = (try? await model.api.image(other)).flatMap { UIImage(data: $0) } }
            guard let raw = found else { return }
            let ready = await raw.byPreparingForDisplay() ?? raw
            Self.cache.setObject(ready, forKey: path as NSString, cost: Int(ready.size.width * ready.size.height * ready.scale * ready.scale * 4))
            if !Task.isCancelled { image = ready }
        }
    }
}

/// One screen of content beside the menu.
struct Page<Content: View>: View {
    var top: CGFloat = 54
    @ViewBuilder let content: Content

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) { content }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.top, top).padding(.bottom, 80)
        }
        .background(Look.back)
        .ignoresSafeArea()
    }
}

/// A row that slides sideways.
struct Shelf<Content: View>: View {
    let name: String
    @ViewBuilder let content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(name).font(Look.heading).padding(.horizontal, Look.edge)
            ScrollView(.horizontal, showsIndicators: false) {
                LazyHStack(alignment: .top, spacing: 26) { content }
                    .padding(.horizontal, Look.edge).padding(.vertical, 18)
            }
        }
        .focusSection()
        .padding(.bottom, 30)
    }
}

struct Tag: View {
    let text: String
    var bright = false
    var body: some View {
        Text(text).font(.system(size: 18, weight: .semibold)).padding(.horizontal, 10).padding(.vertical, 3)
            .foregroundStyle(bright ? Color.black : Look.text)
            .background(bright ? Look.amber : Look.back.opacity(0.88), in: RoundedRectangle(cornerRadius: 7)).padding(9)
    }
}

struct Under: View {
    let name: String
    let sub: String
    var body: some View {
        VStack(alignment: .leading, spacing: 3) {
            Text(name).font(Look.name).lineLimit(2)
            Text(sub).font(Look.small).foregroundStyle(Look.quiet).lineLimit(1)
        }
    }
}

struct Poster: View {
    let title: Title
    var sub: String?
    static let width: CGFloat = 206

    var body: some View {
        VStack(alignment: .leading, spacing: 13) {
            NavigationLink(value: Route.title(title)) {
                Art(path: "/api/art/\(title.id)/poster", name: title.title)
                    .frame(width: Self.width, height: Self.width * 1.5)
                    .overlay(alignment: .topTrailing) {
                        VStack(alignment: .trailing, spacing: -6) {
                            if title.uhd > 0 { Tag(text: "4K") }
                            if let r = title.rangeBadge { Tag(text: r) }
                        }
                    }
                    .overlay(alignment: .topLeading) {
                        VStack(alignment: .leading, spacing: -6) {
                            if let n = title.newBadge { Tag(text: n, bright: true) }
                            if title.watched { Tag(text: "Watched") }
                        }
                    }
                    .overlay(alignment: .bottomLeading) { if let r = title.rating, sub == nil { Tag(text: "★ " + String(format: "%.1f", r)) } }
            }
            .buttonStyle(Ring())
            .accessibilityLabel(title.title)
            Under(name: title.title, sub: sub ?? title.year.map { String($0) } ?? "")
        }
        .frame(width: Self.width)
    }
}

struct PosterGrid: View {
    let titles: [Title]
    var roles: [Int: String] = [:]
    static let columns = [GridItem(.adaptive(minimum: Poster.width, maximum: Poster.width), spacing: 26, alignment: .top)]

    var body: some View {
        LazyVGrid(columns: Self.columns, alignment: .leading, spacing: 34) {
            ForEach(titles) { t in Poster(title: t, sub: roles[t.id].flatMap { $0.isEmpty ? nil : "as " + $0 }) }
        }
        .padding(.horizontal, Look.edge).padding(.top, 14)
        .focusSection()
    }
}

/// A wide card: something to carry on with, a channel, an extra.
struct WideCard: View {
    let path: String
    let name: String
    let sub: String
    var done: Double?
    var logo = false
    var mark: ((Bool) -> Void)?         // hold the button for watched or unwatched
    var markAll: ((Bool) -> Void)?      // and the same for a whole show
    var drop: (() -> Void)?
    let go: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 13) {
            Button(action: go) {
                Art(path: path, name: name, fit: logo)
                    .frame(width: 370, height: 208)
                    .overlay(alignment: .bottomLeading) { if let done { Rectangle().fill(Look.amber).frame(width: 370 * min(1, max(0, done)), height: 7) } }
            }
            .buttonStyle(Ring())
            .accessibilityLabel(name + ", " + sub)
            .contextMenu {
                if let mark {
                    Button("Mark watched") { mark(true) }
                }
                if let drop { Button("Remove from Continue watching") { drop() } }
            }
            Under(name: name, sub: sub)
        }
        .frame(width: 370)
    }
}
