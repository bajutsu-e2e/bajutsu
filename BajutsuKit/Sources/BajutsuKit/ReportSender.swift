import Foundation

/// Delivers reports to the collector one at a time, in the order they were posted.
///
/// The collector keeps exchanges in arrival order and `requestSequence` reads that as completion
/// order. Concurrent POSTs can overtake one another on parallel connections, so each one waits for
/// the collector's answer (or the request's failure) before the next is sent.
internal final class ReportSender: @unchecked Sendable {
    /// Bounds how long a collector that stops answering holds back the reports behind it.
    private static let timeout: TimeInterval = 10
    /// The most one report is waited for: `timeout` only bounds idle time, not the whole task, and a
    /// completion that never arrives must not stall every report behind it.
    private static let answerWait: TimeInterval = 20

    /// Also keeps serialization and signing off the caller's thread.
    private let queue: DispatchQueue = .init(label: "dev.bajutsu.report-sender", qos: .utility)

    /// Queue `payload` for delivery, without waiting for it.
    internal func post(
        _ payload: [String: Any],
        to url: URL,
        credential: CollectorCredential?,
        session: URLSession
    ) {
        self.queue.async {
            guard var req = BajutsuNet.postRequest(payload, to: url, credential: credential) else {
                return
            }
            req.timeoutInterval = Self.timeout
            let answered: DispatchSemaphore = .init(value: 0)
            let task: URLSessionDataTask = session.dataTask(with: req) { _, _, _ in answered.signal() }
            task.resume()
            _ = answered.wait(timeout: .now() + Self.answerWait)
        }
    }

    deinit {
        // `BajutsuNet` holds its instance for the life of the process.
    }
}
