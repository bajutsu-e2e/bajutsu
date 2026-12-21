import Foundation
import XCTest

@testable import BajutsuKit

/// An exchange is reported before the app hears that it finished, so a request the app makes on
/// that completion reaches the collector after it.
internal final class BajutsuURLProtocolOrderTests: XCTestCase {
    /// Notes what had been reported by the time the app was told the load finished.
    private final class Client: NSObject, URLProtocolClient {
        var reportedAtFinish: String?

        func urlProtocolDidFinishLoading(_: URLProtocol) {
            self.reportedAtFinish = BajutsuExchangeStore.shared.latest?.path
        }

        func urlProtocol(_: URLProtocol, wasRedirectedTo _: URLRequest, redirectResponse _: URLResponse) {
            // A stub never redirects.
        }

        func urlProtocol(_: URLProtocol, cachedResponseIsValid _: CachedURLResponse) {
            // A stub is never cached.
        }

        func urlProtocol(_: URLProtocol, didReceive _: URLResponse, cacheStoragePolicy _: URLCache.StoragePolicy) {
            // Only the finish is under test.
        }

        func urlProtocol(_: URLProtocol, didLoad _: Data) {
            // Only the finish is under test.
        }

        func urlProtocol(_: URLProtocol, didFailWithError _: Error) {
            // A stub never fails.
        }

        func urlProtocol(_: URLProtocol, didReceive _: URLAuthenticationChallenge) {
            // A stub never challenges.
        }

        func urlProtocol(_: URLProtocol, didCancel _: URLAuthenticationChallenge) {
            // A stub never challenges.
        }

        deinit {
            // Holds only memory.
        }
    }

    internal func testAStubbedExchangeIsReportedBeforeTheAppHearsItFinished() throws {
        let path: String = "/reported-before-finish"
        BajutsuMocks.shared.replace(with: [["match": ["path": path]]])
        let collector: URL = try XCTUnwrap(URL(string: "http://127.0.0.1:4100"))
        BajutsuNet.resolution.settle(collector)
        defer {
            BajutsuMocks.shared.replace(with: [])
            BajutsuNet.resolution.settle(nil)
        }
        let url: URL = try XCTUnwrap(URL(string: "https://api.example.com\(path)"))
        let client: Client = .init()
        let interceptor: BajutsuURLProtocol = .init(request: URLRequest(url: url), cachedResponse: nil, client: client)
        interceptor.startLoading()
        XCTAssertEqual(client.reportedAtFinish, path)
    }

    deinit {
        // XCTest requires no teardown of the instance itself.
    }
}
