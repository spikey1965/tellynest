import SwiftUI

/// Sportarr's leagues, newest first, each opening like a show.
struct SportsView: View {
    @Environment(AppModel.self) private var model
    var body: some View {
        Page {
            Text("Sports").font(.system(size: 44, weight: .bold)).padding(.horizontal, Look.edge).padding(.bottom, 12)
            PosterGrid(titles: model.library.titles.filter { ($0.sport ?? 0) > 0 }.sorted { ($0.newest ?? 0) > ($1.newest ?? 0) })
        }
    }
}
