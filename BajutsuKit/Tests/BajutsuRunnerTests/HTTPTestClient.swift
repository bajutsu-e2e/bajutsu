import Dispatch
import Foundation

/// A blocking loopback GET, shared by the tests that drive a live `HTTPServer`.
enum HTTPTestClient {
    /// The secret the tests start a `RunnerServer` with, and present on every request by default.
    static let token = "test-runner-token"

    static func get(
        port: UInt16, path: String, token: String? = HTTPTestClient.token
    ) -> (status: Int?, data: Data?) {
        let sem = DispatchSemaphore(value: 0)
        var status: Int?
        var payload: Data?
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 3
        let session = URLSession(configuration: config)
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(port)\(path)")!)
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        session.dataTask(with: request) { data, response, _ in
            status = (response as? HTTPURLResponse)?.statusCode
            payload = data
            sem.signal()
        }.resume()
        _ = sem.wait(timeout: .now() + 4)
        return (status, payload)
    }
}
