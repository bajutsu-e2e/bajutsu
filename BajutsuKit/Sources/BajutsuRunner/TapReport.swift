/// What a tap step reports beyond its status.
internal struct TapReport {
    internal var verdict: StepVerdict = .passed
    internal var element: ResolvableElement?
    internal var resolution: SelectorFailure?
    internal var synthesisId: String?
}
