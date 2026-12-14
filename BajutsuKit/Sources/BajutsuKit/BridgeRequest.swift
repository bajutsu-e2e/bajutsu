import Foundation

/// One request the WebView bridge read off its socket.
internal struct BridgeRequest {
    internal let method: String
    internal let path: String
    internal let body: Data?
}
