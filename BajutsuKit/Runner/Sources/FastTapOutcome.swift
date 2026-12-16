import BajutsuRunner

/// What a handle tap on a fast route came to.
internal enum FastTapOutcome {
    /// The tap is over, with this result.
    case done(TapResult)
    /// Nothing was sent; the caller taps through XCUITest.
    case throughXCUITest
}
