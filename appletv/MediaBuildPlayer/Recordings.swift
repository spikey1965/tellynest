import SwiftUI

struct RecordingsView: View {
    @Environment(AppModel.self) private var model
    @Environment(Stage.self) private var stage
    @State private var list: RecordingList?
    @State private var problem: String?
    @State private var asking: Ask?

    /// Something that can't be undone, so it's checked first.
    private struct Ask { let question: String; let yes: String; let path: String; let done: String }

    var body: some View {
        Page {
            HStack(spacing: 18) {
                Text("Recordings").font(.system(size: 44, weight: .bold))
                if let list { Text(size(list.free) + " free").font(.system(size: 26)).foregroundStyle(Look.quiet) }
            }
            .padding(.horizontal, Look.edge).padding(.bottom, 24)
            if let l = list {
                if l.items.isEmpty, l.rules.isEmpty {
                    Text("Nothing recorded yet. Open Live TV and pick a later programme to record it.").foregroundStyle(Look.quiet).padding(.horizontal, Look.edge)
                }
                part("Recording now", l.with("recording")) { r in
                    Button("Stop") { asking = Ask(question: "Stop recording \(r.title)? What's been recorded is kept.", yes: "Stop recording", path: r.removePath, done: "Stopped. What was recorded is being saved.") }.buttonStyle(Pill())
                }
                part("Recorded", l.with("done").reversed()) { r in
                    Button(r.pos > 30 ? "Resume " + clock(r.pos) : "Play") { play(r, from: r.pos > 30 ? r.pos : 0) }.buttonStyle(Pill(main: true))
                    if r.pos > 30 { Button("Start again") { play(r, from: 0) }.buttonStyle(Pill()) }
                    if r.sport ?? false {           // server 0.55: sport recordings go after a while unless kept
                        Button((r.kept ?? false) ? "✓ Kept" : "Keep") { keep(r) }.buttonStyle(Pill(main: r.kept ?? false))
                    }
                    Button("Delete") { asking = Ask(question: "Delete \(r.title)? This can't be undone.", yes: "Delete", path: r.removePath, done: "Deleted.") }.buttonStyle(Pill())
                }
                part("Coming up", l.with("scheduled")) { r in
                    Button("Cancel") { act(r.removePath, "Cancelled.") }.buttonStyle(Pill())
                }
                if !l.rules.isEmpty {
                    heading("Series")
                    ForEach(l.rules) { r in
                        line(r.title, r.chname, "") {
                            Button("Stop series") { asking = Ask(question: "Stop recording new episodes of \(r.title)?", yes: "Stop series", path: "/api/rules/\(r.id)/remove", done: "That series won't be recorded any more.") }.buttonStyle(Pill())
                        }
                    }
                }
                part("Didn't work", l.with("failed").reversed()) { r in
                    Button("Remove") { act(r.removePath, "Removed.") }.buttonStyle(Pill())
                }
            } else if let problem {
                Text(problem).foregroundStyle(Look.quiet).padding(.horizontal, Look.edge)
            } else {
                ProgressView().padding(Look.edge)
            }
        }
        .task(id: stage.closed) {
            while !Task.isCancelled {
                if stage.showing == nil { await load() }
                try? await Task.sleep(for: .seconds(list?.with("recording").isEmpty == false ? 10 : 60))
            }
        }
        .confirmationDialog(asking?.question ?? "", isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } }), titleVisibility: .visible) {
            if let a = asking { Button(a.yes, role: .destructive) { act(a.path, a.done) } }
            Button("Cancel", role: .cancel) {}
        }
    }

    private func load() async {
        do { list = try await model.api.recordings() } catch { if list == nil { problem = AppModel.why(error) } }
    }

    private func act(_ path: String, _ done: String) {
        Task {
            do {
                try await model.api.act(path)
                stage.say(done)
                try? await Task.sleep(for: .milliseconds(400))
            } catch { stage.say(AppModel.why(error)) }
            await load()
        }
    }

    private func play(_ r: Recording, from: Double) { stage.showing = .video(.recording(r, from: from)) }

    private func heading(_ name: String) -> some View {
        Text(name).font(Look.heading).padding(.horizontal, Look.edge).padding(.top, 26).padding(.bottom, 12)
    }

    @ViewBuilder private func part<Buttons: View>(_ name: String, _ rows: [Recording], @ViewBuilder buttons: @escaping (Recording) -> Buttons) -> some View {
        if !rows.isEmpty {
            heading(name)
            ForEach(rows) { r in line(r.title + (r.sub.isEmpty ? "" : "  " + r.sub), about(r), r.error, tag: goesIn(r.deletes) ?? ((r.kept ?? false) ? "Kept" : nil)) { buttons(r) } }
        }
    }

    private func about(_ r: Recording) -> String {
        var l = ["\(r.chname), \(friendlyDay(r.start)) \(hourMinute(r.start))–\(hourMinute(r.stop))"]
        if r.dur > 0 { l.append("\(Int((r.dur / 60).rounded())) min, " + size(r.size)) }
        if r.seen { l.append("watched") }
        if r.username.lowercased() != model.library.user.lowercased() { l.append("by " + r.username) }
        return l.joined(separator: ", ")
    }

    private func keep(_ r: Recording) {
        let on = !(r.kept ?? false)
        Task {
            do { try await model.api.keepRecording(r.id, on); stage.say(on ? "Kept. It won't be deleted." : "It'll be deleted with the other sport recordings.") } catch { stage.say(AppModel.why(error)) }
            await load()
        }
    }

    private func line<Buttons: View>(_ name: String, _ about: String, _ error: String, tag: String? = nil, @ViewBuilder buttons: () -> Buttons) -> some View {
        HStack(spacing: 22) {
            VStack(alignment: .leading, spacing: 5) {
                HStack(spacing: 12) {
                    Text(name).font(.system(size: 28, weight: .semibold)).lineLimit(1)
                    if let tag {
                        Text(tag).font(.system(size: 18, weight: .semibold)).padding(.horizontal, 10).padding(.vertical, 4)
                            .background(tag == "Kept" ? Look.raised : Color(red: 0.85, green: 0.35, blue: 0.3), in: Capsule())
                    }
                }
                Text(about).font(.system(size: 22)).foregroundStyle(Look.quiet).lineLimit(1)
                if !error.isEmpty { Text(error).font(.system(size: 22)).foregroundStyle(Look.amber).lineLimit(2) }
            }
            Spacer(minLength: 20)
            buttons()
        }
        .padding(.horizontal, 22).padding(.vertical, 16)
        .background(Look.panel.opacity(0.6), in: RoundedRectangle(cornerRadius: 12))
        .padding(.horizontal, Look.edge).padding(.bottom, 12)
        .focusSection()
    }
}
