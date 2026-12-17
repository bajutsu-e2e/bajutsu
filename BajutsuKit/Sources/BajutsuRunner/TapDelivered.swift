/// A tap's outcome and the id of the touch it synthesized, if it synthesized one.
internal struct TapDelivered: Equatable {
    internal var result: TapResult
    internal var synthesisId: String?
}
