import Foundation

/// Carries one request's phase timings from its handler to the reply's header (BE-0590 Unit 1).
///
/// The header stays outside `openapi.yaml`: it is a diagnostic the driver reads only for its trace,
/// so neither side depends on the other sending or reading it.
internal final class PhaseReport: @unchecked Sendable {
    internal static let headerName: String = "Bajutsu-Phases"

    /// The report of the request the current task is answering.
    @TaskLocal internal static var current: PhaseReport?

    /// Written by the main-thread work before the handler's continuation resumes, read after it.
    internal var phases: [String: Double] = [:]

    /// `name=milliseconds` pairs in name order, nil when the request measured nothing.
    internal var headerValue: String? {
        guard !self.phases.isEmpty else {
            return nil
        }
        return self.phases
            .sorted { $0.key < $1.key }
            .map { "\($0.key)=\(String(format: "%.3f", $0.value))" }
            .joined(separator: ",")
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
