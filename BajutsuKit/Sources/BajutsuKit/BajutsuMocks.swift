import Foundation

/// Holds the stub rules for the process.
///
/// Loaded from the launch env, and replaced whole when the control channel delivers a mid-scenario
/// stub table (BE-0365 unit 4); the first matching rule wins (declaration order).
///
/// Locked because the two sides run on different threads: `stub(for:body:)` is called from
/// URLProtocol's loading threads while a replacement lands on the main thread, and a request must
/// see either the old table or the new one, never a torn read.
internal final class BajutsuMocks {
    internal static let shared: BajutsuMocks = .init()

    private static let defaultStatus: Int = 200
    private static let millisecondsPerSecond: Double = 1_000.0

    private let lock: NSLock = .init()
    private var storage: [BajutsuMockRule] = []

    internal var rules: [BajutsuMockRule] {
        self.lock.lock()
        defer { self.lock.unlock() }
        return self.storage
    }

    /// Why `objects` is not a table the app can install as written, or nil when it is.
    ///
    /// `parse` is lenient on purpose for the launch env, defaulting whatever it cannot read. A table
    /// arriving on the control channel is acknowledged back to bajutsu, though, and "applied" there
    /// has to mean the rules the scenario wrote: a missing `match` would otherwise install a stub
    /// answering every request, and a pattern ICU cannot compile would never match, both reported
    /// as success (BE-0365 unit 4).
    internal static func problem(in objects: [[String: Any]]) -> String? {
        for (index, object) in objects.enumerated() {
            if let reason = problem(inRule: object) {
                return "mocks[\(index)]: \(reason)"
            }
        }
        return nil
    }

    private static func problem(inRule object: [String: Any]) -> String? {
        guard let match = object["match"] as? [String: Any] else {
            return "no 'match' object"
        }
        if let reason = problem(inMatch: match) {
            return reason
        }
        guard let respondValue = object["respond"] else {
            return nil
        }
        guard let respond = respondValue as? [String: Any] else {
            return "'respond' is not an object"
        }
        return problem(inRespond: respond)
    }

    private static func problem(inMatch match: [String: Any]) -> String? {
        for key in ["method", "url", "urlMatches", "path", "pathMatches", "bodyMatches"] {
            if let value = match[key], !(value is String) {
                return "match.\(key) is not a string"
            }
        }
        for key in ["urlMatches", "pathMatches", "bodyMatches"] {
            guard let pattern = match[key] as? String else {
                continue
            }
            do {
                _ = try NSRegularExpression(pattern: pattern)
            } catch {
                return "match.\(key) is not a valid pattern: \(pattern)"
            }
        }
        return nil
    }

    private static func problem(inRespond respond: [String: Any]) -> String? {
        if let status = respond["status"], number(status) == nil {
            return "respond.status is not a number"
        }
        if let headers = respond["headers"], !(headers is [String: String]) {
            return "respond.headers is not a map of strings"
        }
        if let body = respond["body"], !(body is String) {
            return "respond.body is not a string"
        }
        if let delay = respond["delayMs"], number(delay) == nil {
            return "respond.delayMs is not a number"
        }
        return nil
    }

    // `NSNumber` is what `JSONSerialization` yields, and it accepts every JSON number (and boolean)
    // where `as? Int` would reject a fractional one.
    // swiftlint:disable:next legacy_objc_type
    private static func number(_ value: Any?) -> NSNumber? {
        // swiftlint:disable:next legacy_objc_type
        value as? NSNumber
    }

    private static func parse(_ object: [String: Any]) -> BajutsuMockRule? {
        let match: [String: Any] = object["match"] as? [String: Any] ?? [:]
        let respond: [String: Any] = object["respond"] as? [String: Any] ?? [:]
        return BajutsuMockRule(
            method: match["method"] as? String,
            url: match["url"] as? String,
            urlMatches: match["urlMatches"] as? String,
            path: match["path"] as? String,
            pathMatches: match["pathMatches"] as? String,
            bodyMatches: match["bodyMatches"] as? String,
            status: number(respond["status"])?.intValue ?? defaultStatus,
            headers: respond["headers"] as? [String: String] ?? [:],
            body: Data((respond["body"] as? String ?? "").utf8),
            delaySeconds: (number(respond["delayMs"])?.doubleValue ?? 0) / millisecondsPerSecond
        )
    }

    internal func load(_ environment: [String: String]) {
        guard let raw = environment["BAJUTSU_MOCKS"],
            let data = raw.data(using: .utf8),
            let array = try? JSONSerialization.jsonObject(with: data) as? [[String: Any]]
        else {
            return
        }
        self.replace(with: array)
    }

    /// Replace the whole table — never merge — so the rules after the call are exactly `objects`,
    /// in the same wire shape `BAJUTSU_MOCKS` carries; an empty array removes every stub.
    internal func replace(with objects: [[String: Any]]) {
        let parsed: [BajutsuMockRule] = objects.compactMap(Self.parse)
        self.lock.lock()
        defer { self.lock.unlock() }
        self.storage = parsed
    }

    internal func stub(for request: URLRequest, body: Data?) -> BajutsuMockRule? {
        self.rules.first { $0.matches(request, body: body) }
    }

    deinit {
        // `shared` lives as long as the process, and a test's own instance holds only memory.
    }
}
