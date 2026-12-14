import Foundation
import XCTest

@testable import BajutsuRunner

internal final class IntegrationTests: XCTestCase {
    private let provider: FakeElementProvider = .init()
    private lazy var server: RunnerServer = .init(provider: provider)
    private var port: UInt16 = 0

    override internal func setUpWithError() throws {
        try super.setUpWithError()
        port = try server.start()
    }

    override internal func tearDown() {
        server.stop()
        super.tearDown()
    }

    private func get(_ path: String) throws -> (Data?, HTTPURLResponse?) {
        let expectation = XCTestExpectation(description: "GET \(path)")
        var resultData: Data?
        var resultResponse: HTTPURLResponse?
        let url: URL = try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)\(path)"))
        URLSession.shared.dataTask(with: url) { data, response, _ in
            resultData = data
            resultResponse = response as? HTTPURLResponse
            expectation.fulfill()
        }
        .resume()
        wait(for: [expectation], timeout: 5)
        return (resultData, resultResponse)
    }

    private func post(_ path: String, json: [String: Any]) throws -> (Data?, HTTPURLResponse?) {
        let expectation = XCTestExpectation(description: "POST \(path)")
        var resultData: Data?
        var resultResponse: HTTPURLResponse?
        var request: URLRequest = .init(url: try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)\(path)")))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: json)
        URLSession.shared.dataTask(with: request) { data, response, _ in
            resultData = data
            resultResponse = response as? HTTPURLResponse
            expectation.fulfill()
        }
        .resume()
        wait(for: [expectation], timeout: 5)
        return (resultData, resultResponse)
    }

    private func parseJSON(_ data: Data?) -> JSONObject? {
        guard let data else {
            return nil
        }
        return try? JSONSerialization.jsonObject(with: data) as? JSONObject
    }

    internal func testHealthEndpoint() throws {
        let (data, response) = try get("/health")
        XCTAssertEqual(response?.statusCode, 200)
        XCTAssertEqual(parseJSON(data)?["status"] as? String, "ready")
    }

    internal func testElementsAndTapRoundTrip() throws {
        let backing = NSObject()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "submit",
                label: "Submit",
                value: nil,
                traits: ["button"],
                frame: (10, 20, 80, 44),
                backingElement: backing
            )
        ]

        let (elemData, _) = try get("/elements")
        let elemJSON: JSONObject? = parseJSON(elemData)
        let elements: JSONArray? = elemJSON?["elements"] as? [JSONObject]
        XCTAssertEqual(elements?.count, 1)

        let handle: String? = elements?.first?["handle"] as? String
        XCTAssertNotNil(handle)
        XCTAssertEqual(elements?.first?["identifier"] as? String, "submit")
        XCTAssertEqual(elements?.first?["frame"] as? [Double], [10, 20, 80, 44])

        let (tapData, tapResponse) = try post("/tap", json: ["handle": try XCTUnwrap(handle)])
        XCTAssertEqual(tapResponse?.statusCode, 200)
        XCTAssertEqual(parseJSON(tapData)?["status"] as? String, "ok")
        XCTAssertEqual(provider.tapCalls.count, 1)
        XCTAssertIdentical(provider.tapCalls[0].backingElement, backing)
    }

    internal func testStaleHandleAfterRefresh() throws {
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "a",
                label: nil,
                value: nil,
                traits: [],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        ]
        let (firstData, _) = try get("/elements")
        let firstHandle: String =
            try XCTUnwrap((parseJSON(firstData)?["elements"] as? [JSONObject])?.first?["handle"] as? String)

        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "b",
                label: nil,
                value: nil,
                traits: [],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        ]
        _ = try get("/elements")

        let (tapData, _) = try post("/tap", json: ["handle": firstHandle])
        XCTAssertEqual(parseJSON(tapData)?["status"] as? String, "stale")
    }

    internal func testScreenshotReturnsRawPNG() throws {
        let png = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        provider.screenshotData = png

        let (data, response) = try get("/screenshot")
        XCTAssertEqual(response?.statusCode, 200)
        XCTAssertEqual(data, png)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
