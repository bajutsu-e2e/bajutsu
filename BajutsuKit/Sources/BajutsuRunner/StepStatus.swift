/// The closed status vocabulary of `ScenarioStepResult.status` (BE-0408).
internal enum StepStatus: String, Equatable {
    case failed = "failed"
    case notFound = "not-found"
    case notHittable = "not-hittable"
    // swift-format's `AlwaysUseLowerCamelCase` accepts it; SwiftLint's `identifier_name` length does not.
    case ok = "ok"  // swiftlint:disable:this identifier_name
    case stale = "stale"
    case timeout = "timeout"
    case valueNotFound = "value-not-found"
}
