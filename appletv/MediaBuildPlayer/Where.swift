import SwiftUI

/// Every channel showing one game. When it's about to start or already on, the first few are tested, and the ones that work go to the top.
struct WhereView: View {
    let game: SportGame
    @Environment(AppModel.self) private var model
    @Environment(Stage.self) private var stage
    @State private var list: [FoundChannel]?
    @State private var tests: [Int: ChannelCheck] = [:]
    @State private var problem: String?
    @State private var testing = false
    @State private var everything = false
    @State private var more = 0                 // goes up when "Test more" is pressed

    private struct Go: Equatable { let more: Int; let closed: Int }

    var body: some View {
        Page {
            HStack(spacing: 22) {
                if !(game.sides ?? []).isEmpty || !(game.badge ?? "").isEmpty { TeamLogos(sides: game.sides, league: game.league, badge: game.badge, size: 76) }
                Text(game.name).font(.system(size: 44, weight: .bold)).lineLimit(2)
            }
            .padding(.horizontal, Look.edge).padding(.bottom, 8)
            Text(when).font(.system(size: 26)).foregroundStyle(Look.quiet).padding(.horizontal, Look.edge).padding(.bottom, 22)
            if let l = list {
                Text(summary(l)).font(.system(size: 24)).foregroundStyle(Look.quiet).padding(.horizontal, Look.edge).padding(.bottom, 16)
                let order = inOrder(l, tests)
                let some = everything ? order : Array(order.prefix(12))
                ForEach(some) { c in line(c, order) }
                HStack(spacing: 18) {
                    if order.count > some.count { Button("Show \(order.count - some.count) more") { everything = true }.buttonStyle(Pill()) }
                    if on, !testing, !untested(l).isEmpty { Button("Test more") { more += 1 }.buttonStyle(Pill()) }
                }
                .padding(.horizontal, Look.edge).padding(.top, 12)
                .focusSection()
            } else if let problem {
                Text(problem).font(.system(size: 28)).padding(.horizontal, Look.edge).padding(.bottom, 16)
                Button("Try again") { self.problem = nil; more += 1 }.buttonStyle(Pill(main: true)).padding(.horizontal, Look.edge)
            } else {
                HStack(spacing: 18) { ProgressView(); Text("Looking through the guide and the channel names…").foregroundStyle(Look.quiet) }.padding(.horizontal, Look.edge)
            }
        }
        .task(id: Go(more: more, closed: stage.closed)) { await work() }
    }

    private var on: Bool { game.soon(Date().timeIntervalSince1970) }

    private var when: String {
        let time: String = game.timed ? hourMinute(game.start) : "time not known yet"
        return [game.league, friendlyDay(game.start) + ", " + time].filter { !$0.isEmpty }.joined(separator: "  ·  ")
    }

    private func summary(_ l: [FoundChannel]) -> String {
        if l.isEmpty {
            let far = game.start > Date().timeIntervalSince1970 + 5 * 86400
            return far ? "No channel has it yet. TV guides only cover the next few days, so look again nearer the time." : "No channel has it in the guide or in its name. It may not be on TV here, or its channel gets its name on the day."
        }
        let n = "\(l.count) channel" + (l.count == 1 ? ". " : "s. ")
        if !on { return n + "They're tested when the game is about to start." }
        return n + (testing ? "Testing the first few…" : "Tested means a picture is coming, not that it's this game.")
    }

    private func untested(_ l: [FoundChannel]) -> [FoundChannel] { l.filter { tests[$0.id] == nil || tests[$0.id]?.state == "busy" } }

    /// Finds the channels once, then tests four at a time. Leaving the page, or watching something, stops it.
    private func work() async {
        testing = false
        guard stage.showing == nil else { return }
        if list == nil {
            do { list = try await find() } catch {
                if !Task.isCancelled { problem = AppModel.why(error) }
                return
            }
        }
        guard on, let l = list, stage.live == nil else { return }
        testing = true
        for c in untested(l).prefix(4) {
            if Task.isCancelled || stage.showing != nil { break }
            tests[c.id] = ChannelCheck(state: "wait", height: nil)
            let r = try? await model.api.check(c.id)
            tests[c.id] = r ?? ChannelCheck(state: "busy", height: nil)
            if tests[c.id]?.state == "busy" { break }           // the connections are needed: leave the rest
        }
        if !Task.isCancelled { testing = false }
    }

    private func find() async throws -> [FoundChannel] {
        let got: [FoundChannel]
        do { got = try await model.api.whereToWatch(game) } catch let e as APIError where e.status == 429 {      // one search a second
            try await Task.sleep(for: .milliseconds(1300))
            got = try await model.api.whereToWatch(game)
        }
        let known = Set(got.map(\.id))
        let own: [FoundChannel] = game.channels.filter { !known.contains($0.id) }.map { c in
            FoundChannel(id: c.id, name: c.name, country: "", quality: "", mine: true, guide: true, logo: c.logo ?? "", start: c.start ?? game.start, stop: c.stop ?? game.stop, rec: c.rec)
        }
        return own + got
    }

    private func line(_ c: FoundChannel, _ order: [FoundChannel]) -> some View {
        let now = Date().timeIntervalSince1970
        let showing = on || ((c.start ?? .infinity) <= now && (c.stop ?? 0) > now)
        return HStack(spacing: 18) {
            Text(c.name).font(.system(size: 27, weight: .semibold)).lineLimit(1)
            if let t = tests[c.id] { tag(t.said, t.state == "ok" ? Color(red: 0.2, green: 0.55, blue: 0.35) : t.state == "bad" ? Color(red: 0.7, green: 0.28, blue: 0.25) : Look.raised) }
            ForEach(c.tags, id: \.self) { t in tag(t, Look.raised) }
            Spacer(minLength: 20)
            if showing { Button("Watch") { watch(c, order) }.buttonStyle(Pill(main: c.id == order.first?.id)) }
            if model.library.record, c.guide, let start = c.start, (c.stop ?? 0) > now {
                if c.rec ?? false { Text("● Booked").font(.system(size: 22)).foregroundStyle(Look.amber) } else { Button("Record") { book(c, start) }.buttonStyle(Pill()) }
            }
        }
        .padding(.horizontal, 22).padding(.vertical, 14)
        .background(Look.panel.opacity(0.6), in: RoundedRectangle(cornerRadius: 12))
        .padding(.horizontal, Look.edge).padding(.bottom, 10)
        .focusSection()
    }

    private func tag(_ t: String, _ back: Color) -> some View {
        Text(t).font(.system(size: 18, weight: .semibold)).lineLimit(1).padding(.horizontal, 10).padding(.vertical, 4).background(back, in: Capsule())
    }

    private func playable(_ c: FoundChannel) -> Channel {
        sportChannel(id: c.id, name: c.name, logo: c.logo, title: game.name, start: c.start, stop: c.stop, booked: c.rec ?? false)
    }

    /// This one, then the ones after it that aren't known to be dead
    private func watch(_ c: FoundChannel, _ order: [FoundChannel]) {
        let at = order.firstIndex { $0.id == c.id } ?? 0
        let rest = order.suffix(from: at + 1).filter { ChannelCheck.rank(tests[$0.id]) < 2 }
        stage.watch(playable(c), app: model, alts: rest.map { playable($0) }, auto: true)
    }

    private func book(_ c: FoundChannel, _ start: Double) {
        Task {
            do {
                try await model.api.book(c.id, start, series: false)
                if let i = list?.firstIndex(where: { $0.id == c.id }) { list?[i].rec = true }
                stage.say("\(game.name) will be recorded from \(c.name).")
            } catch { stage.say(AppModel.why(error)) }
        }
    }
}
