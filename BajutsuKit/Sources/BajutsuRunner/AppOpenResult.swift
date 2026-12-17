import Foundation

/// The result of handing a URL to the operating system (BE-0487).
public enum AppOpenResult: Sendable, Equatable {
    /// The call returned, but the app never reached `.runningForeground` within the bounded poll.
    case notForeground
    /// `open(_:)` raised or recorded an XCTest failure, or the string is not a URL; the message names
    /// which. Mid-scenario the app is usually in front already, so only this case shows that the
    /// system refused the URL — the foreground wait cannot.
    case notOpened(String)
    // Public case name: renaming it would break the API.
    /// The call returned without a failure, and the app reached `.runningForeground`.
    case ok  // swiftlint:disable:this identifier_name
    /// The system predates `XCUIApplication.open(_:)` (iOS 16.4).
    case unsupported
}
