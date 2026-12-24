import AVFoundation
import AVKit
import SwiftUI
import UIKit
import VideoToolbox

/// Plays one thing. The server makes the video from a chosen point onwards, so a big jump asks for a new one.
@MainActor @Observable
final class PlayerModel {
    @ObservationIgnored let player = AVPlayer()
    @ObservationIgnored private let app: AppModel
    let detail: Detail
    let trailer: Bool
    private let about: String?
    private(set) var item: Item
    private(set) var file: MediaFile
    private(set) var info: PlayInfo?
    private(set) var note: String? = "Starting…"
    private(set) var position: Double
    private(set) var paused = false
    private(set) var subtitle = ""
    private(set) var sub = ""
    private(set) var audio: Int?
    private(set) var tone = "normal"               // how the sound is mixed: normal, clear or night
    private(set) var quality = "auto"              // auto, best, 1080, 720 or 480
    private(set) var level: String?                // what Automatic has come down to
    private(set) var inIntro = false
    private(set) var inCredits = false             // a film's end credits: the screen button skips them
    @ObservationIgnored private var creditsSkipped = false
    private(set) var burn: Int?                    // a picture subtitle the server draws into the video
    private(set) var sheets: [Int: UIImage] = [:]
    @ObservationIgnored private var asked: Set<Int> = []
    private(set) var nextIn: Int?                  // seconds until the next episode starts by itself
    @ObservationIgnored private var pace = Pace()
    @ObservationIgnored private var declined = false
    @ObservationIgnored private var surround = true
    private(set) var finished = false
    private(set) var skipped: (step: Int, total: Int)?         // what the skip icon shows; minus is back
    @ObservationIgnored private var skipFrom = 0.0
    private(set) var jumpTo: Double?           // where the skip buttons have got to, before it happens

    @ObservationIgnored private var cues: [Cue] = []
    @ObservationIgnored private var run = 0                // goes up with every start, so late answers are ignored
    @ObservationIgnored private var loading = true
    @ObservationIgnored private var fresh = true           // nothing played yet, so use the person's own subtitle choice
    @ObservationIgnored private var stale = false          // the server let the video go while paused
    @ObservationIgnored private var troubles = 0
    @ObservationIgnored private var hevc = VTIsHardwareDecodeSupported(kCMVideoCodecType_HEVC)
    @ObservationIgnored private let hdr = AVPlayer.eligibleForHDRPlayback
    @ObservationIgnored private var dolby = AVPlayer.availableHDRModes.contains(.dolbyVision)
    @ObservationIgnored private var jumpTask: Task<Void, Never>?
    @ObservationIgnored private var subTask: Task<Void, Never>?
    @ObservationIgnored private var presses = 0
    @ObservationIgnored private var lastPress = Date.distantPast
    @ObservationIgnored private var closed = false

    init(_ p: Playing, app: AppModel) {
        self.app = app
        detail = p.detail
        item = p.item
        file = p.file
        trailer = p.trailer
        about = p.about
        position = p.from
        tone = app.library.menu?.sound ?? "normal"
        player.appliesMediaSelectionCriteriaAutomatically = false
    }

    var duration: Double { info?.duration ?? 0 }
    var next: Item? { trailer ? nil : detail.after(item) }
    var heading: String { trailer ? detail.title + " trailer" : detail.title }
    var subheading: String { about ?? (detail.isShow && !trailer ? item.number + "  " + item.title : detail.year.map { String($0) } ?? "") }
    var picture: String {
        guard let info else { return "" }
        if level != nil { return "\(info.size ?? info.height)p, slower connection" }
        guard info.mode == "copy" else { return "\(info.size ?? info.height)p converted" }
        if let s = info.size, let b = info.best, Double(s) < Double(b) * 0.9 { return "\(s)p copy" }
        let size = (info.width ?? 0) >= 3000 ? "4K " : ""
        let kind = ["dv": "Dolby Vision", "hdr10": "HDR10", "hlg": "HLG"][info.range ?? ""] ?? ""
        return size.isEmpty && kind.isEmpty ? "Original picture" : (size + kind).trimmingCharacters(in: .whitespaces) + ", original picture"
    }

    /// Runs for as long as the player is on screen.
    func watch() async {
        try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .moviePlayback)
        try? AVAudioSession.sharedInstance().setActive(true)
        await start(position)
        var ticks = 0
        while !Task.isCancelled, !closed {
            try? await Task.sleep(for: .milliseconds(200))
            ticks += 1
            tick()
            if ticks % 50 == 0 { await save() }
        }
    }

    private func tick() {
        if app.timeToSleep() { Task { await save(); finished = true }; return }
        guard !loading, let info, let now = player.currentItem else { return }
        if now.status == .failed { trouble(); return }
        let t = now.currentTime().seconds
        if t.isFinite, now.status == .readyToPlay { position = min(info.offset + t, max(info.duration, 1)) }
        note = !paused && player.timeControlStatus == .waitingToPlayAtSpecifiedRate ? "Loading…" : nil
        let left = info.duration - position, credits = info.credits?.first.map { position >= $0 } ?? false
        let soon = next != nil && !declined && app.sleep != "end" && info.duration > 180 && (left <= 20 || credits) ? (left <= 20 ? max(1, Int(left.rounded(.up))) : 0) : nil      // 0 = the credits have started
        if soon != nextIn { nextIn = soon }
        let opening = info.intro.map { $0.count == 2 && position >= $0[0] && position < $0[1] - 2 } ?? false
        if opening != inIntro { inIntro = opening }
        let ending = !detail.isShow && !trailer && !creditsSkipped && info.rolling(position) != nil && position < info.duration - 15
        if ending != inCredits { inCredits = ending }
        if quality == "auto", !paused { steady(now, info) }
        let line = cues.isEmpty ? "" : Cue.at(position, in: cues)
        if line != subtitle { subtitle = line }
    }

    /// Is this the right size for the connection?
    private func steady(_ now: AVPlayerItem, _ info: PlayInfo) {
        let size = info.size ?? info.height, best = info.best ?? size, ups = Pace.below(best)
        var up: (name: String?, kbps: Double)?
        if let level {
            let i = ups.firstIndex { $0.name == level } ?? 0
            up = i > 0 ? (ups[i - 1].name, ups[i - 1].kbps) : (nil, info.need ?? 20000)
        }
        let speed = level == nil ? 0 : (now.accessLog()?.events.last?.observedBitrate ?? 0) / 1000
        switch pace.tick(ProcessInfo.processInfo.systemUptime, waiting: player.timeControlStatus == .waitingToPlayAtSpecifiedRate, speed: speed, need: up?.kbps) {
        case .up: level = up?.name; change("Back to a better picture…")
        case .down: if let s = Pace.below(size).first { level = s.name; change("Slower connection, changing to \(s.name)p…") }
        case nil: break
        }
    }
    private func change(_ why: String) { loading = true; Task { await start(position, why: why) } }

    private func start(_ at: Double, why: String? = nil) async {
        run += 1
        let mine = run, old = info?.sid
        loading = true
        stale = false
        position = at
        note = why ?? (info == nil ? "Starting…" : "Loading…")
        player.pause()
        player.replaceCurrentItem(with: nil)
        do {
            let d = try await app.api.play(file.id, at: at, quality: quality == "auto" ? level ?? "best" : quality, audio: audio, hevc: hevc, hdr: hdr, dv: dolby, surround: surround, replaces: old, burn: burn, sound: tone)
            guard mine == run, !closed else { await app.api.stop(d.sid); return }
            info = d
            audio = d.audio
            if fresh {
                fresh = false
                if let s = d.sub { pickSubtitles(s) }
            }
            position = d.offset
            await Display.match(d)                  // the TV may go black for a second or two
            guard mine == run, !closed else { return }
            let new = app.video(d.url)
            new.preferredForwardBufferDuration = 30
            player.replaceCurrentItem(with: new)
            pace.began()
            loading = false
            if !paused { player.play() }
        } catch {
            if mine == run, !closed { note = AppModel.why(error) }
        }
    }

    private func trouble() {
        let why = player.currentItem?.error.map { " (" + $0.localizedDescription + ")" } ?? ""
        troubles += 1
        guard troubles <= 4 else { loading = true; note = "Playback stopped. Go back and try again." + why; return }
        if troubles == 1, info?.range == "dv" { dolby = false }             // most of these have HDR10 inside as well
        if troubles == 2 { surround = false }
        if troubles == 3 { hevc = false }                                   // this TV said it could show the original, but can't
        if troubles == 4, quality == "auto" || quality == "best" { quality = "1080"; level = nil }            // so have the server convert it
        loading = true
        Task { await start(position) }
    }

    func save() async {
        guard let info, !loading, !stale, info.duration > 0 else { return }
        let alive = (try? await app.api.progress(file.id, pos: position, dur: info.duration, sid: info.sid)) ?? true
        guard !alive, info.sid == self.info?.sid, !loading, !closed else { return }
        if paused { stale = true } else { await start(position) }
    }

    func ended() async {
        guard !loading, let info else { return }
        guard position > info.duration - 15 else { trouble(); return }       // it stopped early
        loading = true
        _ = try? await app.api.progress(file.id, pos: info.duration, dur: info.duration, sid: info.sid)
        let stop = app.sleep == "end"
        if stop { app.setSleep("off") }
        if let next, !declined, !stop { await go(to: next) } else { finished = true }
    }

    func go(to i: Item) async {
        guard let f = i.files.first(where: { $0.uhd == file.uhd }) ?? i.files.first else { return }
        await save()
        item = i
        file = f
        sheets = [:]
        asked = []
        inIntro = false
        audio = nil
        pickSubtitles("")
        fresh = true
        paused = false
        troubles = 0
        declined = false
        nextIn = nil
        await start(0)
    }
    func decline() { declined = true; nextIn = nil }

    func toggle() {
        paused.toggle()
        if paused { player.pause(); Task { await save() } } else if stale { Task { await start(position) } } else { player.play() }
    }

    /// 30 seconds forward or 10 back, and further after several quick presses.
    func skip(_ way: Double) {
        guard let info else { return }
        presses = Date().timeIntervalSince(lastPress) < 0.7 ? presses + 1 : 1
        lastPress = Date()
        let step: Double = presses > 8 ? 60 : way > 0 || presses > 4 ? 30 : 10
        if jumpTo == nil { skipFrom = position }
        let target = max(0, min((jumpTo ?? position) + way * step, info.duration - 5))
        jumpTo = target
        fetchSheet(target)
        skipped = (Int(way * step), Int((target - skipFrom).rounded()))
        jumpTask?.cancel()
        jumpTask = Task {
            try? await Task.sleep(for: .milliseconds(600))
            if Task.isCancelled { return }
            await jump(target)
            if !Task.isCancelled { jumpTo = nil; skipped = nil }
        }
    }

    func skipCredits() {
        guard let info else { return }
        inCredits = false
        if let p = info.rolling(position), info.duration - p[1] > 8 { Task { await jump(p[1]) }; return }       // a scene comes after these
        creditsSkipped = true
        Task { await jump(max(0, info.duration - 2)) }
    }

    func goTo(_ t: Double) { Task { await jump(t) } }

    func skipIntro() {
        guard let end = info?.intro?.last else { return }
        inIntro = false
        Task { await jump(end) }
    }

    /// The little picture for a moment in the film, if there is one.
    func preview(_ t: Double) -> UIImage? {
        guard let p = info?.previews else { return nil }
        let s = p.spot(t)
        return sheets[s.sheet]?.cgImage?.cropping(to: CGRect(x: s.x, y: s.y, width: p.w, height: p.h)).map { UIImage(cgImage: $0) }
    }
    private func fetchSheet(_ t: Double) {
        guard let p = info?.previews else { return }
        let n = p.spot(t).sheet, f = file.id
        guard asked.insert(n).inserted else { return }
        Task {
            let d = try? await app.api.image("/api/play/\(f)/sheet/\(n)?v=\(p.v)")
            guard f == file.id else { return }
            guard let d, let i = UIImage(data: d) else { asked.remove(n); return }
            for old in sheets.keys where abs(old - n) > 1 { sheets[old] = nil; asked.remove(old) }       // they're big once opened
            sheets[n] = i
        }
    }

    private func jump(_ t: Double) async {
        guard let info, let now = player.currentItem, !loading, !stale else { await start(t); return }
        let local = t - info.offset
        let ready = now.loadedTimeRanges.map(\.timeRangeValue).contains { local >= $0.start.seconds && local < $0.end.seconds - 1 }
        guard ready else { await start(t); return }
        position = t
        _ = await now.seek(to: CMTime(seconds: local, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
    }

    func restart() async { await jump(0) }
    func pickAudio(_ i: Int) { guard i != audio else { return }; audio = i; Task { await start(position) } }
    func pickTone(_ t: String) { guard t != tone else { return }; tone = t; Task { await start(position) } }
    func pickQuality(_ q: String) { guard q != quality else { return }; quality = q; level = nil; pace = Pace(); troubles = 0; Task { await start(position) } }

    func pickSubtitles(_ id: String) {
        // a picture subtitle can't be shown over the video here: the server draws it in, so the video starts again
        let wanted = id.hasPrefix("p") ? Int(id.dropFirst()) : nil
        if wanted != burn {
            burn = wanted
            sub = id
            cues = []
            subtitle = ""
            subTask?.cancel()
            if wanted != nil { Task { await start(position, why: "Putting the subtitles into the picture…") }; return }
            Task { await start(position) }
        }
        if wanted != nil { return }
        sub = id
        cues = []
        subtitle = ""
        subTask?.cancel()
        guard !id.isEmpty else { return }
        let f = file.id
        subTask = Task {
            for _ in 0..<200 {
                do {
                    if let c = try await app.api.subtitles(f, id) { if !Task.isCancelled { cues = c }; return }
                } catch { if !Task.isCancelled { sub = "" }; return }
                try? await Task.sleep(for: .seconds(3))          // being read out of the video, which can take a minute or two
                if Task.isCancelled { return }
            }
        }
    }

    func away() { if !paused { toggle() } }

    func close() async {
        guard !closed else { return }
        closed = true
        player.pause()
        await save()
        run += 1
        jumpTask?.cancel()
        subTask?.cancel()
        player.replaceCurrentItem(with: nil)
        Display.back()
        if let sid = info?.sid { await app.api.stop(sid) }
    }
}

/// Asks the TV to change to the film's own kind of picture. It only does that when Match Content is on in the Apple TV's settings.
@MainActor
enum Display {
    private static var now = ""
    /// The step it had got to. Still there at the next start means the app stopped in the middle of it, so it's left alone from then on.
    private static let mark = "displayStep11"
    private static let broke = UserDefaults.standard.string(forKey: mark)
    private static func step(_ name: String?) {
        UserDefaults.standard.set(name, forKey: mark)
        UserDefaults.standard.synchronize()
    }
    /// Naming one of its classes makes sure AVKit comes with the app: without it, windows don't have a display manager.
    private static let kit = NSStringFromClass(AVPlayerViewController.self)

    private static var manager: AVDisplayManager? {
        guard broke == nil, !kit.isEmpty else { return nil }
        let all = UIApplication.shared.connectedScenes.compactMap { $0 as? UIWindowScene }.flatMap(\.windows)
        guard let w = all.first(where: \.isKeyWindow) ?? all.first, w.responds(to: NSSelectorFromString("avDisplayManager")) else { return nil }
        return w.avDisplayManager
    }

    static func match(_ i: PlayInfo) async {
        await match(range: i.mode == "copy" ? (i.range ?? "") : nil, fps: i.fps ?? 0, width: i.width ?? 3840, height: i.height)
    }

    /// range nil = a converted picture, so the TV goes back to how it was
    static func match(range: String?, fps: Double, width: Int, height: Int) async {
        guard broke == nil else { return }
        step("finding the screen")
        defer { step(nil) }
        guard let manager else { return }
        guard let range, fps > 0 else { back(); return }
        let key = "\(range) \(fps)"
        guard key != now else { return }                    // jumping about in the same film
        let wide = !range.isEmpty
        let colour: [CFString: Any] = [
            kCMFormatDescriptionExtension_ColorPrimaries: wide ? kCMFormatDescriptionColorPrimaries_ITU_R_2020 : kCMFormatDescriptionColorPrimaries_ITU_R_709_2,
            kCMFormatDescriptionExtension_TransferFunction: range == "hlg" ? kCMFormatDescriptionTransferFunction_ITU_R_2100_HLG
                : wide ? kCMFormatDescriptionTransferFunction_SMPTE_ST_2084_PQ : kCMFormatDescriptionTransferFunction_ITU_R_709_2,
            kCMFormatDescriptionExtension_YCbCrMatrix: wide ? kCMFormatDescriptionYCbCrMatrix_ITU_R_2020 : kCMFormatDescriptionYCbCrMatrix_ITU_R_709_2,
        ]
        step("describing the picture")
        var about: CMFormatDescription?
        CMVideoFormatDescriptionCreate(allocator: kCFAllocatorDefault, codecType: range == "dv" ? kCMVideoCodecType_DolbyVisionHEVC : kCMVideoCodecType_HEVC,
                                       width: Int32(width), height: Int32(height), extensions: colour as CFDictionary, formatDescriptionOut: &about)
        guard let about else { return }
        now = key
        step("asking the TV to switch")
        manager.preferredDisplayCriteria = AVDisplayCriteria(refreshRate: Float(fps), formatDescription: about)
        guard manager.isDisplayCriteriaMatchingEnabled else { return }
        for _ in 0..<40 {                                   // up to 8 seconds
            try? await Task.sleep(for: .milliseconds(200))
            if !manager.isDisplayModeSwitchInProgress { return }
        }
    }

    static func back() {
        now = ""
        manager?.preferredDisplayCriteria = nil
    }

    /// For the Account page.
    static var summary: [String] {
        let m = AVPlayer.availableHDRModes
        let kinds = [(AVPlayer.HDRMode.dolbyVision, "Dolby Vision"), (.hdr10, "HDR10"), (.hlg, "HLG")].filter { m.contains($0.0) }.map(\.1)
        if let broke { return ["Switching the TV to HDR is off, because the app stopped while \(broke). Films still play."] }
        guard AVPlayer.eligibleForHDRPlayback, !kinds.isEmpty else { return ["This TV doesn't offer HDR, so HDR films are converted to 1080p."] }
        return ["This TV can show " + kinds.joined(separator: ", ") + "."] + (manager?.isDisplayCriteriaMatchingEnabled == true ? []
            : ["For the best picture, open the Apple TV's Settings, then Video and Audio, then Match Content, and turn on both choices."])
    }
}

extension AppModel {
    /// AVPlayer fetches the video itself, so it's handed the key as a cookie.
    func video(_ path: String) -> AVPlayerItem {
        let url = URL(string: path, relativeTo: api.base)!.absoluteURL
        return AVPlayerItem(asset: AVURLAsset(url: url, options: api.cookie.map { [AVURLAssetHTTPCookiesKey: [$0]] } ?? [:]))
    }
}

/// A button you can't see: the whole screen.
struct Unstyled: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View { configuration.label }
}

struct Surface: UIViewRepresentable {
    final class LayerView: UIView {
        override class var layerClass: AnyClass { AVPlayerLayer.self }
    }
    let player: AVPlayer

    func makeUIView(context: Context) -> LayerView {
        let v = LayerView()
        v.isUserInteractionEnabled = false
        (v.layer as? AVPlayerLayer)?.player = player
        (v.layer as? AVPlayerLayer)?.videoGravity = .resizeAspect
        return v
    }
    func updateUIView(_ v: LayerView, context: Context) {}
}

struct PlayerScreen: View {
    private let app: AppModel
    @State private var model: PlayerModel
    @State private var showBar = true
    @State private var showOptions = false
    @State private var hide: Task<Void, Never>?
    @FocusState private var onScreen: Bool
    @State private var panel: Spot?             // the list that's open: Subtitles or Settings
    @FocusState private var spot: Spot?
    @FocusState private var onNext: Bool
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scene

    init(playing: Playing, app: AppModel) {
        self.app = app
        _model = State(initialValue: PlayerModel(playing, app: app))
    }

    var body: some View {
        ZStack {
            Color.black
            Surface(player: model.player)
            if !model.subtitle.isEmpty {
                VStack {
                    Spacer()
                    Text(model.subtitle).font(.system(size: 46, weight: .semibold)).multilineTextAlignment(.center)
                        .padding(.horizontal, 22).padding(.vertical, 8).background(.black.opacity(0.6), in: RoundedRectangle(cornerRadius: 10))
                        .padding(.bottom, showOptions ? 350 : showBar ? 330 : 80)
                }
            }
            // the whole screen is one button: press to pause, left and right to skip, up or down for the options
            Button { if model.inIntro, !model.paused { model.skipIntro() } else if model.inCredits, !model.paused { model.skipCredits() } else { model.toggle(); wake() } } label: { Color.white.opacity(0.001) }
                .buttonStyle(Unstyled())
                .focused($onScreen)
                .disabled(showOptions || model.nextIn != nil)
                .onMoveCommand { d in
                    switch d {
                    case .left: model.skip(-1); wake()
                    case .right: model.skip(1); wake()
                    default: openOptions()
                    }
                }
                .accessibilityLabel(model.paused ? "Play" : model.inIntro ? "Skip Intro" : model.inCredits ? "Skip credits" : "Pause")
            if let note = model.note { Text(note).font(.headline).multilineTextAlignment(.center).frame(maxWidth: 1200).padding(30).background(.black.opacity(0.7), in: RoundedRectangle(cornerRadius: 16)) }
            if let s = model.skipped { skipIcon(s.step, s.total) }
            if showBar || showOptions || model.paused { bar }
            if showOptions, panel != nil {
                openPanel.frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing).padding(.trailing, 90).padding(.bottom, 250)
            }
            if model.inIntro || model.inCredits, !model.paused, !showOptions, model.nextIn == nil {       // the whole screen is the button, so left and right still skip
                Text(model.inIntro ? "Skip Intro" : "Skip credits").font(.system(size: 30, weight: .bold)).foregroundStyle(Look.back).padding(.horizontal, 36).padding(.vertical, 20)
                    .background(Look.amber, in: RoundedRectangle(cornerRadius: 14))
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing)
                    .padding(.trailing, 90).padding(.bottom, 330)
                    .allowsHitTesting(false).accessibilityHidden(true)
            }
            if let n = model.nextIn, let e = model.next, !showOptions { nextUp(n, e) }
        }
        .onChange(of: model.nextIn != nil) { _, up in
            if showOptions { return }
            Task { if up { onNext = true } else { onScreen = true } }
        }
        .ignoresSafeArea()
        .onPlayPauseCommand { model.toggle(); wake() }
        .onChange(of: model.item.id) { _, _ in if showOptions { closeOptions() } }       // the next episode may have no subtitles to stand on
        .onExitCommand { if panel != nil { closePanel() } else if showOptions { closeOptions() } else if model.nextIn != nil { model.decline() } else { leave() } }
        .task { onScreen = true; wake(); await model.watch() }
        .task {
            for await n in NotificationCenter.default.notifications(named: .AVPlayerItemDidPlayToEndTime) {
                if let i = n.object as? AVPlayerItem, i === model.player.currentItem { await model.ended() }
            }
        }
        .onChange(of: model.finished) { _, done in if done { leave() } }
        .onChange(of: scene) { _, now in if now == .background { model.away() } }
        .onDisappear { hide?.cancel(); Task { await model.close() } }
    }

    /// A round arrow with the seconds in it, on the side you're going to, and how far you've got altogether.
    private func skipIcon(_ step: Int, _ total: Int) -> some View {
        VStack(spacing: 18) {
            Image(systemName: (step > 0 ? "goforward." : "gobackward.") + String(abs(step))).font(.system(size: 120, weight: .medium))
            if total != 0, total != step {
                Text((total > 0 ? "+" : "-") + (abs(total) < 60 ? "\(abs(total)) sec" : clock(Double(abs(total))))).font(.system(size: 36, weight: .bold)).monospacedDigit()
            }
        }
        .foregroundStyle(.white)
        .shadow(color: .black.opacity(0.8), radius: 12)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: step > 0 ? .trailing : .leading)
        .padding(.horizontal, 260)
        .allowsHitTesting(false)
        .accessibilityHidden(true)
    }

    /// In the last seconds of an episode: the next one starts by itself unless you say no.
    private func nextUp(_ seconds: Int, _ e: Item) -> some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Next episode").font(.system(size: 24)).foregroundStyle(Look.quiet)
            Text(e.number + "  " + e.title).font(.system(size: 32, weight: .bold)).lineLimit(2)
            HStack(spacing: 18) {
                Button(seconds > 0 ? "Play now (\(seconds))" : "Play now") { Task { await model.go(to: e) } }.buttonStyle(Pill(main: true)).focused($onNext)
                Button("Cancel") { model.decline() }.buttonStyle(Pill())
            }
            .padding(.top, 10)
        }
        .foregroundStyle(Look.text)
        .frame(width: 560, alignment: .leading)
        .padding(34)
        .background(Look.back.opacity(0.94), in: RoundedRectangle(cornerRadius: 20))
        .focusSection()
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing)
        .padding(.trailing, 90).padding(.bottom, 330)
    }

    private func wake() {
        showBar = true
        hide?.cancel()
        hide = Task {
            try? await Task.sleep(for: .seconds(4))
            if !Task.isCancelled { showBar = false }
        }
    }
    private func leave() { Task { await model.close(); dismiss() } }          // so the place is saved before the page reloads
    private func openOptions() { showOptions = true; Task { spot = .play } }
    private func open(_ p: Spot) {                                  // a second press on the same button closes it
        if panel == p { closePanel(); return }
        panel = p
        Task { spot = .list }
    }
    private func closePanel() { let was = panel; panel = nil; Task { spot = was } }
    private func closeOptions() { panel = nil; showOptions = false; Task { if model.nextIn != nil { onNext = true } else { onScreen = true } }; wake() }

    private var bar: some View {
        VStack(alignment: .leading, spacing: 20) {
            Spacer()
            HStack(alignment: .bottom) {
                VStack(alignment: .leading, spacing: 6) {
                    Text(model.heading).font(.title3).bold()
                    Text(model.subheading).font(.callout).foregroundStyle(.secondary)
                }
                Spacer()
                Text([model.picture, model.info?.sound ?? ""].filter { !$0.isEmpty }.joined(separator: "  ·  ")).font(.caption).foregroundStyle(.secondary)
            }
            let at = model.jumpTo ?? model.position
            GeometryReader { g in
                ZStack(alignment: .leading) {
                    Capsule().fill(.white.opacity(0.25))
                    Capsule().fill(Look.amber).frame(width: g.size.width * (model.duration > 0 ? min(1, at / model.duration) : 0))
                }
            }
            .frame(height: 10)
            .overlay(alignment: .bottomLeading) {
                if let to = model.jumpTo, let pic = model.preview(to), model.duration > 0 {
                    GeometryReader { g in
                        let w: CGFloat = 400
                        let tall: CGFloat = w * pic.size.height / max(pic.size.width, 1)
                        let spot: CGFloat = g.size.width * CGFloat(to / model.duration)
                        let x: CGFloat = min(max(spot, w / 2), g.size.width - w / 2)
                        Image(uiImage: pic).resizable().frame(width: w, height: tall)
                            .clipShape(RoundedRectangle(cornerRadius: 12))
                            .overlay { RoundedRectangle(cornerRadius: 12).stroke(.white, lineWidth: 4) }
                            .position(x: x, y: -tall / 2 - 24)
                    }
                }
            }
            HStack {
                Text(clock(at)).monospacedDigit()
                if model.paused { Image(systemName: "pause.fill") }
                Spacer()
                if !showOptions { Text("Press up or down for the buttons").foregroundStyle(.secondary) }
                Spacer()
                Text("-" + clock(model.duration - at)).monospacedDigit()
            }
            .font(.caption)
            if showOptions { options }
        }
        .padding(.horizontal, 90)
        .padding(.bottom, 60)
        .background(alignment: .bottom) {
            LinearGradient(colors: [.clear, .black.opacity(0.85)], startPoint: .top, endPoint: .bottom).frame(height: 480)
        }
    }

    private var options: some View {
        HStack(spacing: 20) {
            PlayerButton(picture: "gobackward.10", name: "Back 10 seconds") { model.skip(-1) }
            PlayerButton(picture: model.paused ? "play.fill" : "pause.fill", name: model.paused ? "Play" : "Pause", main: true) { model.toggle() }.focused($spot, equals: .play)
            PlayerButton(picture: "goforward.30", name: "Forward 30 seconds") { model.skip(1) }
            if let n = model.next { PlayerButton(picture: "forward.end.fill", name: "Next episode") { closeOptions(); Task { await model.go(to: n) } } }
            Spacer()
            if model.info?.subs.isEmpty == false {
                PlayerButton(picture: "captions.bubble", name: "Subtitles", words: true, on: panel == .subtitles) { open(.subtitles) }.focused($spot, equals: .subtitles)
            }
            PlayerButton(picture: "slider.horizontal.3", name: "Settings", words: true, on: panel == .settings) { open(.settings) }.focused($spot, equals: .settings)
        }
        .focusSection()
    }

    @ViewBuilder private var openPanel: some View {
        switch panel {
        case .subtitles: FilmSubtitles(model: model).focused($spot, equals: .list)
        case .settings: FilmSettings(model: model, app: app, close: closeOptions).focused($spot, equals: .list)
        default: EmptyView()
        }
    }
}

/// Where you are among the player's buttons.
enum Spot: Hashable { case play, subtitles, settings, list }
