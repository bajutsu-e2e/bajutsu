/// One touch's visible marks: where its contact is now, and the route it has travelled.
public struct BajutsuTouchMark: Equatable {
    /// The contact's current location, which is also its final location once it has lifted.
    public var point: BajutsuTouchPoint
    /// Every recorded location in order, starting at the contact's first.
    ///
    /// A swipe's trail is what matches the movement path Android's `pointer_location` setting draws.
    public var trail: [BajutsuTouchPoint]
    /// False once the touch has lifted.
    ///
    /// The mark stays visible either way, until a new gesture clears it.
    public var isActive: Bool
}
