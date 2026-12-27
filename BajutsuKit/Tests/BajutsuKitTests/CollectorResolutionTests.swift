import Foundation
import XCTest

@testable import BajutsuKit

/// The background search a real device runs for its collector, and the reports that wait for it.
internal final class CollectorResolutionTests: XCTestCase {
    private final class Posts: @unchecked Sendable {
        private let lock: NSLock = .init()
        private var items: [(String, URL)] = []

        var all: [(String, URL)] {
            self.lock.lock()
            defer { self.lock.unlock() }
            return self.items
        }

        func add(_ payload: [String: Any], _ url: URL) {
            self.lock.lock()
            self.items.append((payload["n"] as? String ?? "", url))
            self.lock.unlock()
        }

        deinit {
            // Holds only memory.
        }
    }

    /// Answers `true` for `target` once `after` rounds have passed, counting each probe of `target` as one round.
    private final class Rounds: @unchecked Sendable {
        private let lock: NSLock = .init()
        private var seen: Int = 0

        func answer(_ url: URL, after: Int, from target: URL) -> Bool {
            self.lock.lock()
            defer { self.lock.unlock() }
            guard url == target else {
                return false
            }
            self.seen += 1
            return self.seen > after
        }

        deinit {
            // Holds only memory.
        }
    }

    private let first: URL = CollectorResolutionTests.fixtureURL("http://192.0.2.7:4100")
    private let second: URL = CollectorResolutionTests.fixtureURL("http://198.51.100.9:4100")

    private static func fixtureURL(_ text: String) -> URL {
        guard let url = URL(string: text) else {
            preconditionFailure("not a URL: \(text)")
        }
        return url
    }

    internal func testReportsWaitForTheCollectorThenGoInOrder() {
        // The first rounds find nothing (the Local Network prompt still holds every connection);
        // a later round finds the second candidate, and the held reports follow it there.
        let posts: CollectorResolutionTests.Posts = .init()
        let resolution: CollectorResolution = .init { payload, url, _ in posts.add(payload, url) }
        let rounds: CollectorResolutionTests.Rounds = .init()
        let settled: XCTestExpectation = self.expectation(description: "settled")
        let probe: BajutsuNet.CollectorProbe = { url, _, done in
            done(rounds.answer(url, after: 2, from: self.second))
        }
        let onSettled: (URL?) -> Void = { url in
            XCTAssertEqual(url, self.second)
            settled.fulfill()
        }
        resolution.search(
            [self.first, self.second],
            credential: .bearer("t"),
            policy: .init(deadline: 5, retry: 0.01, probe: probe),
            onSettled: onSettled
        )
        XCTAssertTrue(resolution.isExpected)
        resolution.send(["n": "a"], stream: .exchange)
        resolution.send(["n": "b"], stream: .transition)
        self.wait(for: [settled], timeout: 5)
        XCTAssertEqual(posts.all.map(\.0), ["a", "b"])
        XCTAssertEqual(posts.all.map(\.1), [self.second, self.second.appendingPathComponent("transitions")])
        resolution.send(["n": "c"], stream: .exchange)  // once known, a report goes straight out
        XCTAssertEqual(posts.all.last?.0, "c")
    }

    internal func testAReportSentWhileTheBufferFlushesStaysBehindIt() {
        let posts: CollectorResolutionTests.Posts = .init()
        let late: XCTestExpectation = self.expectation(description: "late report sent")
        let settled: XCTestExpectation = self.expectation(description: "settled")
        var resolution: CollectorResolution?
        resolution = CollectorResolution { payload, url, _ in
            if payload["n"] as? String == "a" {
                DispatchQueue.global().async {
                    resolution?.send(["n": "c"], stream: .exchange)
                    late.fulfill()
                }
                // Gives the late `send` the chance to overtake, were the flush to let it.
                Thread.sleep(forTimeInterval: 0.1)
            }
            posts.add(payload, url)
        }
        // Holds the search until both reports are buffered, so neither can go out directly.
        let buffered: DispatchSemaphore = .init(value: 0)
        let probe: BajutsuNet.CollectorProbe = { url, _, done in
            if url == self.second {
                buffered.wait()
            }
            done(url == self.second)
        }
        resolution?.search(
            [self.first, self.second],
            credential: nil,
            policy: .init(deadline: 5, retry: 0.01, probe: probe)
        ) { _ in settled.fulfill() }
        resolution?.send(["n": "a"], stream: .exchange)
        resolution?.send(["n": "b"], stream: .exchange)
        buffered.signal()
        self.wait(for: [settled, late], timeout: 5)
        XCTAssertEqual(posts.all.map(\.0), ["a", "b", "c"])
    }

    internal func testASearchThatNeverAnswersDropsWhatItHeld() {
        let posts: CollectorResolutionTests.Posts = .init()
        let resolution: CollectorResolution = .init { payload, url, _ in posts.add(payload, url) }
        let settled: XCTestExpectation = self.expectation(description: "gave up")
        let probe: BajutsuNet.CollectorProbe = { _, _, done in done(false) }
        let onSettled: (URL?) -> Void = { url in
            XCTAssertNil(url)
            settled.fulfill()
        }
        resolution.search(
            [self.first, self.second],
            credential: nil,
            policy: .init(deadline: 0.05, retry: 0.01, probe: probe),
            onSettled: onSettled
        )
        resolution.send(["n": "a"], stream: .exchange)
        self.wait(for: [settled], timeout: 5)
        XCTAssertFalse(resolution.isExpected)
        resolution.send(["n": "b"], stream: .exchange)
        XCTAssertTrue(posts.all.isEmpty)
    }

    internal func testALaterFailedSearchKeepsTheCollectorAlreadyFound() {
        let posts: CollectorResolutionTests.Posts = .init()
        let resolution: CollectorResolution = .init { payload, url, _ in posts.add(payload, url) }
        let settled: XCTestExpectation = self.expectation(description: "settled")
        resolution.search(
            [self.first],
            credential: nil,
            policy: .init(deadline: 5, retry: 0.01) { _, _, done in done(true) }
        ) { _ in settled.fulfill() }
        self.wait(for: [settled], timeout: 5)
        let repeated: XCTestExpectation = self.expectation(description: "second search")
        repeated.isInverted = true
        resolution.search(
            [self.first],
            credential: nil,
            policy: .init(deadline: 0.05, retry: 0.01) { _, _, done in done(false) }
        ) { _ in repeated.fulfill() }
        self.wait(for: [repeated], timeout: 0.5)
        XCTAssertEqual(resolution.url, self.first)
        resolution.send(["n": "a"], stream: .exchange)
        XCTAssertEqual(posts.all.map(\.1), [self.first])
    }

    internal func testASecondSearchDuringTheFirstDoesNotDiscardWhatItHolds() {
        let posts: CollectorResolutionTests.Posts = .init()
        let resolution: CollectorResolution = .init { payload, url, _ in posts.add(payload, url) }
        let answer: DispatchSemaphore = .init(value: 0)
        let settled: XCTestExpectation = self.expectation(description: "settled")
        let probe: BajutsuNet.CollectorProbe = { _, _, done in
            answer.wait()
            done(true)
        }
        resolution.search(
            [self.first],
            credential: nil,
            policy: .init(deadline: 5, retry: 0.01, probe: probe)
        ) { _ in settled.fulfill() }
        resolution.send(["n": "a"], stream: .exchange)
        let repeated: XCTestExpectation = self.expectation(description: "second search")
        repeated.isInverted = true
        resolution.search(
            [self.first],
            credential: nil,
            policy: .init(deadline: 0.05, retry: 0.01) { _, _, done in done(false) }
        ) { _ in repeated.fulfill() }
        self.wait(for: [repeated], timeout: 0.5)
        answer.signal()
        self.wait(for: [settled], timeout: 5)
        XCTAssertEqual(posts.all.map(\.0), ["a"])
    }

    internal func testASearchAfterAnEarlierOneGaveUpRunsAgain() {
        let posts: CollectorResolutionTests.Posts = .init()
        let resolution: CollectorResolution = .init { payload, url, _ in posts.add(payload, url) }
        let gaveUp: XCTestExpectation = self.expectation(description: "gave up")
        resolution.search(
            [self.first],
            credential: nil,
            policy: .init(deadline: 0.05, retry: 0.01) { _, _, done in done(false) }
        ) { url in
            XCTAssertNil(url)
            gaveUp.fulfill()
        }
        self.wait(for: [gaveUp], timeout: 5)
        let settled: XCTestExpectation = self.expectation(description: "settled")
        resolution.search(
            [self.first],
            credential: nil,
            policy: .init(deadline: 5, retry: 0.01) { _, _, done in done(true) }
        ) { _ in settled.fulfill() }
        self.wait(for: [settled], timeout: 5)
        XCTAssertEqual(resolution.url, self.first)
        resolution.send(["n": "a"], stream: .exchange)
        XCTAssertEqual(posts.all.map(\.1), [self.first])
    }

    internal func testAFullBufferCountsWhatItCouldNotHold() {
        let resolution: CollectorResolution = .init(capacity: 1) { _, _, _ in
            // Nothing is ever posted: the search does not settle within this test.
        }
        let probe: BajutsuNet.CollectorProbe = { _, _, _ in
            // No probe ever answers.
        }
        let onSettled: (URL?) -> Void = { _ in
            // The test does not wait for the search to end.
        }
        resolution.search(
            [self.first, self.second],
            credential: nil,
            policy: .init(deadline: 5, retry: 0.5, probe: probe),
            onSettled: onSettled
        )
        resolution.send(["n": "a"], stream: .exchange)
        resolution.send(["n": "b"], stream: .exchange)
        XCTAssertEqual(resolution.dropped, 1)
    }

    internal func testTheSimulatorsOneURLIsSettledWithoutASearch() {
        let posts: CollectorResolutionTests.Posts = .init()
        let resolution: CollectorResolution = .init { payload, url, _ in posts.add(payload, url) }
        resolution.settle(self.first)
        resolution.send(["n": "a"], stream: .exchange)
        XCTAssertEqual(posts.all.map(\.1), [self.first])
    }

    deinit {
        // XCTest requires no teardown of the instance itself.
    }
}
