import Foundation

/// The statuses BajutsuKit's two in-app responders answer with.
internal enum LoopbackHTTPStatus: Int {
    case badRequest = 400
    case notFound = 404
    case serviceUnavailable = 503
    case success = 200
    case unauthorized = 401

    internal var reason: String {
        switch self {
        case .badRequest:
            "Bad Request"

        case .notFound:
            "Not Found"

        case .serviceUnavailable:
            "Service Unavailable"

        case .success:
            "OK"

        case .unauthorized:
            "Unauthorized"
        }
    }
}
