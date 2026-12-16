/// What one bundled step did.
internal struct StepOutcome: Equatable {
    internal var status: StepStatus
    internal var message: String?
    internal var timing: StepTiming
    /// The element a tap's selector resolved to, whatever the tap's own status.
    internal var element: ResolvableElement?
    /// Why a selector did not resolve to one element, for the host to raise its own error.
    internal var resolution: SelectorFailure?
    /// The touch a tap synthesized (BE-0462); nil when it synthesized none.
    internal var synthesisId: String?
}
