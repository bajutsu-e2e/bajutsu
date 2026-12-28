import Foundation

internal struct HTTPResponse {
    internal let statusCode: Int
    internal let contentType: String
    internal let body: Data
    internal var headers: [String: String] = [:]

    internal static func json(_ statusCode: Int, _ object: [String: Any]) -> Self {
        let data: Data = (try? JSONSerialization.data(withJSONObject: object)) ?? Data()
        return Self(statusCode: statusCode, contentType: "application/json", body: data)
    }

    internal static func png(_ data: Data) -> Self {
        Self(statusCode: HTTPStatusCode.success, contentType: "image/png", body: data)
    }

    internal static func error(_ statusCode: Int, _ message: String) -> Self {
        json(statusCode, ["status": "error", "message": message])
    }
}
