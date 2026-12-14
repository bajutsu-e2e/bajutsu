import Foundation

/// How the app proves this run's token to the collector, and checks that an answer came from it.
///
/// A real device reaches the collector over cleartext HTTP on a network the host does not control,
/// so a token sent as a bearer header would be readable by anyone on the route (BE-0459). When the
/// host announces the signed scheme (`BAJUTSU_COLLECTOR_AUTH=hmac`), each request instead carries an
/// HMAC-SHA256 of its method, path, a fresh nonce, and its body, keyed by the token; the collector
/// signs its answer against that nonce. Without the announcement — an older Bajutsu — the app sends
/// the bearer header it always did, so a newer kit keeps working against it.
internal struct CollectorCredential: Equatable {
    /// The value of `BAJUTSU_COLLECTOR_AUTH` that turns signing on.
    internal static let signedScheme: String = "hmac"

    internal let token: String
    /// Sign each request rather than send the token, because the host announced the scheme.
    internal let signs: Bool

    internal init(token: String, signs: Bool) {
        self.token = token
        self.signs = signs
    }

    /// The credential the launch environment carries, or nil when bajutsu injected no token.
    internal init?(token: String?, auth: String?) {
        guard let token, !token.isEmpty else {
            return nil
        }
        self.init(token: token, signs: auth == Self.signedScheme)
    }

    /// The credential in the app's launch environment, read from the keys the host injects.
    internal init?(environment: [String: String]) {
        self.init(
            token: environment["BAJUTSU_COLLECTOR_TOKEN"],
            auth: environment["BAJUTSU_COLLECTOR_AUTH"]
        )
    }

    /// Authorize `request` for the collector.
    ///
    /// Returns the nonce its answer is signed against, or nil for a bearer request, whose answer carries
    /// nothing to check.
    internal func authorize(_ request: inout URLRequest) -> String? {
        guard self.signs else {
            request.setValue("Bearer \(self.token)", forHTTPHeaderField: "Authorization")
            return nil
        }
        let nonce: String = CollectorSigning.newNonce()
        let path: String = request.url.map(CollectorSigning.canonicalPath) ?? "/"
        let header: String = CollectorSigning.authorization(
            token: self.token,
            method: request.httpMethod ?? "GET",
            path: path,
            nonce: nonce,
            body: request.httpBody ?? Data()
        )
        request.setValue(header, forHTTPHeaderField: "Authorization")
        return nonce
    }

    /// Whether an answer is one this run's collector wrote for the request that carried `nonce`.
    ///
    /// A bearer request has nothing to verify, so its answer is taken as it always was. A signed
    /// one fails closed, a missing nonce included, so a call site that drops the nonce `authorize`
    /// returned cannot turn verification off.
    internal func accepts(_ response: HTTPURLResponse?, body: Data?, nonce: String?) -> Bool {
        guard self.signs else {
            return true
        }
        guard let nonce, let response,
            let presented = response.value(forHTTPHeaderField: CollectorSigning.answerHeader)
        else {
            return false
        }
        let expected: String = CollectorSigning.answerSignature(
            token: self.token,
            nonce: nonce,
            status: response.statusCode,
            body: body ?? Data()
        )
        return CollectorSigning.matches(expected, presented)
    }
}
