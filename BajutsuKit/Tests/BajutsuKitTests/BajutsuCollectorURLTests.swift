import Foundation
import XCTest

@testable import BajutsuKit

/// Unit tests for the forwarded collector URL and the loopback guard that depends on it.
///
/// `xcodebuild` path-normalizes `.xctestrun` environment values, so the `http://` bajutsu injects
/// reaches the app as `http:/` — measured, 22 characters in Python and 21 in the runner's own
/// environment. That one character parsed to a nil host, disarmed the loopback guard, and turned
/// every collector report into an intercepted request that was reported again: ~1,200 exchanges a
/// second, ~1.6 GB/s of growth in the app under test.
internal final class BajutsuCollectorURLTests: XCTestCase {
    internal func testAForwardedURLStrippedOfItsAuthorityIsRepaired() {
        XCTAssertEqual(
            BajutsuNet.repairedURL("http:/127.0.0.1:51168"),
            "http://127.0.0.1:51168"
        )
        XCTAssertEqual(
            BajutsuNet.repairedURL("https:/127.0.0.1:8443"),
            "https://127.0.0.1:8443"
        )
    }

    internal func testAWellFormedURLIsLeftAlone() {
        for raw in ["http://127.0.0.1:51168", "https://example.com/x", "http://localhost:1/a//b"] {
            XCTAssertEqual(BajutsuNet.repairedURL(raw), raw)
        }
    }

    internal func testARepairedURLParsesWithTheHostTheGuardNeeds() {
        let url: URL? = URL(string: BajutsuNet.repairedURL("http:/127.0.0.1:51168"))
        XCTAssertEqual(url?.host, "127.0.0.1")
        XCTAssertEqual(url?.port, 51_168)
    }

    internal func testTheLoopbackGuardHoldsEvenForAnUnrepairedURL() throws {
        // Defence in depth: the repair above is the fix, this is the backstop. A hostless loopback
        // URL must still be refused, or a future forwarding quirk re-opens the same loop.
        let loopbacks: [String] = [
            "http:/127.0.0.1:51168",
            "http://127.0.0.1:51168",
            "http:/localhost:9/report",
            "http:/localhost",
            "http:/[::1]:9/report",
            "http://[::1]:9/report",
            "https://localhost/status",
            "http://LOCALHOST:9/report",
            "http:/LocalHost:9/report",
        ]
        for raw in loopbacks {
            let request: URLRequest = .init(url: try XCTUnwrap(URL(string: raw)))
            XCTAssertFalse(
                BajutsuURLProtocol.canInit(with: request),
                "must not intercept \(raw)"
            )
        }
    }

    internal func testAnOrdinaryRequestIsStillIntercepted() throws {
        let request: URLRequest = .init(url: try XCTUnwrap(URL(string: "https://example.com/api")))
        XCTAssertTrue(BajutsuURLProtocol.canInit(with: request))
    }

    internal func testALoopbackNameOutsideTheAuthorityIsStillIntercepted() throws {
        let remotes: [String] = [
            "https://api.example.com/proxy/localhost/status",
            "https://api.example.com/v1/hosts/127.0.0.1:8080",
            "https://api.example.com/x?next=http://localhost:1/",
            "https://localhost.example.com/api",
        ]
        for raw in remotes {
            let request: URLRequest = .init(url: try XCTUnwrap(URL(string: raw)))
            XCTAssertTrue(
                BajutsuURLProtocol.canInit(with: request),
                "must intercept \(raw)"
            )
        }
    }

    // MARK: - a real device's candidate collectors

    internal func testEveryCandidateIsSplitAndRepairedOnItsOwn() {
        let urls: [URL] = BajutsuNet.candidateURLs("http:/192.0.2.7:4100, http:/[fd00::1]:4100")
        XCTAssertEqual(urls.map(\.host), ["192.0.2.7", "fd00::1"])
        XCTAssertEqual(urls.map(\.port), [4_100, 4_100])
    }

    internal func testASingleHostAddressIsStillProbed() throws {
        // A real device offered one address (Device Farm's explicit one) is not the Simulator's
        // shared loopback, so it is confirmed like any other before reports go to it.
        let url: URL = try XCTUnwrap(URL(string: "http://192.0.2.7:4100"))
        var probed: [URL] = []
        let chosen: URL? = BajutsuNet.reachableCollector([url], credential: .bearer("t")) { candidate, _, done in
            probed.append(candidate)
            done(true)
        }
        XCTAssertEqual(probed, [url])
        XCTAssertEqual(chosen, url)
    }

    internal func testTheLoopbackCollectorIsTakenWithoutAProbe() throws {
        let url: URL = try XCTUnwrap(URL(string: "http://127.0.0.1:4100"))
        let chosen: URL? = BajutsuNet.reachableCollector([url], credential: .bearer("t")) { _, _, _ in
            XCTFail("the Simulator's one collector must not be probed")
        }
        XCTAssertEqual(chosen, url)
    }

    internal func testTheFirstCandidateInTheHostsOrderThatAnswersIsKept() throws {
        // The later candidate answers first; the host's order still decides, so the choice does
        // not depend on which probe happened to return sooner.
        let first: URL = try XCTUnwrap(URL(string: "http://192.0.2.7:4100"))
        let second: URL = try XCTUnwrap(URL(string: "http://198.51.100.9:4100"))
        let third: URL = try XCTUnwrap(URL(string: "http://203.0.113.4:4100"))
        let probe: BajutsuNet.CollectorProbe = { url, credential, done in
            XCTAssertEqual(credential?.token, "t")
            if url == third {
                done(true)
            } else if url == second {
                DispatchQueue.global().asyncAfter(deadline: .now() + 0.05) { done(true) }
            } else {
                done(false)
            }
        }
        let chosen: URL? = BajutsuNet.reachableCollector(
            [first, second, third],
            credential: .bearer("t"),
            probe: probe
        )
        XCTAssertEqual(chosen, second)
    }

    internal func testNoAnswerWithinTheBoundLeavesNoCollector() throws {
        let urls: [URL] = [
            try XCTUnwrap(URL(string: "http://192.0.2.7:4100")),
            try XCTUnwrap(URL(string: "http://192.0.2.8:4100")),
        ]
        let started: Date = .init()
        let chosen: URL? = BajutsuNet.reachableCollector(urls, credential: nil, timeout: 0.1) { _, _, _ in
            // No probe ever answers.
        }
        XCTAssertNil(chosen)
        XCTAssertLessThan(Date().timeIntervalSince(started), 1)
    }

    internal func testAnUnreachableLaterCandidateDoesNotDelayTheLaunch() throws {
        // The first candidate answers and the second never returns (a dropped packet): the choice is
        // settled the moment the first answers, so the launch does not wait out the timeout.
        let first: URL = try XCTUnwrap(URL(string: "http://192.0.2.7:4100"))
        let silent: URL = try XCTUnwrap(URL(string: "http://198.51.100.9:4100"))
        let started: Date = .init()
        let chosen: URL? = BajutsuNet.reachableCollector([first, silent], credential: nil, timeout: 5) { url, _, done in
            if url == first { done(true) }
        }
        XCTAssertEqual(chosen, first)
        XCTAssertLessThan(Date().timeIntervalSince(started), 1)
    }

    deinit {
        // XCTest requires no teardown of the instance itself.
    }
}
