import CryptoKit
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
    internal let token: String
    /// Sign each request rather than send the token, because the host announced the scheme.
    internal let signs: Bool

    /// The value of `BAJUTSU_COLLECTOR_AUTH` that turns signing on.
    internal static let signedScheme: String = "hmac"

    internal init(token: String, signs: Bool) {
        self.token = token
        self.signs = signs
    }

    /// The credential the launch environment carries, or nil when bajutsu injected no token.
    internal init?(token: String?, auth: String?) {
        guard let token, !token.isEmpty else { return nil }
        self.init(token: token, signs: auth == Self.signedScheme)
    }

    /// The credential in the app's launch environment, read from the keys the host injects.
    internal init?(environment: [String: String]) {
        self.init(
            token: environment["BAJUTSU_COLLECTOR_TOKEN"],
            auth: environment["BAJUTSU_COLLECTOR_AUTH"]
        )
    }

    /// Authorize `request` for the collector. Returns the nonce its answer is signed against, or
    /// nil for a bearer request, whose answer carries nothing to check.
    internal func authorize(_ request: inout URLRequest) -> String? {
        guard signs else {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
            return nil
        }
        let nonce: String = CollectorSigning.newNonce()
        let path: String = request.url.map(CollectorSigning.canonicalPath) ?? "/"
        let header: String = CollectorSigning.authorization(
            token: token,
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
        guard signs else { return true }
        guard let nonce, let response,
            let presented = response.value(forHTTPHeaderField: CollectorSigning.answerHeader)
        else { return false }
        let expected: String = CollectorSigning.answerSignature(
            token: token,
            nonce: nonce,
            status: response.statusCode,
            body: body ?? Data()
        )
        return CollectorSigning.matches(expected, presented)
    }
}

/// The scheme's two canonical forms, byte for byte the same as the collector's `_hmac_auth.py`; the
/// fixed vectors in `tests/fixtures/be0459/` pin the two sides together.
internal enum CollectorSigning {
    internal static let scheme: String = "Bajutsu-HMAC-SHA256"
    internal static let answerHeader: String = "X-Bajutsu-Signature"

    /// Sixteen bytes from the system's cryptographically secure generator, encoded for the header.
    internal static func newNonce() -> String {
        var generator = SystemRandomNumberGenerator()
        return base64url(Data((0..<16).map { _ in UInt8.random(in: .min ... .max, using: &generator) }))
    }

    /// The path a signature covers: still percent-encoded, as the request line carries it, without
    /// the query, and `/` for a URL with no path — the collector's bare report URL.
    internal static func canonicalPath(_ url: URL) -> String {
        let path: String = URLComponents(url: url, resolvingAgainstBaseURL: false)?.percentEncodedPath ?? ""
        return path.isEmpty ? "/" : path
    }

    internal static func requestSignature(
        token: String,
        method: String,
        path: String,
        nonce: String,
        body: Data
    ) -> String {
        mac(token, ["bajutsu-request-v1", method, path, nonce, hexDigest(body)])
    }

    internal static func answerSignature(token: String, nonce: String, status: Int, body: Data) -> String {
        mac(token, ["bajutsu-answer-v1", nonce, String(status), hexDigest(body)])
    }

    internal static func authorization(
        token: String,
        method: String,
        path: String,
        nonce: String,
        body: Data
    ) -> String {
        let signature: String = requestSignature(
            token: token,
            method: method,
            path: path,
            nonce: nonce,
            body: body
        )
        return "\(scheme) nonce=\(nonce), signature=\(signature)"
    }

    /// Unpadded base64url, the encoding of every nonce and signature in the scheme.
    internal static func base64url(_ data: Data) -> String {
        data.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }

    /// Compare two encoded signatures without an early exit, so timing reveals nothing of either.
    internal static func matches(_ expected: String, _ presented: String) -> Bool {
        let a: [String.UTF8View.Element] = Array(expected.utf8)
        let b: [String.UTF8View.Element] = Array(presented.utf8)
        guard a.count == b.count else { return false }
        return zip(a, b).reduce(UInt8(0)) { $0 | ($1.0 ^ $1.1) } == 0
    }

    private static func mac(_ token: String, _ lines: [String]) -> String {
        let canonical = Data(lines.joined(separator: "\n").utf8)
        let code: HashedAuthenticationCode<SHA256> = HMAC<SHA256>.authenticationCode(
            for: canonical,
            using: SymmetricKey(data: Data(token.utf8))
        )
        return base64url(Data(code))
    }

    private static func hexDigest(_ data: Data) -> String {
        SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined()
    }
}
