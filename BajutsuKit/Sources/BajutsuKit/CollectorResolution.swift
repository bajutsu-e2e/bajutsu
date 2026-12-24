import Foundation

/// Which of the offered collector URLs this app reports to, found in the background on a real device.
///
/// A real device is offered one collector URL per host address (`BajutsuNet.candidateURLs`) and
/// keeps the first that answers its probe. The search must not block the launch, and it cannot
/// settle quickly on a fresh install: iOS holds every local-network connection until the user
/// answers the Local Network prompt, which the run's own alert guard answers only once the app is
/// up. So the search retries until a candidate answers or `deadline` passes, and reports made
/// meanwhile wait in a buffer, sent in order once a collector is known. Without that buffer the
/// launch's earliest exchanges would be lost, and a network assertion on them would fail.
internal final class CollectorResolution: @unchecked Sendable {
    /// Hands one report on for delivery.
    ///
    /// Called with the lock held while the buffer is flushed, so it must return without waiting and
    /// must not call back into this instance.
    internal typealias Post = (_ payload: [String: Any], _ url: URL, _ stream: ReportStream) -> Void

    /// A report waiting for the collector: its JSON body and the stream it belongs to.
    internal struct Pending {
        internal let payload: [String: Any]
        internal let stream: ReportStream
    }

    /// How long a search runs, how often it retries, and what it asks each candidate.
    internal struct SearchPolicy {
        private static let appDeadline: TimeInterval = 120
        private static let appRetry: TimeInterval = 1

        /// What the app runs: the real probe, retried each second for two minutes.
        internal static let app = Self(deadline: appDeadline, retry: appRetry, probe: BajutsuNet.pingCollector)

        internal let deadline: TimeInterval
        internal let retry: TimeInterval
        internal let probe: BajutsuNet.CollectorProbe
    }

    private static let defaultCapacity: Int = 1_000
    private let lock: NSLock = .init()
    private var resolved: URL?
    private var searching: Bool = false
    private var buffer: [Pending] = []
    private let capacity: Int
    private let post: Post

    /// Reports dropped because the buffer was full: a long search loses the newest, and says so in
    /// the device log, where a partial network record would otherwise have no explanation.
    internal private(set) var dropped: Int = 0

    /// The collector, once one answered.
    internal var url: URL? {
        self.lock.lock()
        defer { self.lock.unlock() }
        return self.resolved
    }

    /// Whether a report made now will be delivered: a collector is known, or still being looked for.
    internal var isExpected: Bool {
        self.lock.lock()
        defer { self.lock.unlock() }
        return self.resolved != nil || self.searching
    }

    internal init(capacity: Int, post: @escaping Post) {
        self.capacity = capacity
        self.post = post
    }

    internal convenience init(post: @escaping Post) {
        self.init(capacity: Self.defaultCapacity, post: post)
    }

    private static func target(_ url: URL, _ stream: ReportStream) -> URL {
        stream.path.map { url.appendingPathComponent($0) } ?? url
    }

    /// Take `url` as the collector at once, with no search (the Simulator's single URL).
    internal func settle(_ url: URL?) {
        self.lock.lock()
        self.resolved = url
        self.searching = false
        self.lock.unlock()
    }

    /// Search `candidates` in the background until one answers or the policy's `deadline` passes.
    ///
    /// `onSettled` runs once with the chosen URL, or nil when the search gave up, after the buffer
    /// has been flushed or discarded. A repeat call (`startIfEnabled()` again) does nothing and never
    /// calls `onSettled` while a search runs or once a collector is known: a second search that gave
    /// up would discard the reports the first search still holds, or clear the collector it found.
    internal func search(
        _ candidates: [URL],
        credential: CollectorCredential?,
        policy: SearchPolicy,
        onSettled: @escaping (URL?) -> Void
    ) {
        self.lock.lock()
        guard self.resolved == nil, !self.searching else {
            self.lock.unlock()
            return
        }
        self.searching = true
        self.lock.unlock()
        DispatchQueue.global(qos: .utility).async { [self] in
            let end: Date = .init().addingTimeInterval(policy.deadline)
            var found: URL?
            repeat {
                found = BajutsuNet.reachableCollector(candidates, credential: credential, probe: policy.probe)
                if found == nil, Date() < end {
                    Thread.sleep(forTimeInterval: policy.retry)
                }
            } while found == nil && Date() < end
            self.finish(found)
            onSettled(found)
        }
    }

    /// Send `payload` to the collector now, hold it while one is being looked for, or drop it.
    internal func send(_ payload: [String: Any], stream: ReportStream) {
        self.lock.lock()
        if let resolved {
            self.lock.unlock()
            self.post(payload, Self.target(resolved, stream), stream)
            return
        }
        if self.searching {
            if self.buffer.count < self.capacity {
                self.buffer.append(Pending(payload: payload, stream: stream))
            } else {
                self.dropped += 1
                if self.dropped == 1 {
                    NSLog("BajutsuKit: collector buffer full (%d reports); dropping newer ones", self.capacity)
                }
            }
        }
        self.lock.unlock()
    }

    private func finish(_ url: URL?) {
        // Held until the buffer is flushed: a `send` that saw the collector any earlier would post
        // ahead of the older reports still waiting.
        self.lock.lock()
        defer { self.lock.unlock() }
        self.resolved = url
        self.searching = false
        let held: [CollectorResolution.Pending] = self.buffer
        self.buffer = []
        guard let url else {
            NSLog("BajutsuKit: no collector answered; discarding %d held reports", held.count)
            return
        }
        if self.dropped > 0 {
            NSLog("BajutsuKit: collector found; %d reports were dropped while searching", self.dropped)
        }
        for report in held {
            self.post(report.payload, Self.target(url, report.stream), report.stream)
        }
    }

    deinit {
        // `BajutsuNet.resolution` lives as long as the process; a search retains its own instance.
    }
}
