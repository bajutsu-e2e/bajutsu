import Foundation

internal struct HTTPRequest {
    internal let method: String
    internal let path: String
    internal let body: Data?
}
