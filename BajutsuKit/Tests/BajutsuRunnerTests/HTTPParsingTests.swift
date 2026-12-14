import Foundation
import XCTest

@testable import BajutsuRunner

internal final class HTTPParsingTests: XCTestCase {
    internal func testJsonResponseProducesValidJSON() throws {
        let response = HTTPResponse.json(200, ["status": "ready"])
        let parsed: JSONObject? = try JSONSerialization.jsonObject(with: response.body) as? JSONObject
        XCTAssertEqual(parsed?["status"] as? String, "ready")
        XCTAssertEqual(response.statusCode, 200)
        XCTAssertEqual(response.contentType, "application/json")
    }

    internal func testPngResponseCarriesRawBytes() {
        let png = Data([0x89, 0x50, 0x4E, 0x47])
        let response = HTTPResponse.png(png)
        XCTAssertEqual(response.body, png)
        XCTAssertEqual(response.contentType, "image/png")
    }

    internal func testErrorResponseIncludesMessage() throws {
        let response = HTTPResponse.error(404, "unknown endpoint")
        let parsed: JSONObject? = try JSONSerialization.jsonObject(with: response.body) as? JSONObject
        XCTAssertEqual(parsed?["status"] as? String, "error")
        XCTAssertEqual(parsed?["message"] as? String, "unknown endpoint")
        XCTAssertEqual(response.statusCode, 404)
    }

    internal func testServerStartsAndAcceptsConnection() throws {
        let server = HTTPServer { _ in .json(200, ["status": "ready"]) }
        let port: UInt16 = try server.start()
        defer { server.stop() }
        XCTAssertGreaterThan(port, 0)

        let expectation = XCTestExpectation(description: "HTTP response received")
        let url: URL = try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)/health"))
        URLSession.shared.dataTask(with: url) { data, response, error in
            let http: HTTPURLResponse? = response as? HTTPURLResponse
            XCTAssertNil(error)
            XCTAssertEqual(http?.statusCode, 200)
            if let data,
                let json = try? JSONSerialization.jsonObject(with: data) as? JSONObject
            {
                XCTAssertEqual(json["status"] as? String, "ready")
            } else {
                XCTFail("expected JSON body")
            }
            expectation.fulfill()
        }
        .resume()
        self.wait(for: [expectation], timeout: 5)
    }

    internal func testServerHandlesPostWithBody() throws {
        let server = HTTPServer { request in
            guard let body = request.body,
                let json = try? JSONSerialization.jsonObject(with: body) as? JSONObject,
                let handle = json["handle"] as? String
            else {
                return .error(400, "bad body")
            }
            return .json(200, ["status": "ok", "handle": handle])
        }
        let port: UInt16 = try server.start()
        defer { server.stop() }

        let expectation = XCTestExpectation(description: "POST response received")
        var request: URLRequest = .init(url: try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)/tap")))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: ["handle": "h-1-0"])

        URLSession.shared.dataTask(with: request) { data, _, error in
            XCTAssertNil(error)
            if let data,
                let json = try? JSONSerialization.jsonObject(with: data) as? JSONObject
            {
                XCTAssertEqual(json["status"] as? String, "ok")
                XCTAssertEqual(json["handle"] as? String, "h-1-0")
            } else {
                XCTFail("expected JSON body")
            }
            expectation.fulfill()
        }
        .resume()
        self.wait(for: [expectation], timeout: 5)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
