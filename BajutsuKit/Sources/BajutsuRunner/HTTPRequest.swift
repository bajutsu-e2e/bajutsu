import Foundation

internal struct HTTPRequest {
    internal let method: String
    internal let path: String
    internal let body: Data?
    /// The `Authorization: Bearer` credential the request carried, or nil when it carried none.
    internal var bearer: String?
}
