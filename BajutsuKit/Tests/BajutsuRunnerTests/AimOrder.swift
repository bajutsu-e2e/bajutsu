/// The XCUITest queries `HandleTapAim.decide` asked, in order.
internal final class AimOrder {
    internal var calls: [String] = []

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
