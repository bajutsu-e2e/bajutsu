import Foundation

/// Which XCUITest application root an element's position path is relative to.
///
/// Almost every element belongs to the app under test. `SFSafariViewController` is the exception
/// (BE-0396): its UI is drawn by the out-of-process `com.apple.SafariViewService`, so from iOS 26
/// `app.snapshot()` stops at the remote-view boundary and the browser's own tree — chrome *and*
/// rendered page content — is reachable only through that service's own application handle. An
/// element read from there must also be re-derived and actuated there, so the backing records which
/// root it came from rather than leaving the actuation side to guess.
public enum ElementRoot {
    /// The app under test.
    case app
    /// The out-of-process browser service.
    case safariViewService
}
