import SwiftUI

/// The player's buttons, the same as on the website: pictures for the everyday ones, and everything else under Subtitles and Settings.
struct RoundButton: ButtonStyle {
    var main = false
    var on = false                  // its list is open
    func makeBody(configuration: Configuration) -> some View { Drawn(configuration: configuration, main: main, on: on) }

    private struct Drawn: View {
        let configuration: ButtonStyleConfiguration
        let main: Bool
        let on: Bool
        @Environment(\.isFocused) private var focused

        private var fill: Color { main ? Look.amber : Color.white.opacity(focused || on ? 0.2 : 0) }
        private var ring: Color { !focused ? Color.clear : main ? Look.text : Look.amber }

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: 38)
            configuration.label
                .foregroundStyle(main ? Look.back : Look.text)
                .frame(minWidth: 76, minHeight: 76)
                .background(fill, in: shape)
                .overlay { shape.inset(by: -6).stroke(ring, lineWidth: 4) }
                .opacity(configuration.isPressed ? 0.8 : 1)
        }
    }
}

struct PlayerButton: View {
    let picture: String
    let name: String
    var words = false               // the name beside the picture
    var main = false
    var on = false
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            HStack(spacing: 14) {
                Image(systemName: picture).font(.system(size: 36, weight: .medium))
                if words { Text(name).font(.system(size: 27, weight: .semibold)).lineLimit(1) }
            }
            .padding(.horizontal, words ? 26 : 0)
        }
        .buttonStyle(RoundButton(main: main, on: on))
        .accessibilityLabel(name)
    }
}

/// The list that opens above the buttons, on the right.
struct PlayerPanel<Rows: View>: View {
    let name: String
    @ViewBuilder let rows: Rows

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(name).font(.system(size: 30, weight: .bold))
            rows
        }
        .foregroundStyle(Look.text)
        .padding(30)
        .frame(width: 760, alignment: .leading)
        .background(Look.back.opacity(0.97), in: RoundedRectangle(cornerRadius: 20))
        .overlay { RoundedRectangle(cornerRadius: 20).stroke(Look.line, lineWidth: 2) }
        .focusSection()
    }
}

/// One line of it: what it is, and what it's on now.
struct PanelRow: View {
    let name: String
    let now: String
    let options: [(String, String)]
    let pick: (String) -> Void

    private var label: String { options.first { $0.0 == now }?.1 ?? (options.first?.1 ?? "") }

    var body: some View {
        HStack(spacing: 20) {
            Text(name).font(.system(size: 27)).foregroundStyle(Look.quiet)
            Spacer()
            Choice(label: label, value: Binding(get: { now }, set: { if $0 != now { pick($0) } }), options: options)
                .frame(maxWidth: 480, alignment: .trailing)
        }
    }
}

struct FilmSubtitles: View {
    let model: PlayerModel

    var body: some View {
        PlayerPanel(name: "Subtitles") {
            PanelRow(name: "Subtitles", now: model.sub, options: choices) { model.pickSubtitles($0) }
        }
    }
    private var choices: [(String, String)] {
        let subs: [PlayInfo.Sub] = model.info?.subs ?? []
        return [("", "Off")] + subs.map { ($0.id, $0.name) }
    }
}

struct FilmSettings: View {
    let model: PlayerModel
    let app: AppModel
    let close: () -> Void

    var body: some View {
        PlayerPanel(name: "Settings") {
            PanelRow(name: "Quality", now: model.quality, options: app.library.qualities(live: false)) { model.pickQuality($0) }
            if !about.isEmpty { Text(about).font(.system(size: 22)).foregroundStyle(Look.quiet) }
            if languages.count > 1 {
                PanelRow(name: "Language", now: String(model.audio ?? -1), options: languages) { model.pickAudio(Int($0) ?? 0) }
            }
            PanelRow(name: "Sound", now: model.tone, options: PlayerChoices.tones) { model.pickTone($0) }
            if chapters.count > 1 {
                PanelRow(name: "Chapters", now: PlayerChoices.chapter(at: model.position, in: chapters), options: PlayerChoices.names(of: chapters), pick: goTo)
            }
            PanelRow(name: "Sleep timer", now: app.sleep, options: PlayerChoices.sleep(end: atTheEnd)) { app.setSleep($0) }
            Button("Start again") { close(); Task { await model.restart() } }.buttonStyle(Pill())
        }
    }

    private var about: String { [model.picture, model.info?.sound ?? ""].filter { !$0.isEmpty }.joined(separator: "  ·  ") }
    private var languages: [(String, String)] {
        let all: [PlayInfo.Audio] = model.info?.audios ?? []
        return all.map { (String($0.index), $0.name) }
    }
    private var chapters: [PlayInfo.Chapter] { model.info?.chapters ?? [] }
    private var atTheEnd: String { model.trailer ? "At the end" : model.detail.isShow ? "End of this episode" : "End of the film" }
    private func goTo(_ n: String) {
        guard let i = Int(n), chapters.indices.contains(i) else { return }
        let t = chapters[i].t
        close()
        model.goTo(t)
    }
}

struct LiveSettings: View {
    let model: LiveModel
    let app: AppModel

    var body: some View {
        PlayerPanel(name: "Settings") {
            PanelRow(name: "Quality", now: model.quality, options: app.library.qualities(live: true)) { model.pickQuality($0) }
            if let s = model.sound, !s.audios.isEmpty {
                PanelRow(name: "Sound", now: String(s.audio), options: s.audios.map { (String($0.index), $0.name) }) { model.pickSound(Int($0) ?? 0) }
            }
            PanelRow(name: "Sleep timer", now: app.sleep, options: PlayerChoices.sleep(end: nil)) { app.setSleep($0) }
        }
    }
}
