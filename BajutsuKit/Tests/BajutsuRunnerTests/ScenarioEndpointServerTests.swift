import Foundation
import XCTest

@testable import BajutsuRunner

/// `POST /scenario` through the live server.
internal final class ScenarioEndpointServerTests: XCTestCase {
    private let provider: FakeElementProvider = .init()

    private func post(port: UInt16, body: Data) throws -> (status: Int?, body: Data) {
        let url: URL = try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)/scenario"))
        var request: URLRequest = .init(url: url)
        request.httpMethod = "POST"
        request.setValue("Bearer \(HTTPTestClient.token)", forHTTPHeaderField: "Authorization")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = body
        let arrived: XCTestExpectation = self.expectation(description: "POST /scenario")
        var status: Int?
        var reply: Data = .init()
        URLSession.shared.dataTask(with: request) { data, response, _ in
            status = (response as? HTTPURLResponse)?.statusCode
            reply = data ?? Data()
            arrived.fulfill()
        }
        .resume()
        self.wait(for: [arrived], timeout: 10)
        return (status, reply)
    }

    /// The request half of `tests/fixtures/be0408/protocol/scenario_tap_then_wait.json`.
    private func fixtureRequest() throws -> Data {
        let fixture: URL = .init(fileURLWithPath: #filePath)
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("tests/fixtures/be0408/protocol/scenario_tap_then_wait.json")
        let document: JSONObject = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: fixture)) as? JSONObject
        )
        return try JSONSerialization.data(withJSONObject: try XCTUnwrap(document["request"]))
    }

    internal func testScenarioBundleOverTheLiveServer() throws {
        self.provider.elementsToReturn = [stepElement("settings.open", frame: (0, 0, 10, 10))]
        var tapped: Bool = false
        let fake: FakeElementProvider = self.provider
        fake.beforeQueryElements = {
            if !tapped, !fake.tapCalls.isEmpty {
                tapped = true
                fake.elementsToReturn = [stepElement("settings.reindex", frame: (0, 40, 200, 40))]
            }
        }
        let server = RunnerServer(provider: self.provider, token: HTTPTestClient.token)
        let port: UInt16 = try server.start()
        defer { server.stop() }

        let response: (status: Int?, body: Data) = try self.post(port: port, body: try self.fixtureRequest())

        XCTAssertEqual(response.status, 200, String(bytes: response.body, encoding: .utf8) ?? "")
        let reply: JSONObject = try XCTUnwrap(JSONSerialization.jsonObject(with: response.body) as? JSONObject)
        let results: JSONArray = try XCTUnwrap(reply["results"] as? JSONArray)
        XCTAssertEqual(results.map { $0["status"] as? String }, ["ok", "ok", "ok"])
        XCTAssertEqual(self.provider.tapCalls.count, 1)
        XCTAssertEqual((results[0]["element"] as? JSONObject)?["identifier"] as? String, "settings.open")
        let timing: JSONObject = try XCTUnwrap(results[1]["timing"] as? JSONObject)
        XCTAssertEqual(Set(timing.keys), ["totalMs", "snapshotMs", "resolveMs", "actuateMs", "sleepMs", "polls"])
        XCTAssertNotNil((reply["timing"] as? JSONObject)?["queueMs"])
        XCTAssertNil(results[1]["elements"], "the executor keeps the tree off the reply")
        // The interruption drain folds in as on `/tap`, present and empty when nothing was tapped.
        XCTAssertEqual(reply["labels"] as? [String], [])
        XCTAssertEqual(reply["unmatched"] as? [[String]], [])
    }

    internal func testAMismatchedPayloadIsABadRequest() throws {
        let server = RunnerServer(provider: self.provider, token: HTTPTestClient.token)
        let port: UInt16 = try server.start()
        defer { server.stop() }
        let body: Data = try JSONSerialization.data(withJSONObject: [
            "steps": [["kind": "wait", "payload": ["mode": "for", "timeoutMs": 10, "pollBudgetMs": 10]]]
        ])

        let response: (status: Int?, body: Data) = try self.post(port: port, body: body)

        XCTAssertEqual(response.status, 400)
        XCTAssertEqual(self.provider.queryElementsCalls, 0)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
