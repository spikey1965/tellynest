import AVFoundation
import SwiftUI

struct LogoBox: View {
    let path: String
    var body: some View { if path.isEmpty { Color.clear } else { Art(path: path, fit: true, space: 4, back: .clear) } }
}

@MainActor @Observable
final class LiveModel {
    @ObservationIgnored let player = AVPlayer()
    @ObservationIgnored private let app: AppModel
    private(set) var channel: Channel
    private(set) var note: String? = "Tuning…"
    private(set) var paused = false
    private(set) var quality = "auto"           // auto, 1080, 720 or 480
    private(set) var level: String?             // what Automatic has come down to
    private(set) var sound: LiveSound?
    private(set) var size = 0                   // how tall the picture is
    @ObservationIgnored private var top = 0     // and how tall it was at its best
    @ObservationIgnored private var audio: Int?
    @ObservationIgnored private var surround = true
    @ObservationIgnored private var pace = Pace()
    @ObservationIgnored private var sid: String?
    @ObservationIgnored private var run = 0
    @ObservationIgnored private var loading = true
    private(set) var closed = false
    private(set) var tuned = true               // false once it has given up
    @ObservationIgnored private var troubles = 0
    @ObservationIgnored private var since = Date()
    @ObservationIgnored private var pausedAt = Date()
    @ObservationIgnored private var zap: Task<Void, Never>?
    /// Other channels showing the same thing (from the Sports page): "Try another channel" when this one won't play
    var alts: [Channel] = []
    /// Move on by itself when a channel doesn't work (a game that's on several channels)
    @ObservationIgnored var auto = false
    private(set) var moved: String?             // "X isn't working. Trying Y.", until there's a picture
    var canTryAnother: Bool { !tuned && !alts.isEmpty }

    init(_ c: Channel, app: AppModel) { channel = c; self.app = app }

    func tryAnother() -> Bool {
        guard canTryAnother else { return false }
        let c = alts.removeFirst()
        tune(c)
        return true
    }

    /// Runs until it's closed, full screen or in the corner.
    func begin() { Task { await watch() } }

    func tune(_ c: Channel) {
        zap?.cancel()
        change(to: c)
        Task { await start() }
    }
    /// The channel doesn't work: on to the next one showing the same game, if there is one
    private func onward() -> Bool {
        guard auto, !alts.isEmpty, !closed else { return false }
        let c = alts.removeFirst(), said = "\(channel.name) isn't working. Trying \(c.name)."
        tune(c)
        moved = said
        return true
    }
    private func change(to c: Channel) {
        moved = nil
        channel = c
        paused = false
        troubles = 0
        audio = nil
        sound = nil
        size = 0
        top = 0
    }

    var about: String { [size > 0 ? "\(size)p" + (level != nil ? ", slower connection" : "") : "", sound?.sound ?? ""].filter { !$0.isEmpty }.joined(separator: "  ·  ") }
    func pickQuality(_ q: String) { guard q != quality else { return }; quality = q; level = nil; pace = Pace(); troubles = 0; Task { await start() } }
    func pickSound(_ i: Int) { guard i != sound?.audio else { return }; audio = i; troubles = 0; Task { await start() } }

    /// Automatic, as for films. A channel that stutters by itself isn't the connection's fault.
    private func steady(_ now: AVPlayerItem) async {
        let best = top > 0 ? top : 1080, at = level.flatMap { Int($0) } ?? best, ups = Pace.below(best)
        var up: (name: String?, kbps: Double)?
        if let level {
            let i = ups.firstIndex { $0.name == level } ?? 0
            up = i > 0 ? (ups[i - 1].name, ups[i - 1].kbps) : (nil, 8000)
        }
        let speed = (now.accessLog()?.events.last?.observedBitrate ?? 0) / 1000
        let uses = Pace.steps.first { Int($0.name)! <= at }?.kbps ?? 0
        switch pace.tick(ProcessInfo.processInfo.systemUptime, waiting: player.timeControlStatus == .waitingToPlayAtSpecifiedRate, speed: speed, need: up?.kbps) {
        case .up: level = up?.name; await start()
        case .down: if speed < uses * 1.5, let s = Pace.below(at).first { level = s.name; await start() }
        case nil: break
        }
    }

    private func watch() async {
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
        try? AVAudioSession.sharedInstance().setActive(true)
        await start()
        var ticks = 0
        while !closed {
            try? await Task.sleep(for: .milliseconds(500))
            ticks += 1
            if app.timeToSleep() { await close(); return }
            if !loading, let item = player.currentItem {
                if item.status == .failed { await trouble() } else {
                    note = !paused && player.timeControlStatus == .waitingToPlayAtSpecifiedRate ? "Loading…" : nil
                    let h = Int(item.presentationSize.height)
                    if h > 0, h != size { size = h }
                    if h > 0, moved != nil { moved = nil }
                    if h > 0, level == nil, quality == "auto" { top = h }
                    if quality == "auto", !paused { await steady(item) }
                }
            }
            if ticks % 120 == 0 {                // keep what's on now up to date
                await app.loadChannels()
                if let c = app.channels.first(where: { $0.id == channel.id }) { channel = c }
            }
            if ticks % 20 == 0, !loading, let s = sid, (try? await app.api.beat(s)) == false, s == sid, !loading, !closed { await start() }
        }
    }

    private func start() async {
        run += 1
        let mine = run, old = sid
        loading = true
        sid = nil
        note = "Tuning…"
        tuned = true
        player.pause()
        player.replaceCurrentItem(with: nil)
        do {
            let d = try await app.api.watch(channel.id, quality: quality == "auto" ? level ?? "auto" : quality, audio: audio, surround: surround, hdr: AVPlayer.eligibleForHDRPlayback, replaces: old)
            guard mine == run, !closed else { await app.api.stop(d.sid); return }
            if let r = d.range { await Display.match(range: r, fps: d.fps ?? 50, width: d.width ?? 1920, height: d.height) } else { Display.back() }
            guard mine == run, !closed else { await app.api.stop(d.sid); return }
            sid = d.sid
            since = Date()
            UserDefaults.standard.set(channel.id, forKey: "lastChannel")
            player.replaceCurrentItem(with: app.video(d.url))
            pace.began()
            loading = false
            if !paused { player.play() }
            Task { if let s = try? await app.api.liveSound(d.sid), mine == run, !closed { sound = s } }
        } catch {
            guard mine == run, !closed else { return }
            if (error as? APIError)?.status == 415, onward() { return }         // no picture from this one. Other refusals (too many streams) would be the same everywhere
            note = AppModel.why(error)
            tuned = false
        }
    }

    /// The stream broke: tune in again, but give up if it keeps breaking.
    private func trouble() async {
        if Date().timeIntervalSince(since) > 60 { troubles = 0 }
        troubles += 1
        if troubles == 2 { surround = false }            // in case it's the sound this TV can't play
        if troubles <= 3 { await start(); return }
        if onward() { return }
        loading = true
        tuned = false
        note = "This channel keeps dropping out. Try another one."
        if let s = sid { sid = nil; await app.api.stop(s) }
    }

    /// Hops past several channels without opening each one.
    func hop(_ by: Int) {
        let l = app.channels
        guard !l.isEmpty else { return }
        alts = []
        auto = false
        let i = l.firstIndex { $0.id == channel.id } ?? 0
        change(to: l[(i + by + l.count) % l.count])
        note = "Tuning…"
        zap?.cancel()
        zap = Task {
            try? await Task.sleep(for: .milliseconds(700))
            if !Task.isCancelled, !closed { await start() }
        }
    }

    func toggle() {
        paused.toggle()
        if paused { pausedAt = Date(); player.pause(); return }
        if Date().timeIntervalSince(pausedAt) > 20 { player.seek(to: .positiveInfinity) }         // back to what's on now
        player.play()
    }

    func close() async {
        guard !closed else { return }
        closed = true
        run += 1
        zap?.cancel()
        Display.back()
        player.pause()
        player.replaceCurrentItem(with: nil)
        if let s = sid { await app.api.stop(s) }
    }
}

struct LiveScreen: View {
    let model: LiveModel
    let app: AppModel
    @State private var showBar = true
    @State private var asking = false
    @State private var showOptions = false
    @State private var said: String?
    @State private var hide: Task<Void, Never>?
    @FocusState private var onScreen: Bool
    @FocusState private var onOption: Bool
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        ZStack {
            Color.black
            Surface(player: model.player)
            Button { if !model.tryAnother() { model.toggle() }; wake() } label: { Color.white.opacity(0.001) }
                .buttonStyle(Unstyled())
                .focused($onScreen)
                .disabled(showOptions)
                .onMoveCommand { d in
                    switch d {
                    case .up: model.hop(1)
                    case .down: model.hop(-1)
                    case .left: showOptions = true; Task { onOption = true }
                    case .right: if app.library.record, model.channel.now != nil { asking = true }
                    default: break
                    }
                    wake()
                }
                .accessibilityLabel(model.paused ? "Play" : "Pause")
            if let note = model.note {
                Text((model.moved.map { $0 + "\n\n" } ?? "") + note + (model.canTryAnother ? "\n\nPress the middle of the remote to try another channel." : "")).font(.system(size: 32, weight: .semibold)).multilineTextAlignment(.center).frame(maxWidth: 1200).padding(30).background(.black.opacity(0.7), in: RoundedRectangle(cornerRadius: 16))
            }
            if showBar || showOptions || model.paused { bar }
            if let said {
                VStack {
                    Text(said).font(.system(size: 28, weight: .semibold)).foregroundStyle(Look.back).padding(.horizontal, 30).padding(.vertical, 18).background(Look.text, in: RoundedRectangle(cornerRadius: 14))
                    Spacer()
                }
                .padding(.top, 70)
            }
        }
        .confirmationDialog("Record \(model.channel.now?.title ?? "")?", isPresented: $asking, titleVisibility: .visible) {
            Button("Record this programme") { record(false) }
            Button("Record the series") { record(true) }
            Button("Cancel", role: .cancel) {}
        }
        .foregroundStyle(Look.text)
        .ignoresSafeArea()
        .onPlayPauseCommand { model.toggle(); wake() }
        .onExitCommand { if showOptions { closeOptions() } else { leave() } }
        .task { onScreen = true; wake() }
        .onDisappear { hide?.cancel() }
        .onChange(of: model.closed) { _, done in if done { dismiss() } }        // the sleep timer
    }

    private func record(_ series: Bool) {
        let c = model.channel
        guard let p = c.now else { return }
        Task {
            said = await app.record(c, p, series: series)
            try? await Task.sleep(for: .seconds(5))
            said = nil
        }
    }
    private func leave() {                      // the page underneath keeps it in the corner, or stops it
        if model.paused { model.toggle() }
        dismiss()
    }
    private func closeOptions() { showOptions = false; Task { onScreen = true }; wake() }
    private var options: some View {
        HStack(spacing: 26) {
            Button("Close") { closeOptions() }.focused($onOption)
            if let s = model.sound, !s.audios.isEmpty {
                Menu("Sound") {
                    Picker("Sound", selection: Binding(get: { s.audio }, set: { model.pickSound($0) })) {
                        ForEach(s.audios) { Text($0.name).tag($0.index) }
                    }
                }
            }
            Menu("Quality") {
                Picker("Quality", selection: Binding(get: { model.quality }, set: { model.pickQuality($0) })) {
                    Text("Automatic").tag("auto")
                    Text("1080p").tag("1080")
                    Text("720p").tag("720")
                    Text("480p").tag("480")
                }
            }
            Menu("Sleep timer") {
                Picker("Sleep timer", selection: Binding(get: { app.sleep }, set: { app.setSleep($0) })) {
                    Text("Off").tag("off")
                    Text("30 minutes").tag("30")
                    Text("1 hour").tag("60")
                    Text("1½ hours").tag("90")
                }
            }
            Spacer()
        }
        .focusSection()
    }
    private func wake() {
        showBar = true
        hide?.cancel()
        hide = Task {
            try? await Task.sleep(for: .seconds(4))
            if !Task.isCancelled { showBar = false }
        }
    }

    private var bar: some View {
        let c = model.channel
        return VStack(alignment: .leading, spacing: 12) {
            Spacer()
            Text(c.num + "  " + c.name).font(.system(size: 42, weight: .bold))
            if let n = c.now {
                Text(n.title + "   " + hourMinute(n.start) + "–" + hourMinute(n.stop)).font(.system(size: 30))
                ProgressView(value: n.done(Date().timeIntervalSince1970)).tint(Look.amber).frame(maxWidth: 700)
            }
            if let n = c.next { Text("Next: " + n.title).font(.system(size: 26)).foregroundStyle(Look.quiet) }
            HStack(spacing: 14) {
                if model.paused { Image(systemName: "pause.fill") }
                if !showOptions {
                    Text("Up or down changes channel, left for sound, quality and sleep timer" + (app.library.record && c.now != nil ? ", right records" : "")).foregroundStyle(Look.quiet)
                }
                Spacer()
                Text(model.about).foregroundStyle(Look.quiet)
            }
            .font(.system(size: 23))
            if showOptions { options }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 90).padding(.bottom, 64)
        .background(alignment: .bottom) { LinearGradient(colors: [.clear, .black.opacity(0.85)], startPoint: .top, endPoint: .bottom).frame(height: 460) }
    }
}
