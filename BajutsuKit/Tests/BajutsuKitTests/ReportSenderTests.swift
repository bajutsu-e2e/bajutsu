import Foundation
import XCTest

@testable import BajutsuKit

/// Reports reach the collector one at a time, in the order they were posted.
internal final class ReportSenderTests: XCTestCase {
    /// What the collector saw, in order: each report's arrival and the answer to it.
    private final class Events: @unchecked Sendable {
        private let lock: NSLock = .init()
        private var items: [String] = []

        var all: [String] {
            self.lock.lock()
            defer { self.lock.unlock() }
            return self.items
        }

        func add(_ event: String) {
            self.lock.lock()
            self.items.append(event)
            self.lock.unlock()
        }

        deinit {
            // Holds only memory.
        }
    }

    /// Stands in for the collector, answering the report sent to `/slow` late.
    private final class Collector: URLProtocol {
        static let events: Events = .init()
        static var onAnswer: (() -> Void)?

        override static func canInit(with _: URLRequest) -> Bool { true }

        override static func canonicalRequest(for request: URLRequest) -> URLRequest { request }

        override func startLoading() {
            guard let url = self.request.url,
                let response = HTTPURLResponse(url: url, statusCode: 204, httpVersion: nil, headerFields: nil)
            else {
                return
            }
            let name: String = url.lastPathComponent
            Self.events.add("got \(name)")
            let delay: TimeInterval = name == "slow" ? 0.2 : 0
            DispatchQueue.global().asyncAfter(deadline: .now() + delay) {
                Self.events.add("answered \(name)")
                self.client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
                self.client?.urlProtocolDidFinishLoading(self)
                Self.onAnswer?()
            }
        }

        override func stopLoading() {
            // Nothing to cancel: the delayed answer is short.
        }

        deinit {
            // Holds nothing of its own.
        }
    }

    internal func testAReportIsNotSentUntilTheOneBeforeItIsAnswered() throws {
        let configuration: URLSessionConfiguration = .ephemeral
        configuration.protocolClasses = [Collector.self]
        let session: URLSession = .init(configuration: configuration)
        defer { session.invalidateAndCancel() }
        let answers: XCTestExpectation = self.expectation(description: "both answered")
        answers.expectedFulfillmentCount = 2
        Collector.onAnswer = { answers.fulfill() }
        defer { Collector.onAnswer = nil }
        let sender: ReportSender = .init()
        // Loopback, so an interceptor another test registered leaves these alone.
        for name in ["slow", "fast"] {
            let url: URL = try XCTUnwrap(URL(string: "http://127.0.0.1:4100/\(name)"))
            sender.post(["n": name], to: url, credential: nil, session: session)
        }
        self.wait(for: [answers], timeout: 5)
        XCTAssertEqual(Collector.events.all, ["got slow", "answered slow", "got fast", "answered fast"])
    }

    deinit {
        // XCTest requires no teardown of the instance itself.
    }
}
