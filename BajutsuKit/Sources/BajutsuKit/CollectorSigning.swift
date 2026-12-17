import CryptoKit
import Foundation

/// The scheme's two canonical forms, byte for byte the same as the collector's `_hmac_auth.py`; the
/// fixed vectors in `tests/fixtures/be0459/` pin the two sides together.
internal enum CollectorSigning {
    internal static let scheme: String = "Bajutsu-HMAC-SHA256"
    internal static let answerHeader: String = "X-Bajutsu-Signature"

    private static let nonceByteCount: Int = 16

    /// Sixteen bytes from the system's cryptographically secure generator, encoded for the header.
    internal static func newNonce() -> String {
        var generator: SystemRandomNumberGenerator = .init()
        return base64url(Data((0..<nonceByteCount).map { _ in UInt8.random(in: .min ... .max, using: &generator) }))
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
        let lhs: [String.UTF8View.Element] = Array(expected.utf8)
        let rhs: [String.UTF8View.Element] = Array(presented.utf8)
        guard lhs.count == rhs.count else {
            return false
        }
        return zip(lhs, rhs).reduce(UInt8(0)) { $0 | ($1.0 ^ $1.1) } == 0
    }

    private static func mac(_ token: String, _ lines: [String]) -> String {
        let canonical: Data = .init(lines.joined(separator: "\n").utf8)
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
