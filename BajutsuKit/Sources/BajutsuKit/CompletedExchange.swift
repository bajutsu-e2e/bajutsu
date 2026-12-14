import Foundation

/// One finished request and what came back, as the interceptor hands it to `BajutsuNet.report`.
internal struct CompletedExchange {
    internal let request: URLRequest
    internal let requestBody: Data?
    internal let response: URLResponse?
    internal let body: Data
    internal let startedAt: Date
    internal let error: Error?
    internal let mocked: Bool
}
