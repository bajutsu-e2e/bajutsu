import Foundation
import XCTest

@testable import BajutsuKit

/// The forwarded request must carry the app's body unchanged: an intercepted POST whose body went
/// missing reached the server empty and failed.
internal final class BajutsuURLProtocolBodyTests: XCTestCase {
    private let payload = Data(#"{"user":"alice","token":"t"}"#.utf8)

    private func post() -> NSMutableURLRequest {
        let req = NSMutableURLRequest(url: URL(string: "https://example.com/login")!)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        return req
    }

    internal func testStreamBodyIsForwardedAndCaptured() throws {
        let req: NSMutableURLRequest = self.post()
        req.httpBodyStream = InputStream(data: self.payload)
        let (forwarded, captured) = try XCTUnwrap(BajutsuURLProtocol.forwardedRequest(for: req as URLRequest))
        XCTAssertEqual(captured, self.payload)
        XCTAssertEqual(forwarded.httpBody, self.payload)
        XCTAssertEqual(forwarded.httpMethod, "POST")
        XCTAssertEqual(forwarded.value(forHTTPHeaderField: "Content-Type"), "application/json")
    }

    internal func testDataBodyIsForwardedUntouched() throws {
        let req: NSMutableURLRequest = self.post()
        req.httpBody = self.payload
        let (forwarded, captured) = try XCTUnwrap(BajutsuURLProtocol.forwardedRequest(for: req as URLRequest))
        XCTAssertEqual(captured, self.payload)
        XCTAssertEqual(forwarded.httpBody, self.payload)
    }

    internal func testBodylessRequestStaysBodyless() throws {
        let req = NSMutableURLRequest(url: URL(string: "https://example.com/users")!)
        let (forwarded, captured) = try XCTUnwrap(BajutsuURLProtocol.forwardedRequest(for: req as URLRequest))
        XCTAssertNil(captured)
        XCTAssertNil(forwarded.httpBody)
        XCTAssertNil(forwarded.httpBodyStream)
    }

    internal func testForwardedRequestIsMarkedHandled() throws {
        let req: NSMutableURLRequest = self.post()
        req.httpBodyStream = InputStream(data: self.payload)
        let (forwarded, _) = try XCTUnwrap(BajutsuURLProtocol.forwardedRequest(for: req as URLRequest))
        // The unmarked request is interceptable, so the `false` below can only come from the marker.
        XCTAssertTrue(BajutsuURLProtocol.canInit(with: req as URLRequest))
        XCTAssertFalse(BajutsuURLProtocol.canInit(with: forwarded))
    }

    deinit {
        // XCTest requires no teardown of the instance itself.
    }
}
