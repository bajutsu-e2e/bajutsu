/// Who may call the runner: only the host that spawned it, which proves itself with the per-spawn
/// secret it injected as `BAJUTSU_RUNNER_TOKEN`.
///
/// The runner binds loopback only, but iOS loopback is not isolated between apps, and on the
/// Simulator it is the host Mac's own — while the routes behind this gate drive the whole device.
internal struct RunnerAuth {
    /// The secret a request must present, or nil when the host named none — then nothing but
    /// `/health` is answered, so a runner is never left open by an environment that forgot it.
    internal let token: String?

    internal init(token: String?) {
        self.token = token.flatMap { $0.isEmpty ? nil : $0 }
    }

    /// Compare without an early exit, so timing reveals nothing of the secret.
    internal static func matches(_ expected: String, _ presented: String) -> Bool {
        let secret = [UInt8](expected.utf8)
        let offered = [UInt8](presented.utf8)
        guard secret.count == offered.count else {
            return false
        }
        return zip(secret, offered).reduce(UInt8(0)) { $0 | ($1.0 ^ $1.1) } == 0
    }

    /// Whether *request* may reach a handler.
    ///
    /// `GET /health` is answered without the secret: it touches no XCUITest state and states only
    /// the protocol number, which is what lets a Bajutsu from before the token read the mismatch
    /// and say "rebuild the runner" instead of failing on an unexplained refusal (BE-0563).
    internal func admits(_ request: HTTPRequest) -> Bool {
        let route: String.SubSequence? =
            request.path.split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false).first
        if request.method == "GET", route == "/health" {
            return true
        }
        guard let token, let presented = request.bearer else {
            return false
        }
        return Self.matches(token, presented)
    }
}
