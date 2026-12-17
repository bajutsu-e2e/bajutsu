/// What a tap route did with one tap.
public enum TapDelivery: Equatable, Sendable {
    /// Sent, and marked in the synthesis ledger as one actuation (BE-0462).
    case delivered
    /// Nothing usable was sent; logged with *reason*.
    case failed(String)
    /// Nothing was sent, because what is at the point is not something this route reaches (a
    /// system alert over the app, the keyboard, a view another process draws). The caller sends the
    /// tap through the `public` route instead, by the rule `XcuitestElementProvider` states.
    case outOfReach(String)
}
