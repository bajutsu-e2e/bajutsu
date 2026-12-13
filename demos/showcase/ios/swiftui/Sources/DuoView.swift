import SwiftUI

/// The foldable screen (`SHOWCASE_DUO`, SPEC §5.7): a horse browser that follows the hinge.
///
/// The selection and the favorites live above every layout branch, so folding and unfolding keeps
/// them. That continuity is what the Duo scenarios check.
struct DuoView: View {
    @EnvironmentObject var model: AppModel
    @State private var selection: Int?
    @State private var favorites: Set<Int> = []
    @State private var hinge = "unknown"

    var body: some View {
        GeometryReader { proxy in
            let fold = Fold(proxy)
            let layout = DuoLayout(fold: fold, width: proxy.size.width)
            VStack(spacing: 0) {
                statusBar(layout)
                switch layout {
                case .compact: compact
                case .split: split
                case .book: folded(AnyLayout(HStackLayout(spacing: 0)))
                case .tabletop: folded(AnyLayout(VStackLayout(spacing: 0)))
                }
            }
        }
        .modifier(HingeObserver(hinge: $hinge))
    }

    private func statusBar(_ layout: DuoLayout) -> some View {
        HStack(spacing: 16) {
            Text("Layout: \(layout.rawValue)")
                .accessibilityID("duo.layout")
                .accessibilityStateValue(layout.rawValue)
            Text("Hinge: \(hinge)")
                .accessibilityID("duo.hinge")
                .accessibilityStateValue(hinge)
        }
        .font(.footnote.monospaced())
        .padding(8)
    }

    // Closed: one column. The list and the detail take turns.
    @ViewBuilder private var compact: some View {
        if let horse = selected {
            VStack(spacing: 0) {
                Button("All horses") { selection = nil }
                    .accessibilityID("duo.back")
                    .padding(8)
                detail(horse)
            }
        } else {
            list
        }
    }

    // Open flat: the list and the detail sit side by side.
    private var split: some View {
        HStack(spacing: 0) {
            list.frame(maxWidth: .infinity)
            Divider()
            Group {
                if let horse = selected {
                    detail(horse)
                } else {
                    Text("Select a horse")
                        .foregroundStyle(.secondary)
                        .accessibilityID("duo.detail.empty")
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                }
            }
            .frame(maxWidth: .infinity)
        }
    }

    // Half folded: the picture takes one side of the fold and the controls the other. Held like a
    // book the sides are left and right; set on a table they are top and bottom.
    private func folded(_ layout: AnyLayout) -> some View {
        layout {
            VStack(spacing: 12) {
                Image(systemName: "figure.equestrian.sports")
                    .font(.system(size: 96))
                Text(selected?.name ?? "No horse selected")
                    .font(.largeTitle)
                    .accessibilityID("duo.stage.title")
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            HStack(spacing: 32) {
                Button("Previous") { step(-1) }
                    .accessibilityID("duo.previous")
                if let horse = selected {
                    favoriteButton(horse)
                }
                Button("Next") { step(1) }
                    .accessibilityID("duo.next")
            }
            .buttonStyle(.borderedProminent)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(.thinMaterial)
        }
    }

    private var list: some View {
        List(model.horses) { horse in
            Button {
                selection = horse.id
            } label: {
                HStack {
                    Text(horse.name)
                    Spacer()
                    if favorites.contains(horse.id) { Image(systemName: "star.fill") }
                }
            }
            .accessibilityAddTraits(selection == horse.id ? .isSelected : [])
            .accessibilityID("duo.row.\(horse.id)")
        }
    }

    private func detail(_ horse: Horse) -> some View {
        VStack(spacing: 16) {
            Text(horse.name)
                .font(.largeTitle)
                .accessibilityID("duo.detail.title")
            favoriteButton(horse)
                .buttonStyle(.bordered)
            Text(favorites.contains(horse.id) ? "Favorited" : "Not favorited")
                .foregroundStyle(.secondary)
                .accessibilityID("duo.favorite.value")
                .accessibilityStateValue(favorites.contains(horse.id) ? "on" : "off")
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private func favoriteButton(_ horse: Horse) -> some View {
        Button {
            favorites.formSymmetricDifference([horse.id])
        } label: {
            Label("Favorite", systemImage: favorites.contains(horse.id) ? "star.fill" : "star")
        }
        .accessibilityID("duo.favorite")
    }

    private var selected: Horse? { selection.flatMap { model.horse(id: $0) } }

    private func step(_ delta: Int) {
        let ids = model.horses.map(\.id)
        guard !ids.isEmpty else { return }
        let current = selection.flatMap { ids.firstIndex(of: $0) } ?? 0
        selection = ids[(current + delta + ids.count) % ids.count]
    }
}

/// Which way the fold currently divides the window, if it does.
enum Fold {
    case none, horizontal, vertical

    init(_ proxy: GeometryProxy) {
        self = .none
        #if canImport(SwiftUI, _version: 8.1)
        if #available(iOS 27.1, *),
           let division = proxy.reservedRegions(kind: .division).first(where: \.isActive) {
            self = division.frame.width > division.frame.height ? .horizontal : .vertical
        }
        #endif
    }
}

enum DuoLayout: String {
    case compact, split, book, tabletop

    // The fold decides, then the width. Apple advises against reading layout off the hinge angle,
    // so the hinge status is mirrored for a scenario to read and never feeds this decision.
    init(fold: Fold, width: CGFloat) {
        switch fold {
        case .horizontal: self = .tabletop
        case .vertical: self = .book
        case .none: self = width >= 600 ? .split : .compact
        }
    }
}

/// Mirrors the hinge status into a string. A device without a hinge stays `unknown`.
private struct HingeObserver: ViewModifier {
    @Binding var hinge: String

    func body(content: Content) -> some View {
        #if canImport(SwiftUI, _version: 8.1)
        if #available(iOS 27.1, *) {
            content.onHingeChange { _, new in
                hinge = Self.name(new.hinge?.status)
            }
        } else {
            content
        }
        #else
        content
        #endif
    }

    #if canImport(SwiftUI, _version: 8.1)
    @available(iOS 27.1, *)
    private static func name(_ status: DeviceHinge.Status?) -> String {
        switch status {
        case .some(.closed): "closed"
        case .some(.partiallyOpen): "partiallyOpen"
        case .some(.fullyOpen): "open"
        default: "unknown"
        }
    }
    #endif
}
