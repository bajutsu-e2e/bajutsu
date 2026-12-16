import Dispatch
import Foundation

/// A blocking loopback GET, shared by the tests that drive a live `HTTPServer`.
internal enum HTTPTestClient {
    private static let requestTimeout: TimeInterval = 3
    private static let waitSeconds: Int = 4
    /// The secret the tests start a `RunnerServer` with, and present on every request by default.
    internal static let token: String = "test-runner-token"

    internal static func get(port: UInt16, path: String) -> (status: Int?, data: Data?) {
        Self.get(port: port, path: path, token: Self.token)
    }

    /// `get` presenting *token*, or no `Authorization` header when it is nil.
    internal static func get(port: UInt16, path: String, token: String?) -> (status: Int?, data: Data?) {
        let sem: DispatchSemaphore = .init(value: 0)
        var status: Int?
        var payload: Data?
        let config: URLSessionConfiguration = .ephemeral
        config.timeoutIntervalForRequest = requestTimeout
        let session: URLSession = .init(configuration: config)
        guard let url = URL(string: "http://127.0.0.1:\(port)\(path)") else {
            preconditionFailure("the loopback URL for \(path) did not parse")
        }
        var request: URLRequest = .init(url: url)
        if let token {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        session.dataTask(with: request) { data, response, _ in
            status = (response as? HTTPURLResponse)?.statusCode
            payload = data
            sem.signal()
        }
        .resume()
        _ = sem.wait(timeout: .now() + .seconds(waitSeconds))
        return (status, payload)
    }
}
