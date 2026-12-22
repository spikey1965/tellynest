import SwiftUI

/// Live TV: the guide, with the channel you were watching still playing in the corner.
struct GridView: View {
    @Environment(AppModel.self) private var model
    @Environment(Stage.self) private var stage
    @AppStorage("liveGroup") private var group = ""
    @AppStorage("lastChannel") private var last = 0
    @State private var start: Double = 0            // 0 follows the clock
    @State private var grid: GuideGrid?
    @State private var problem: String?
    @State private var now = Date().timeIntervalSince1970
    @State private var everything = false
    @State private var asking: Spot?
    @FocusState private var at: Spot?

    private struct Spot: Hashable { let channel: Channel; let programme: Programme }
    private struct Wanted: Equatable { let start: Double; let closed: Int }

    private static let span: Double = 7200
    private static let side: CGFloat = 340
    private static let width: CGFloat = 1920 - Look.menu - 1 - 2 * Look.edge - side - 50
    private static let blue = Color(red: 26 / 255, green: 39 / 255, blue: 64 / 255)
    private static let blueText = Color(red: 157 / 255, green: 187 / 255, blue: 1)
    private static let red = Color(red: 240 / 255, green: 96 / 255, blue: 90 / 255)

    private var groups: [String] {
        var seen = Set<String>()
        return model.channels.map(\.group).filter { seen.insert($0).inserted }
    }
    private static let sportOnly = "*sport"
    private var hasSport: Bool { model.channels.contains { $0.sport ?? false } }
    private var shown: [Channel] {
        let pick = group == Self.sportOnly && !hasSport ? "" : group
        return model.channels.filter { c in
            (pick.isEmpty || (pick == "*" ? c.fav : pick == Self.sportOnly ? c.sport ?? false : c.group == pick)) && (everything || c.now != nil || c.next != nil || grid?.rows[String(c.id)] != nil)
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(alignment: .top, spacing: 30) {
                about
                corner
            }
            .padding(.horizontal, Look.edge).padding(.bottom, 14)
            .focusSection()
            buttons
            pills
            if let grid {
                times(grid)
                let rows = shown
                if rows.isEmpty { Text(group == "*" ? "No favourites yet. Hold the middle button on a channel to add it." : "None of these channels has a guide.").foregroundStyle(Look.quiet).padding(Look.edge) }
                ScrollView {
                    LazyVStack(spacing: 0) { ForEach(rows) { row($0, grid) } }
                        .padding(.bottom, 80)
                }
                .focusSection()
            } else if let problem {
                Text(problem).foregroundStyle(Look.quiet).padding(Look.edge)
            } else {
                ProgressView().padding(Look.edge)
            }
            Spacer(minLength: 0)
        }
        .padding(.top, 48)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(alignment: .topTrailing) { backdrop }
        .background(Look.back)
        .ignoresSafeArea()
        .onPlayPauseCommand { start = 0 }
        .task(id: Wanted(start: start, closed: stage.closed)) {
            while !Task.isCancelled {
                if stage.showing == nil { await load() }
                try? await Task.sleep(for: .seconds(60))
            }
        }
        .confirmationDialog(asking?.programme.title ?? "", isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } }), titleVisibility: .visible) {
            if let s = asking, model.library.record, s.programme.stop > now {
                if !s.programme.rec { Button("Record") { book(s, false) } }
                Button("Record the series") { book(s, true) }
            }
            Button("Close", role: .cancel) {}
        } message: {
            if let s = asking { Text("\(s.channel.name), \(friendlyDay(s.programme.start)) \(hourMinute(s.programme.start))–\(hourMinute(s.programme.stop))" + (s.programme.rec ? "\nBooked to record" : "")) }
        }
    }

    private func load() async {
        now = Date().timeIntervalSince1970
        let wanted = start
        await model.loadChannels()
        do {
            let g = try await model.api.grid(wanted)
            if wanted == start { grid = g }
        } catch { if grid == nil, !Task.isCancelled { problem = AppModel.why(error) } }
    }

    private func book(_ s: Spot, _ series: Bool) {
        Task {
            stage.say(await model.record(s.channel, s.programme, series: series))
            await load()
        }
    }

    private func press(_ s: Spot) {
        let t = Date().timeIntervalSince1970
        if s.programme.start <= t, t < s.programme.stop { stage.watch(s.channel, app: model) } else { asking = s }
    }

    private func move(_ by: Double) {
        let t = (grid?.start ?? Date().timeIntervalSince1970) + by
        start = t <= Date().timeIntervalSince1970 - 1800 ? 0 : t
    }
    private func tonight() -> Double {
        let seven = Calendar.current.date(bySettingHour: 19, minute: 0, second: 0, of: Date())?.timeIntervalSince1970 ?? 0
        return seven > Date().timeIntervalSince1970 ? seven : 0
    }

    // MARK: the top

    private var buttons: some View {
        HStack(spacing: 18) {
            Button("◀ Earlier") { move(-Self.span) }.buttonStyle(Pill())
            Button("Now") { start = 0 }.buttonStyle(Pill())
            Button("Tonight") { start = tonight() }.buttonStyle(Pill())
            Button("Tomorrow") { start = Date().timeIntervalSince1970 + 86400 }.buttonStyle(Pill())
            Button("Later ▶") { move(Self.span) }.buttonStyle(Pill())
            if let l = stage.live { Button("Stop") { stage.quiet() }.buttonStyle(Pill()).accessibilityLabel("Stop " + l.channel.name) }
            Spacer(minLength: 10)
            if let grid { Text(friendlyDay(grid.start)).font(.system(size: 28, weight: .semibold)).shadow(color: .black, radius: 6) }
        }
        .padding(.horizontal, Look.edge).padding(.bottom, 8)
        .focusSection()
    }

    private var pills: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                Button("All channels") { group = "" }.buttonStyle(TabLook(on: group.isEmpty))
                if hasSport { Button("Sports only") { group = Self.sportOnly }.buttonStyle(TabLook(on: group == Self.sportOnly)) }
                ForEach(groups, id: \.self) { g in Button(g) { group = g }.buttonStyle(TabLook(on: group == g)) }
                Button("★ Favourites") { group = "*" }.buttonStyle(TabLook(on: group == "*"))
                Button(everything ? "Hide channels without a guide" : "Show channels without a guide") { everything.toggle() }.buttonStyle(TabLook(on: false))
            }
            .padding(.horizontal, Look.edge).padding(.vertical, 8)
        }
        .focusSection()
    }

    /// The programme you're on, else what's playing.
    private var about: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let s = at {
                facts(s.programme, s.channel)
            } else if let c = stage.live?.channel {
                if let p = c.now { facts(p, c) } else { Text(c.name).font(.system(size: 42, weight: .bold)).lineLimit(1) }
            } else {
                Text("Live TV").font(.system(size: 44, weight: .bold)).padding(.bottom, 8)
                Text("Press a programme that's on now to watch it, or a later one to record it. Press Back while you're watching and the channel carries on behind the guide.").font(.system(size: 24)).foregroundStyle(Look.quiet)
            }
        }
        .frame(maxWidth: .infinity, minHeight: Self.top, maxHeight: Self.top, alignment: .topLeading)
    }

    @ViewBuilder private func facts(_ p: Programme, _ c: Channel) -> some View {
        let on = p.start <= now && now < p.stop
        Text(p.title).font(.system(size: 42, weight: .bold)).lineLimit(1).minimumScaleFactor(0.7)
        Text("\(c.name)  ·  \(hourMinute(p.start))–\(hourMinute(p.stop))" + (on ? "  ·  \(max(1, Int((p.stop - now) / 60))) min left" : "")).font(.system(size: 24, weight: .semibold)).lineLimit(1)
        Text(p.descr).font(.system(size: 24)).foregroundStyle(Look.quiet).lineLimit(3).padding(.top, 4)
    }

    private static let top: CGFloat = 216
    private static let picture = CGSize(width: 1080, height: 607)

    /// The channel you're watching: it fills the top right, fades to the left and runs on behind the guide.
    @ViewBuilder private var backdrop: some View {
        if let l = stage.live {
            ZStack {
                Look.back
                if stage.showing == nil { Surface(player: l.player) }           // only one picture at a time, so it's made again when full screen closes
            }
            .frame(width: Self.picture.width, height: Self.picture.height)
            .clipped()
            .overlay { LinearGradient(gradient: Self.fade, startPoint: .leading, endPoint: .trailing) }
            .overlay { LinearGradient(gradient: Self.rise, startPoint: .bottom, endPoint: .top) }
            .allowsHitTesting(false)
        }
    }
    private static let rise = Gradient(stops: [.init(color: Look.back, location: 0.01), .init(color: Look.back.opacity(0.6), location: 0.13),
                                               .init(color: Look.back.opacity(0.2), location: 0.28), .init(color: Look.back.opacity(0), location: 0.42)])
    private static let fade = Gradient(stops: [.init(color: Look.back, location: 0.01), .init(color: Look.back.opacity(0.78), location: 0.15),
                                               .init(color: Look.back.opacity(0.33), location: 0.33), .init(color: Look.back.opacity(0), location: 0.52)])

    /// Over the picture: press for full screen. With nothing playing, it offers the last channel watched.
    @ViewBuilder private var corner: some View {
        if let l = stage.live {
            Button { stage.watch(l.channel, app: model) } label: {
                ZStack {
                    Color.white.opacity(0.001)
                    if let n = l.note { Text(n).font(Look.small).multilineTextAlignment(.center).padding(12).background(.black.opacity(0.7), in: RoundedRectangle(cornerRadius: 10)).padding(10) }
                }
                .frame(width: 640, height: Self.top)
            }
            .buttonStyle(Says(text: "Full screen"))
            .accessibilityLabel("Watch \(l.channel.name) full screen")
        } else if let c = model.channels.first(where: { $0.id == last }) {
            Button { stage.watch(c, app: model, big: false) } label: {
                VStack(spacing: 14) {
                    LogoBox(path: c.logo).frame(width: 150, height: 80)
                    Text("▶ Carry on watching").font(Look.small).foregroundStyle(Look.quiet)
                    Text(c.name).font(Look.name).lineLimit(1)
                }
                .frame(width: 640, height: Self.top)
                .background(RadialGradient(colors: [Look.panel, Look.panel.opacity(0)], center: .center, startRadius: 0, endRadius: 200))
            }
            .buttonStyle(Says(text: "Watch"))
        }
    }

    // MARK: the grid

    private func times(_ g: GuideGrid) -> some View {
        HStack(spacing: 0) {
            Color.clear.frame(width: Self.side, height: 36)
            ForEach(0..<4, id: \.self) { i in
                Text(hourMinute(g.start + Double(i) * 1800)).font(.system(size: 22)).foregroundStyle(Look.text.opacity(0.8)).shadow(color: .black, radius: 4).padding(.leading, 8)
                    .frame(width: Self.width / 4, height: 36, alignment: .leading)
                    .overlay(alignment: .leading) { Rectangle().fill(Look.line).frame(width: 1) }
            }
        }
        .padding(.horizontal, Look.edge)
    }

    private func row(_ c: Channel, _ g: GuideGrid) -> some View {
        HStack(spacing: 0) {
            Button { stage.watch(c, app: model) } label: {
                HStack(spacing: 10) {
                    Text(c.num).font(.system(size: 21)).foregroundStyle(Look.quiet).frame(width: 54, alignment: .leading)
                    LogoBox(path: c.logo).frame(width: 74, height: 48)
                    Text((c.fav ? "★ " : "") + c.name).font(.system(size: 23, weight: .semibold)).lineLimit(1)
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, 8)
                .frame(width: Self.side - 10, height: 70)
            }
            .buttonStyle(Cell(back: .clear, edge: .clear))
            .frame(width: Self.side, alignment: .leading)
            .accessibilityLabel("Watch " + c.name)
            .contextMenu { Button(c.fav ? "Remove from favourites" : "Add to favourites") { Task { await model.toggleFavourite(c) } } }

            let blocks = GuideGrid.blocks(g.rows[String(c.id)] ?? [], from: g.start, to: g.start + Self.span)
            HStack(spacing: 0) {
                ForEach(blocks) { b in
                    let w = Self.width * b.share
                    if let p = b.programme { cell(c, p, w) } else {
                        Text(blocks.count == 1 ? "No listings" : "").font(.system(size: 22)).foregroundStyle(Look.quiet).padding(.leading, 12).frame(width: w, height: 70, alignment: .leading)
                    }
                }
            }
            .overlay(alignment: .leading) {
                if now >= g.start, now < g.start + Self.span {
                    Rectangle().fill(Self.red).frame(width: 3).offset(x: Self.width * (now - g.start) / Self.span).allowsHitTesting(false)
                }
            }

            Button { move(Self.span) } label: { Image(systemName: "chevron.right").font(.system(size: 22)).frame(width: 44, height: 70) }
                .buttonStyle(Cell(back: .clear, edge: .clear)).padding(.leading, 6)
                .accessibilityLabel("Later")
        }
        .frame(height: 80)
        .overlay(alignment: .bottom) { Rectangle().fill(Look.line).frame(height: 1) }
        .padding(.horizontal, Look.edge)
    }

    private func cell(_ c: Channel, _ p: Programme, _ w: CGFloat) -> some View {
        let spot = Spot(channel: c, programme: p), on = p.start <= now && now < p.stop
        return Button { press(spot) } label: {
            VStack(alignment: .leading, spacing: 1) {
                Text((p.rec ? "● " : "") + p.title).font(.system(size: 22, weight: .semibold)).foregroundStyle(p.rec ? Self.red : on ? Self.blueText : Look.text)
                Text(hourMinute(p.start)).font(.system(size: 18)).foregroundStyle(Look.quiet)
            }
            .lineLimit(1)
            .padding(.horizontal, w > 60 ? 10 : 2)
            .frame(width: max(4, w - 4), height: 70, alignment: .leading)
            .opacity(p.stop <= now ? 0.5 : 1)
        }
        .buttonStyle(Cell(back: on ? Self.blue.opacity(0.8) : Look.panel.opacity(0.66), edge: on ? Self.blueText.opacity(0.35) : Look.line))
        .frame(width: w)
        .focused($at, equals: spot)
        .accessibilityLabel("\(p.title), \(c.name), \(hourMinute(p.start))")
        .contextMenu {
            if model.library.record, p.stop > now {
                if !p.rec { Button("Record") { book(spot, false) } }
                Button("Record the series") { book(spot, true) }
            }
        }
    }

    /// No frame: a label shows when you're on it.
    private struct Says: ButtonStyle {
        let text: String
        func makeBody(configuration: Configuration) -> some View { Drawn(configuration: configuration, text: text) }

        private struct Drawn: View {
            let configuration: ButtonStyleConfiguration
            let text: String
            @Environment(\.isFocused) private var focused

            var body: some View {
                configuration.label.overlay(alignment: .topTrailing) {
                    if focused {
                        Text(text).font(.system(size: 24, weight: .bold)).foregroundStyle(Look.back).padding(.horizontal, 24).padding(.vertical, 12).background(Look.amber, in: Capsule())
                    }
                }
            }
        }
    }

    private struct Cell: ButtonStyle {
        let back: Color
        let edge: Color
        func makeBody(configuration: Configuration) -> some View { Drawn(configuration: configuration, back: back, edge: edge) }

        private struct Drawn: View {
            let configuration: ButtonStyleConfiguration
            let back: Color
            let edge: Color
            @Environment(\.isFocused) private var focused

            var body: some View {
                let shape = RoundedRectangle(cornerRadius: 10)
                configuration.label
                    .background(focused ? Look.raised : back, in: shape)
                    .clipShape(shape)
                    .overlay { shape.strokeBorder(focused ? Look.amber : edge, lineWidth: focused ? 4 : 1) }
            }
        }
    }
}
