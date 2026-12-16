/// A step's status and, when it is not `ok`, what to say about it.
internal struct StepVerdict: Equatable {
    internal static let passed = Self(status: .ok, message: nil)

    internal var status: StepStatus
    internal var message: String?
}
