import Foundation

/// One deterministic stub parsed from the BAJUTSU_MOCKS launch env.
///
/// When an outgoing request matches, BajutsuURLProtocol returns the canned response instead of hitting the
/// network (so a test does not depend on a live server). The match fields mirror bajutsu's
/// request matcher (method / url / urlMatches / path / pathMatches / bodyMatches).
internal struct BajutsuMockRule {
    internal let method: String?
    internal let url: String?
    internal let urlMatches: String?
    internal let path: String?
    internal let pathMatches: String?
    internal let bodyMatches: String?
    internal let status: Int
    internal let headers: [String: String]
    internal let body: Data
    internal let delaySeconds: TimeInterval

    private static func hit(_ pattern: String, _ text: String) -> Bool {
        text.range(of: pattern, options: .regularExpression) != nil
    }

    internal func matches(_ request: URLRequest, body: Data?) -> Bool {
        if let method, method.uppercased() != (request.httpMethod ?? "GET").uppercased() {
            return false
        }
        let urlString: String = request.url?.absoluteString ?? ""
        if let url, url != urlString {
            return false
        }
        if let urlMatches, !Self.hit(urlMatches, urlString) {
            return false
        }
        let requestPath: String = request.url?.path ?? ""
        if let path, path != requestPath {
            return false
        }
        if let pathMatches, !Self.hit(pathMatches, requestPath) {
            return false
        }
        if let bodyMatches {
            let text: String = body.flatMap { String(data: $0, encoding: .utf8) } ?? ""
            if !Self.hit(bodyMatches, text) {
                return false
            }
        }
        return true
    }
}
