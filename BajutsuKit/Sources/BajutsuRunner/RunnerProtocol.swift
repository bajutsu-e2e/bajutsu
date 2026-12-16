/// The protocol number `GET /health` states (BE-0563).
///
/// Bajutsu requires an exact match with its own
/// `IOS_RUNNER_PROTOCOL` (`bajutsu/common/devices/runner_protocol.py`), so raise both together when
/// the two sides stop being compatible.
internal enum RunnerProtocol {
    internal static let version: Int = 2
}
