/// Thrown inside a ledger window when the route sent nothing, so the window closes as aborted.
public struct TapNotSent: Error {
    /// What the route did instead of sending.
    public let delivery: TapDelivery

    /// Creates the error for a tap that ended as *delivery* without being sent.
    public init(_ delivery: TapDelivery) {
        self.delivery = delivery
    }
}
