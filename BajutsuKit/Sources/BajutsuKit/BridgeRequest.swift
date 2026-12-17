import Foundation

/// One request the WebView bridge read off its socket.
internal struct BridgeRequest {
    internal let method: String
    internal let path: String
    /// The bearer token the request presented, empty when it carried none.
    internal let token: String
    internal let body: Data?
}
