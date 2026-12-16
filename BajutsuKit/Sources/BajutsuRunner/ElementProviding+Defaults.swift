import Foundation

// swift-format's `NoAccessLevelOnExtensionDeclaration` forbids the modifier this rule wants.
// swiftlint:disable:next extension_access_modifier
extension ElementProviding {
    /// The full tree, for a provider with no leaner read.
    public func queryResolvableElements() -> [ElementSnapshot] { self.queryElements() }

    /// A provider without counted or held point taps serves the single tap alone and reports any
    /// other as not found rather than tapping once.
    public func tapPoint(x pointX: Double, y pointY: Double, taps: Int, duration: TimeInterval) -> TapResult {
        taps == 1 && duration <= 0 ? self.tapPoint(x: pointX, y: pointY) : .notFound
    }
}
