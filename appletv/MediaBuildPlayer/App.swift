import Security
import SwiftUI

let appUpdate = 37                   // goes up with every AppleTV-update zip; shown on the Account page
// Your Tellynest address, as the Apple TV reaches it at home. Change this before building.
let playerAddress = URL(string: "http://192.168.1.10:8799")!

@main
struct MediaBuildPlayerApp: App {
    @State private var model = AppModel(base: playerAddress, key: Keychain.read(), saveKey: Keychain.save)
    @Environment(\.scenePhase) private var scene

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                .tint(Look.amber)
                .preferredColorScheme(.dark)
                .task { await model.start() }
        }
        .onChange(of: scene) { old, new in
            if new == .active, old != .active, model.phase == .ready { Task { try? await model.reload() } }
        }
    }
}

struct RootView: View {
    @Environment(AppModel.self) private var model
    @State private var stage = Stage()
    @State private var section = Part.home
    @State private var timesUp: String?             // screen time for a profile (server 0.52)
    @State private var warned = ""
    @Environment(\.scenePhase) private var scene

    enum Part: String, CaseIterable, Identifiable {
        case search = "Search", home = "Home", discover = "Discover", calendar = "Calendar", watchlist = "Watchlist", films = "Films", shows = "TV Shows", sports = "My Sports", live = "Live TV", recordings = "Recordings", account = "Account"
        var id: String { rawValue }
        var icon: String {
            switch self {
            case .search: "magnifyingglass"
            case .home: "house"
            case .discover: "safari"
            case .calendar: "calendar"
            case .watchlist: "bookmark"
            case .films: "film"
            case .shows: "tv"
            case .sports: "sportscourt"
            case .live: "dot.radiowaves.left.and.right"
            case .recordings: "record.circle"
            case .account: "person"
            }
        }
    }

    var body: some View {
        ZStack {
            Look.back.ignoresSafeArea()
            switch model.phase {
            case .starting: ProgressView("Opening your library…")
            case .pairing: PairView()
            case .failed(let why):
                VStack(spacing: 40) {
                    Text(why).font(.system(size: 34)).multilineTextAlignment(.center).frame(maxWidth: 1100)
                    Button("Try again") { Task { await model.start() } }.buttonStyle(Pill(main: true))
                }
            case .ready: main
            }
        }
        .overlay(alignment: .bottom) {
            if let t = stage.message {
                Text(t).font(.system(size: 28, weight: .semibold)).foregroundStyle(Look.back).padding(.horizontal, 30).padding(.vertical, 18)
                    .background(Look.text, in: RoundedRectangle(cornerRadius: 14)).padding(.bottom, 60)
            }
        }
        .foregroundStyle(Look.text)
        .environment(stage)
        .fullScreenCover(item: $stage.showing, onDismiss: {
            if !stage.corner { stage.quiet() }
            Task { try? await model.reload(); stage.closed += 1 }
        }) { s in
            switch s {
            case .video(let p): PlayerScreen(playing: p, app: model)
            case .live(let m): LiveScreen(model: m, app: model)
            }
        }
        .onChange(of: section) { _, now in
            stage.corner = now == .live
            if now != .live { stage.quiet() }
        }
        .task(id: model.phase == .ready) {
            // screen time: while something plays, stop it when the time's up, and say so 5 minutes before
            while !Task.isCancelled, model.phase == .ready {
                try? await Task.sleep(for: .seconds(30))
                guard stage.showing != nil || stage.live != nil, let st = try? await model.api.screen(), st.limited else { continue }
                if let why = st.reason { stopLive(); stage.showing = nil; timesUp = why; continue }
                let mark = day(Date())
                if let left = st.left, left <= 300, warned != mark { warned = mark; stage.say("\(max(1, left / 60)) minutes of screen time left today.") }
            }
        }
        .alert(timesUp ?? "", isPresented: Binding(get: { timesUp != nil }, set: { if !$0 { timesUp = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text("A grown-up can add 30 more minutes on their phone, in Account, Who's watching.") }
        .onChange(of: scene) { _, now in if now == .background { stopLive() } }         // don't hold one of the few streams
        .onChange(of: model.phase) { _, now in if now != .ready { stopLive() } }        // signed out
    }

    private func stopLive() {
        if case .live? = stage.showing { stage.showing = nil }
        stage.quiet()
    }

    private var main: some View {
        HStack(spacing: 0) {
            menu
            Rectangle().fill(Look.line).frame(width: 1)
            Group {
                switch section {
                case .search: Pages { SearchView() }
                case .home: Pages { HomeView(open: { section = $0 }) }
                case .discover: Pages { DiscoverView() }
                case .calendar: Pages { CalendarView() }
                case .watchlist: Pages { WatchlistView() }
                case .films: Pages { BrowseView(kind: "film") }
                case .shows: Pages { BrowseView(kind: "show") }
                case .sports: Pages { SportsView() }
                case .live: Pages { GridView() }
                case .recordings: Pages { RecordingsView() }
                case .account: Pages { AccountView() }
                }
            }
            .id(section)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .focusSection()
        }
        .ignoresSafeArea()
    }

    private var menu: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 14) {
                Mark()
                (Text("Telly") + Text("nest").foregroundColor(Look.amber)).font(.system(size: 34, weight: .bold)).lineLimit(1).minimumScaleFactor(0.7)
            }
            .padding(.horizontal, 14).padding(.bottom, 26)
            ForEach(ordered.filter { offered($0) }) { item($0) }
            Spacer()
            item(.account)
        }
        .padding(.horizontal, 22).padding(.vertical, 54)
        .frame(width: Look.menu)
        .focusSection()
    }

    /// The order chosen in Account on the website; Search stays at the top.
    private var ordered: [Part] {
        guard let m = model.library.menu else { return Part.allCases }
        let names: [String: Part] = ["home": .home, "discover": .discover, "calendar": .calendar, "watchlist": .watchlist, "films": .films, "shows": .shows, "sports": .sports, "live": .live, "recordings": .recordings]
        let mine = m.order.compactMap { names[$0] }.filter { p in !m.hidden.contains(where: { names[$0] == p }) }
        return [.search] + mine + [.account]
    }

    private func offered(_ p: Part) -> Bool {
        switch p {
        case .account: false            // it sits at the bottom
        case .live: model.library.live
        case .recordings: model.library.recs ?? model.library.record      // finished ones can be watched without live TV
        case .watchlist: model.library.watchlist != nil
        case .sports: model.library.live || model.library.titles.contains { ($0.sport ?? 0) > 0 }       // live sport from the guide too (server 0.51)
        default: true
        }
    }

    private func item(_ p: Part) -> some View {
        Button { section = p } label: {
            HStack(spacing: 18) {
                Image(systemName: p.icon).frame(width: 38).foregroundStyle(section == p ? Look.amber : Look.quiet)
                Text(p.rawValue)
                Spacer(minLength: 0)
            }
        }
        .buttonStyle(MenuItem(on: section == p))
    }
}

/// The little logo: a bird on a telly.
struct Mark: View {
    var size: CGFloat = 48
    var body: some View { Image("Logo").resizable().scaledToFit().frame(width: size, height: size).accessibilityHidden(true) }
}

/// Shows a code and waits for someone to approve it on their phone.
struct PairView: View {
    @Environment(AppModel.self) private var model
    @State private var code: String?
    @State private var problem: String?

    var body: some View {
        VStack(spacing: 44) {
            Mark(size: 130)
            Text("Sign in to Tellynest").font(.title2).bold()
            Text("On your phone or computer, open Tellynest and go to Settings, then Devices. Type this code:")
                .font(.headline).foregroundStyle(.secondary)
            Text(code ?? "· · ·").font(.system(size: 150, weight: .bold, design: .monospaced)).foregroundStyle(Look.amber)
            Text(problem ?? "Waiting for you to approve it…").foregroundStyle(.secondary)
        }
        .multilineTextAlignment(.center)
        .padding(80)
        .task { await wait() }
    }

    private func wait() async {
        while !Task.isCancelled {
            do {
                let p = try await model.api.pairStart("Apple TV")
                code = p.code
                problem = nil
                while !Task.isCancelled {
                    try await Task.sleep(for: .seconds(p.every))
                    let r = try await model.api.pairCollect(p.secret)
                    if r.ready, let key = r.key { await model.signedIn(key); return }
                }
            } catch let e as APIError where e.status == 410 {
                continue        // this code ran out: show a new one
            } catch {
                if Task.isCancelled { return }
                code = nil
                problem = AppModel.why(error)
                try? await Task.sleep(for: .seconds(5))
            }
        }
    }
}

struct AccountView: View {
    @Environment(AppModel.self) private var model
    @State private var asking = false
    @Environment(Stage.self) private var stage
    @State private var profiles: Profiles?
    @State private var pinFor: Profile?
    @State private var pin = ""

    var body: some View {
        Page {
            VStack(alignment: .leading, spacing: 34) {
                VStack(alignment: .leading, spacing: 8) {
                    Text(model.library.user).font(.system(size: 44, weight: .bold))
                    Text("Signed in on this Apple TV").foregroundStyle(Look.quiet)
                }
                if let p = profiles, p.profiles.count > 1 { who(p) }
                if let l = model.library.languages, let names = model.library.languageChoices { languages(l, names.filter { $0.count == 2 }.map { ($0[0], $0[1]) }) }
                VStack(alignment: .leading, spacing: 12) {
                    Text("Picture").font(Look.heading).padding(.top, 20)
                    ForEach(Display.summary, id: \.self) { Text($0).foregroundStyle(Look.quiet) }
                }
                ConnectionCheck()
                Button("Sign out") { asking = true }.buttonStyle(Pill()).focusSection()
                Text("Film and TV information").font(Look.heading).padding(.top, 20)
                Text("This product uses the TMDB API but is not endorsed or certified by TMDB.").foregroundStyle(Look.quiet)
                Text("Tellynest for Apple TV, update \(appUpdate)").foregroundStyle(Look.quiet)
            }
            .font(.system(size: 28))
            .padding(.horizontal, Look.edge)
        }
        .confirmationDialog("Sign out of this Apple TV?", isPresented: $asking, titleVisibility: .visible) {
            Button("Sign out", role: .destructive) { Task { await model.signOut() } }
            Button("Cancel", role: .cancel) {}
        }
        .alert("PIN for \(pinFor?.display ?? "")", isPresented: Binding(get: { pinFor != nil }, set: { if !$0 { pinFor = nil } })) {
            SecureField("PIN", text: $pin)
            Button("OK") { if let p = pinFor { choose(p, pin) }; pin = "" }
            Button("Cancel", role: .cancel) { pin = "" }
        }
        .task { profiles = try? await model.api.profiles() }
    }

    /// Kids' and other profiles: each has its own watching, lists and limits. A profile with a PIN asks for it.
    @ViewBuilder private func who(_ p: Profiles) -> some View {
        Text("Who's watching").font(Look.heading).padding(.top, 20)
        HStack(spacing: 22) {
            ForEach(p.profiles) { x in
                Button { if x.name == p.current { return }; if x.pin { pinFor = x } else { choose(x, "") } } label: {
                    Label(x.display, systemImage: x.name == p.current ? "checkmark.circle.fill" : x.pin ? "lock" : "person")
                }
                .buttonStyle(Pill(main: x.name == p.current))
            }
        }
        .focusSection()
    }

    private func choose(_ x: Profile, _ pin: String) {
        Task {
            if let why = await model.switchProfile(x, pin: pin) { stage.say(why); return }
            profiles = try? await model.api.profiles()
            stage.say("Watching as \(x.display).")
        }
    }

    @ViewBuilder private func languages(_ l: Languages, _ names: [(String, String)]) -> some View {
        let modes = [("off", "Off"), ("foreign", "Only when it's in another language"), ("always", "Always on")]
        Text("Languages").font(Look.heading).padding(.top, 20)
        Text("What films and shows start with, for you, on all your devices.").foregroundStyle(Look.quiet)
        VStack(alignment: .leading, spacing: 18) {
            line("Sound", names + [("file", "Whatever the film starts with")], l.audio) { v in var n = l; n.audio = v; save(n) }
            line("Subtitles", modes, l.subs) { v in var n = l; n.subs = v; save(n) }
            if l.subs != "off" { line("Subtitle language", names, l.sublang) { v in var n = l; n.sublang = v; save(n) } }
        }
        .focusSection()
    }

    private func line(_ name: String, _ options: [(String, String)], _ now: String, _ pick: @escaping (String) -> Void) -> some View {
        HStack(spacing: 24) {
            Text(name).frame(width: 290, alignment: .leading)
            Choice(label: options.first { $0.0 == now }?.1 ?? now, value: Binding(get: { now }, set: { if $0 != now { pick($0) } }), options: options)
        }
    }

    private func save(_ l: Languages) { Task { stage.say(await model.setLanguages(l)) } }
}

enum Keychain {
    private static let item: [CFString: Any] = [kSecClass: kSecClassGenericPassword, kSecAttrService: "com.example.tellynest", kSecAttrAccount: "key"]

    static func read() -> String? {
        var out: CFTypeRef?
        let q = item.merging([kSecReturnData: true, kSecMatchLimit: kSecMatchLimitOne]) { a, _ in a }
        guard SecItemCopyMatching(q as CFDictionary, &out) == errSecSuccess, let d = out as? Data else { return nil }
        return String(data: d, encoding: .utf8)
    }

    static func save(_ key: String?) {
        SecItemDelete(item as CFDictionary)
        guard let key else { return }
        let q = item.merging([kSecValueData: Data(key.utf8), kSecAttrAccessible: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly]) { a, _ in a }
        SecItemAdd(q as CFDictionary, nil)
    }
}

/// 0.77: Check my connection. This Apple TV's own speed to Tellynest and, for an admin, how steadily the TV provider sends a channel.
struct ConnectionCheck: View {
    @Environment(AppModel.self) private var model
    @State private var testing = false
    @State private var speed: Speed?
    @State private var said = ""
    @State private var channels: [Channel] = []
    @State private var provider: ProviderTest?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Check my connection").font(Look.heading).padding(.top, 20)
            Text("How fast this Apple TV gets things from Tellynest. Use it when a film or channel keeps stopping.").foregroundStyle(Look.quiet)
            Button(testing ? "Testing…" : speed == nil ? "Test this Apple TV" : "Test again") { if !testing { Task { await test() } } }.buttonStyle(Pill()).focusSection()
            if let s = speed {
                Text(Speed.text(s.mbit)).font(.system(size: 44, weight: .bold)).foregroundStyle(s.good ? Look.text : Look.amber)
                Text(s.says).foregroundStyle(Look.quiet)
            }
            if !said.isEmpty { Text(said).foregroundStyle(Look.amber) }
            if !channels.isEmpty { live }
        }
        .task { await begin() }
    }

    @ViewBuilder private var live: some View {
        Text("Your TV provider").font(Look.heading).padding(.top, 20)
        Text("Pick a channel you watched lately. It's read for 40 seconds, using one of your TV connections.").foregroundStyle(Look.quiet)
        HStack(spacing: 22) {
            ForEach(channels) { c in
                Button(c.name) { if provider?.running != true { Task { await test(c) } } }.buttonStyle(Pill(main: provider?.channel == c.id))
            }
        }
        .focusSection()
        if let p = provider, let name = p.name {
            if p.running == true {
                Text((p.left ?? 0) > 0 ? "Watching \(name). About \(p.left ?? 0) seconds to go…" : "Looking at what came from \(name)…").foregroundStyle(Look.quiet)
            } else if let title = p.title {
                Text(title).font(.system(size: 36, weight: .bold)).foregroundStyle(p.mark == "good" ? Look.text : Look.amber)
                Text(p.text ?? "").foregroundStyle(Look.quiet)
                Text(facts(p, name)).foregroundStyle(Look.quiet)
            }
        }
    }

    private func facts(_ p: ProviderTest, _ name: String) -> String {
        var l = [name]
        if let h = p.height, h > 0 { l.append("\(h)p") }
        if let m = p.mbit, m > 0 { l.append(Speed.text(m) + " on average") }
        return l.joined(separator: "  ·  ")
    }

    private func begin() async {
        guard model.library.role == "admin", model.library.live, let l = try? await model.api.channels() else { return }
        channels = Array(l.filter { ($0.seen ?? 0) > 0 }.sorted { ($0.seen ?? 0) > ($1.seen ?? 0) }.prefix(4))
        provider = try? await model.api.providerTest()
        if provider?.running == true { await follow() }
    }

    private func test() async {
        testing = true; said = ""; speed = nil
        var pieces: [(mb: Double, secs: Double)] = [], mb = 1
        let began = ProcessInfo.processInfo.systemUptime
        do {
            while ProcessInfo.processInfo.systemUptime - began < 8 {
                let secs = try await model.api.speedPiece(mb)
                pieces.append((Double(mb), secs))
                speed = Speed.from(pieces)
                if secs < 0.7 { mb = min(32, mb * 2) }
            }
        } catch { if !Task.isCancelled { said = AppModel.why(error) } }
        testing = false
    }

    private func test(_ c: Channel) async {
        said = ""
        do { provider = try await model.api.testProvider(c.id) } catch { said = AppModel.why(error); return }
        await follow()
    }

    private func follow() async {
        while !Task.isCancelled {
            try? await Task.sleep(for: .seconds(1))
            if let p = try? await model.api.providerTest() { provider = p; if p.running != true { return } }
        }
    }
}
