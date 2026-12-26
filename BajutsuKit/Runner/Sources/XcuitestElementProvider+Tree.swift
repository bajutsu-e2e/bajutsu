import BajutsuRunner
import XCTest

extension XcuitestElementProvider {
    /// Everything the tree reports about one element, as a comparable key — the test for "the same
    /// control reported twice" in `queryElements`.
    private static func identity(_ element: ElementSnapshot) -> String {
        let frame: ElementFrame = element.frame
        return [
            element.identifier ?? "", element.label ?? "", element.value ?? "",
            element.traits.joined(separator: ","),
            "\(frame.x),\(frame.y),\(frame.width),\(frame.height)",
        ].joined(separator: "\u{1F}")
    }

    /// The app's own walk, with its back button named as every iOS version names it.
    private static func walkApp(
        _ root: SnapshotNode,
        prune: (SnapshotNode) -> Bool = { _ in false }
    ) -> [ElementSnapshot] {
        normalizeBackButton(flattenSnapshot(root: root, prune: prune), root: root)
    }

    internal func queryResolvableElements() -> [ElementSnapshot] {
        // Only the attributes a selector reads, in one request, for the executor's polls (BE-0409).
        // An in-app browser's tree lives in another process this read does not visit, which the
        // `tapSynthesis` docs record; a failed read takes the full one rather than report no screen.
        guard self.synthesizer.mode != .public,
            let lean = BJPrivateXCTest.leanSnapshot(of: self.app) as? NSObject
        else {
            return self.queryElements()
        }
        return Self.walkApp(RawSnapshotNode(lean))
    }

    internal func queryElements() -> [ElementSnapshot] {
        // One accessibility round-trip for the whole attribute-bearing tree; the tabs a coordinate backend collapses
        // into an opaque "Tab Bar" group surface here as individual buttons, the point of the richer
        // actuator. A snapshot failure yields an empty screen rather than a crash — the run fails
        // loudly downstream when nothing resolves.
        guard let root = try? self.app.snapshot() else {
            return []
        }
        let rootNode: SnapshotNodeAdapter = .init(root)
        // `safariViewService.state` is a cross-process (XPC) query paid on every read, browser or
        // not. BE-0407 Unit 9 gated it on the app's own snapshot carrying the remote-view boundary
        // node, but measured on an iOS 26.5 Simulator that node never reaches the app's snapshot at
        // all — only the service's — so the gate kept every browser element out of the tree there.
        guard self.safariViewService.state == .runningForeground else {
            return Self.walkApp(rootNode)
        }
        // A presented `SFSafariViewController` is drawn by another process, and the app's own
        // snapshot reports it differently per iOS version: through iOS 18 it mirrors the whole
        // browser subtree, from iOS 26 it stops at the remote-view boundary and reports nothing
        // below it. Reading the browser from the service that owns it makes the two versions agree —
        // one tree, complete on both — and the mirror is pruned so the versions that do carry it
        // don't report every browser element twice, which would read as an ambiguous selector.
        let appElements: [ElementSnapshot] = Self.walkApp(rootNode) { node in
            (node.nodeIdentifier ?? "").hasPrefix(BrowserChrome.browserViewIDPrefix)
        }
        guard let browserRoot = try? self.safariViewService.snapshot() else {
            // The prune only pays off when the service's own tree replaces the mirror. Without that
            // tree in hand, report the app's own walk whole: on the iOS versions that do mirror the
            // browser, returning the pruned walk would hand back a screen the browser was cut out
            // of, and a scenario would time out on elements the app was still carrying.
            return Self.walkApp(rootNode)
        }
        // The two versions also name the browser's own chrome differently in one place, which
        // `normalizeBrowserChrome` repairs so a scenario's selector travels between them (BE-0396).
        let browser: SnapshotNodeAdapter = .init(browserRoot)
        let browserElements: [ElementSnapshot] = normalizeBrowserChrome(
            flattenSnapshot(root: browser, in: .safariViewService),
            root: browser
        )
        // An alert the *app* raises over the browser — iOS's "Save Password" offer after a web
        // sign-in is the one that matters — is drawn by the app process and mirrored into the
        // service's tree as well, so concatenating the two walks reports each of its buttons twice.
        // The identifier-prefix prune above cannot reach it: the alert is not browser chrome and
        // carries no `browserViewIDPrefix`. A duplicate like that is one control seen twice rather
        // than an ambiguity — the same reading `uniquelyIdentifiedElement` already applies to
        // XCUITest's duplicate registration of an alert button — but the *tree* must say so too,
        // because a selector resolves over the tree: left in, the pair fails `resolve_unique` and
        // the guard's in-tree dismissal correctly declines to guess, so the alert is never cleared.
        // Matched on the whole reported identity, frame included: two genuinely distinct controls do
        // not share every attribute *and* occupy the same rectangle, so this drops mirrors and
        // nothing else.
        let appIdentities: Set<String> = Set(appElements.map(Self.identity))
        return appElements + browserElements.filter { !appIdentities.contains(Self.identity($0)) }
    }

    internal func screenSize() -> (width: Double, height: Double) {
        // The application window's frame in points — the coordinate space the snapshot frames use — so
        // an on-screen element's frame center falls within it (BE-0326). The window fills the screen
        // and its frame is stable regardless of a scroll view's buffered off-screen children, unlike
        // the element tree's extent. (`XCUIScreen` has no frame/bounds; `appFrame` is the window.)
        // Read once, so a turn cannot pair one orientation's width with the other's height.
        let frame: CGRect = self.appFrame
        return (Double(frame.width), Double(frame.height))
    }
}
