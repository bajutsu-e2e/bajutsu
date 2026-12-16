import Foundation

#if canImport(UIKit)
    import UIKit
#endif

/// The app-side half of BE-0355's `nativeZ`: a synchronous responder that reports each element's
/// real front-to-back position, measured from the app's own view tree.
///
/// `BajutsuScreen` and `BajutsuNet` push to a host collector when something happens. This one is
/// asked: the driver calls it alongside its own `/elements` query and gets an answer computed fresh
/// for that moment, because a stacking order replayed from an earlier push would describe a screen
/// that has since changed.
///
/// Being a listener rather than a sender, it binds loopback only and requires the per-run token the
/// host injected beside the port — iOS loopback is not isolated between apps, and the reply names
/// every element on screen.
public enum BajutsuZOrder {
    private static var server: ZOrderServer?

    /// Start the responder when the host injected a port; a no-op otherwise.
    ///
    /// A failure to bind is swallowed on purpose: reporting `nativeZ` is diagnostic, and an app that
    /// cannot open the socket must still run its own scenario. The driver reads the refused
    /// connection as the honest absence it is.
    internal static func startIfEnabled(
        environment: [String: String]
    ) {
        guard let raw = environment["BAJUTSU_ZORDER_PORT"],
            let port = UInt16(raw),
            let token = environment["BAJUTSU_ZORDER_TOKEN"], !token.isEmpty
        else {
            return
        }
        let srv = ZOrderServer(token: token)
        do {
            try srv.start(port: port)
            server = srv
        } catch {
            // Non-fatal: the responder is test infrastructure, not app functionality.
        }
    }

    internal static func stop() {
        server?.stop()
        server = nil
    }

    #if canImport(UIKit)
        /// Every identified element on screen, paired with its own front-to-back position.
        ///
        /// The position is an ordinal over the real compositing order, counted back to front, so a larger
        /// value is closer to the viewer. It is not `CALayer.zPosition`: Apple documents that property as
        /// the wrong tool for sibling order, and it reads zero across a flat layout. Sibling order comes
        /// from the `subviews` array, with `zPosition` breaking the order only where an app actually set
        /// one — which is what UIKit itself composites.
        @MainActor
        internal static func positions() -> [[String: Any]] {
            var records: [[String: Any]] = []
            var ordinal: Int = 0
            for window in orderedWindows() {
                visit(window, ordinal: &ordinal, into: &records)
            }
            return records
        }

        /// The app's windows, back to front: `windowLevel` first, then the order the scene reports.
        @MainActor
        private static func orderedWindows() -> [UIWindow] {
            let windows: [UIWindow] = UIApplication.shared.connectedScenes
                .compactMap { $0 as? UIWindowScene }
                .flatMap(\.windows)
            return windows.enumerated()
                .sorted { lhs, rhs in
                    if lhs.element.windowLevel != rhs.element.windowLevel {
                        return lhs.element.windowLevel < rhs.element.windowLevel
                    }
                    return lhs.offset < rhs.offset
                }
                .map(\.element)
        }

        @MainActor
        private static func visit(_ view: UIView, ordinal: inout Int, into records: inout [[String: Any]]) {
            ordinal += 1
            if let id = view.accessibilityIdentifier, !id.isEmpty {
                records.append(["identifier": id, "nativeZ": ordinal])
            }
            // A container that vends its own elements instead of subviews: they carry no layer of their
            // own and composite exactly where the container does, so they take its position.
            for case let element as UIAccessibilityIdentification in view.accessibilityElements ?? [] {
                guard let id = element.accessibilityIdentifier, !id.isEmpty else {
                    continue
                }
                records.append(["identifier": id, "nativeZ": ordinal])
            }
            for child in paintOrdered(view.subviews) {
                visit(child, ordinal: &ordinal, into: &records)
            }
        }

        /// `subviews` in the order UIKit composites them: array order, with a set `zPosition` overriding.
        @MainActor
        private static func paintOrdered(_ subviews: [UIView]) -> [UIView] {
            subviews.enumerated()
                .sorted { lhs, rhs in
                    if lhs.element.layer.zPosition != rhs.element.layer.zPosition {
                        return lhs.element.layer.zPosition < rhs.element.layer.zPosition
                    }
                    return lhs.offset < rhs.offset
                }
                .map(\.element)
        }
    #endif
}
