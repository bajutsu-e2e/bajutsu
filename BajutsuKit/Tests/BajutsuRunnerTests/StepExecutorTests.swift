import Foundation
import XCTest
@testable import BajutsuRunner

/// The BE-0409 executor over the fake provider, plus `POST /scenario` through the live server.
final class StepExecutorTests: XCTestCase {
    private var provider: FakeElementProvider!

    override func setUp() {
        super.setUp()
        provider = FakeElementProvider()
    }

    private func element(_ id: String, frame: (Double, Double, Double, Double) = (0, 0, 10, 10)) -> ElementSnapshot {
        ElementSnapshot(
            identifier: id, label: nil, value: nil, traits: ["button"],
            frame: (frame.0, frame.1, frame.2, frame.3), backingElement: NSObject()
        )
    }

    private func executor() -> StepExecutor {
        StepExecutor(actuators: .direct(provider))
    }

    private func wait(_ mode: WaitSpec.Mode, _ id: String? = nil, timeoutMs: Int) -> ExecutorStep {
        .wait(WaitSpec(mode: mode, selector: id.map { SelectorSpec(id: [$0]) }, timeoutMs: timeoutMs))
    }

    func testTapBySelectorActsOnTheResolvedElementAsTheHandlePathDoes() {
        let target = element("settings.open", frame: (10, 20, 100, 40))
        provider.elementsToReturn = [element("other"), target]

        let outcomes = executor().run([.tap(selector: SelectorSpec(id: ["settings.open"]), taps: 1, duration: 0)])

        XCTAssertEqual(outcomes.map(\.status), [.ok])
        XCTAssertEqual(provider.tapCalls.count, 1)
        XCTAssertTrue(provider.tapCalls.first?.backingElement === target.backingElement)
        XCTAssertTrue(provider.tapPointCalls.isEmpty, "a tap never falls back to a coordinate")
        XCTAssertEqual(provider.queryElementsCalls, 1)
        XCTAssertEqual(outcomes[0].timing.polls, 1)
        XCTAssertEqual(outcomes[0].element?.identifier, "settings.open")
        XCTAssertEqual(outcomes[0].element?.frame, [10, 20, 100, 40])
        XCTAssertNil(outcomes[0].resolution)
    }

    func testATapResolvesAgainstTheFullTreeEvenUnderALeanTuning() {
        provider.elementsToReturn = [element("full")]
        provider.resolvableElementsToReturn = [element("lean")]

        let outcomes = StepExecutor(actuators: .direct(provider, tuning: ExecutorTuning(mode: .hid)))
            .run([.tap(selector: SelectorSpec(id: ["full"]), taps: 1, duration: 0)])

        XCTAssertEqual(outcomes.map(\.status), [.ok])
        XCTAssertEqual(provider.queryResolvableElementsCalls, 0)
    }

    func testAnUnreachableElementIsNotHittableAndKeepsWhatItResolved() {
        provider.elementsToReturn = [element("covered")]
        provider.tapResult = .notHittable

        let outcome = executor().runOne(.tap(selector: SelectorSpec(id: ["covered"]), taps: 1, duration: 0))

        XCTAssertEqual(outcome.status, .notHittable)
        XCTAssertEqual(outcome.element?.identifier, "covered")
    }

    func testTapOnAMissingElementIsNotFoundAndTapsNothing() {
        let outcomes = executor().run([.tap(selector: SelectorSpec(id: ["absent"]), taps: 1, duration: 0)])

        XCTAssertEqual(outcomes.map(\.status), [.notFound])
        XCTAssertEqual(outcomes[0].resolution, .notFound("no match"))
        XCTAssertNil(outcomes[0].element)
        XCTAssertTrue(provider.tapCalls.isEmpty)
    }

    func testAnAmbiguousTapFailsWithItsCandidateCount() {
        // Distinct frames: identical duplicates collapse to one, as `resolve_unique` does.
        provider.elementsToReturn = [element("row", frame: (0, 0, 10, 10)), element("row", frame: (0, 50, 10, 10))]

        let outcomes = executor().run([.tap(selector: SelectorSpec(id: ["row"]), taps: 1, duration: 0)])

        XCTAssertEqual(outcomes.map(\.status), [.failed])
        XCTAssertEqual(outcomes[0].resolution, .ambiguous(count: 2))
        XCTAssertTrue(provider.tapCalls.isEmpty)
    }

    func testTheReplyCarriesWhatTheHostRaisesFrom() {
        let resolved = ResolvableElement(identifier: "a", label: "A", value: nil, traits: ["button"], frame: [1, 2, 3, 4])
        let reply = ScenarioEndpoint.reply(
            [
                StepOutcome(status: .ok, message: nil, timing: StepTiming(), element: resolved, synthesisId: "n/1"),
                StepOutcome(status: .failed, message: "x", timing: StepTiming(), resolution: .ambiguous(count: 3)),
            ],
            queueMs: 0, totalMs: 0)

        XCTAssertEqual(reply.results[0].element?.identifier, "a")
        XCTAssertEqual(reply.results[0].element?.frame, [1, 2, 3, 4])
        XCTAssertNil(reply.results[0].element?.value)
        XCTAssertEqual(reply.results[0].synthesisId, "n/1")
        XCTAssertEqual(reply.results[1].resolution?.kind, .ambiguous)
        XCTAssertEqual(reply.results[1].resolution?.candidates, 3)
        XCTAssertEqual(
            ScenarioEndpoint.wireResolution(.notFound("index 4 is out of range for 2 candidates")).message,
            "index 4 is out of range for 2 candidates")
        XCTAssertEqual(ScenarioEndpoint.wireResolution(.invalidPattern("(")).kind, .invalidPattern)
        XCTAssertEqual(reply.labels, [])
        XCTAssertEqual(reply.unmatched, [])
    }

    func testWaitForSucceedsOnThePollTheElementAppears() {
        let p = provider!
        p.beforeQueryElements = {
            // `queryElementsCalls` counts after this hook, so the third read is the one it sees at 2.
            if p.queryElementsCalls == 2 { p.elementsToReturn = [self.element("ready")] }
        }

        var sleeps: [Double] = []
        var executor = executor()
        executor.sleep = { sleeps.append($0) }

        let outcomes = executor.run([wait(.for, "ready", timeoutMs: 5000)])

        XCTAssertEqual(outcomes.map(\.status), [.ok])
        XCTAssertEqual(outcomes[0].timing.polls, 3)
        // Only the cadence's remainder after each read is slept, and never after the deciding read.
        XCTAssertEqual(sleeps.count, 2)
        XCTAssertTrue(sleeps.allSatisfy { $0 > 0 && $0 <= 0.035 }, "\(sleeps)")
    }

    func testWaitForTimesOutAtItsOwnDeadline() {
        let outcomes = executor().run([wait(.for, "never", timeoutMs: 120)])

        XCTAssertEqual(outcomes.map(\.status), [.timeout])
        XCTAssertEqual(outcomes[0].message, "wait timeout: for id=never (0.12s)")
        XCTAssertGreaterThanOrEqual(outcomes[0].timing.totalMs, 120)
        XCTAssertGreaterThan(outcomes[0].timing.polls, 1)
    }

    func testWaitGoneHoldsOnceTheElementLeaves() {
        provider.elementsToReturn = [element("spinner")]
        let p = provider!
        p.beforeQueryElements = {
            if p.queryElementsCalls == 1 { p.elementsToReturn = [] }
        }

        XCTAssertEqual(executor().run([wait(.gone, "spinner", timeoutMs: 2000)]).map(\.status), [.ok])
    }

    func testScreenChangedComparesAgainstTheTreeAtWaitStart() {
        provider.elementsToReturn = [element("a")]
        let p = provider!
        p.beforeQueryElements = {
            if p.queryElementsCalls == 2 { p.elementsToReturn = [self.element("b")] }
        }

        let outcomes = executor().run([wait(.screenChanged, timeoutMs: 2000)])

        XCTAssertEqual(outcomes.map(\.status), [.ok])
        XCTAssertEqual(outcomes[0].timing.polls, 3)
    }

    func testSettledNeedsTwoUnchangedReadsAndPassesAtItsDeadline() {
        provider.elementsToReturn = [element("a")]
        let settled = executor().run([wait(.settled, timeoutMs: 2000)])
        XCTAssertEqual(settled.map(\.status), [.ok])
        XCTAssertEqual(settled[0].timing.polls, 3)

        // An empty tree never settles, and a settle that runs out its deadline still passes (host rule).
        provider.elementsToReturn = []
        XCTAssertEqual(executor().run([wait(.settled, timeoutMs: 100)]).map(\.status), [.ok])
    }

    func testExecutionStopsAtTheFirstStepThatIsNotOk() {
        provider.elementsToReturn = [element("present")]

        let outcomes = executor().run([
            .assert(AssertSpec(kind: .exists, selector: SelectorSpec(id: ["present"]))),
            .assert(AssertSpec(kind: .exists, selector: SelectorSpec(id: ["absent"]))),
            .type(text: "never typed"),
        ])

        XCTAssertEqual(outcomes.map(\.status), [.ok, .failed])
        XCTAssertEqual(outcomes[1].message, "expected present but was absent")
        XCTAssertTrue(provider.typeCalls.isEmpty)
    }

    func testAssertKinds() {
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "status", label: "Signed in", value: "signed-in",
                traits: ["staticText", "notEnabled"], frame: (0, 0, 1, 1), backingElement: NSObject()
            ),
            element("row.1"), element("row.2"),
        ]
        let status = SelectorSpec(id: ["status"])
        let cases: [(AssertSpec, StepStatus)] = [
            (AssertSpec(kind: .value, selector: status, text: .equals("signed-in")), .ok),
            (AssertSpec(kind: .value, selector: status, text: .equals("signed-out")), .failed),
            (AssertSpec(kind: .label, selector: status, text: .contains("Signed")), .ok),
            (AssertSpec(kind: .label, selector: status, text: .matches("^Sig.*in$")), .ok),
            (AssertSpec(kind: .count, selector: SelectorSpec(idMatches: ["row.*"]), count: .atLeast(2)), .ok),
            (AssertSpec(kind: .count, selector: SelectorSpec(idMatches: ["row.*"]), count: .equals(3)), .failed),
            (AssertSpec(kind: .disabled, selector: status), .ok),
            (AssertSpec(kind: .enabled, selector: status), .failed),
            (AssertSpec(kind: .selected, selector: status), .failed),
            (AssertSpec(kind: .exists, selector: SelectorSpec(id: ["gone"]), negate: true), .ok),
            (AssertSpec(kind: .value, selector: SelectorSpec(id: ["gone"]), text: .equals("x")), .notFound),
        ]
        for (spec, expected) in cases {
            XCTAssertEqual(executor().runOne(.assert(spec)).status, expected, "\(spec)")
        }
    }

    func testADoubleTapAndALongPressReachTheProviderWithTheirCountAndHold() {
        provider.elementsToReturn = [element("button")]

        let outcomes = executor().run([
            .tap(selector: SelectorSpec(id: ["button"]), taps: 2, duration: 0),
            .tap(selector: SelectorSpec(id: ["button"]), taps: 1, duration: 0.8),
        ])

        XCTAssertEqual(outcomes.map(\.status), [.ok, .ok])
        XCTAssertEqual(provider.tapCalls.map(\.taps), [2, 1])
        XCTAssertEqual(provider.tapCalls.map(\.duration), [0, 0.8])
    }

    func testTextAssertionsCompareCodePointsAsTheHostDoes() {
        // An NFC "é" and an NFD "e\u{301}" are canonically equal in Swift and different on the host.
        let nfc = "caf\u{E9}", nfd = "cafe\u{301}"
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "menu", label: "Le \(nfc) du coin", value: nfc,
                traits: ["staticText"], frame: (0, 0, 1, 1), backingElement: NSObject()
            ),
        ]
        let menu = SelectorSpec(id: ["menu"])
        let cases: [(AssertSpec, StepStatus)] = [
            (AssertSpec(kind: .value, selector: menu, text: .equals(nfc)), .ok),
            (AssertSpec(kind: .value, selector: menu, text: .equals(nfd)), .failed),
            (AssertSpec(kind: .label, selector: menu, text: .contains(nfc)), .ok),
            (AssertSpec(kind: .label, selector: menu, text: .contains(nfd)), .failed),
            (AssertSpec(kind: .label, selector: menu, text: .contains("")), .ok),
        ]
        for (spec, expected) in cases {
            XCTAssertEqual(executor().runOne(.assert(spec)).status, expected, "\(spec)")
        }
    }

    func testScreenChangedSeesAnNFDRespellingAsAChange() {
        let nfc = ElementSnapshot(
            identifier: "t", label: "caf\u{E9}", value: nil, traits: [], frame: (0, 0, 1, 1), backingElement: NSObject())
        let nfd = ElementSnapshot(
            identifier: "t", label: "cafe\u{301}", value: nil, traits: [], frame: (0, 0, 1, 1), backingElement: NSObject())
        provider.elementsToReturn = [nfc]
        var reads = 0
        let p = provider!
        p.beforeQueryElements = {
            reads += 1
            if reads > 1 { p.elementsToReturn = [nfd] }
        }

        let outcomes = executor().run([wait(.screenChanged, timeoutMs: 500)])

        XCTAssertEqual(outcomes.map(\.status), [.ok])
    }

    // MARK: - Tuning per tap synthesis mode

    func testATapAlwaysReadsAfreshEvenRightAfterAWaitsRead() {
        provider.elementsToReturn = [element("ready"), element("next", frame: (0, 40, 20, 20))]
        let outcomes = StepExecutor(actuators: .direct(provider)).run([
            wait(.for, "ready", timeoutMs: 1000),
            .tap(selector: SelectorSpec(id: ["next"]), taps: 1, duration: 0),
        ])

        XCTAssertEqual(outcomes.map(\.status), [.ok, .ok])
        XCTAssertEqual(provider.queryElementsCalls, 2)
    }

    func testTheFastPollCadenceAppliesOnlyInsideItsWindowAfterAnActuation() {
        let p = provider!
        p.elementsToReturn = [element("a")]
        p.beforeQueryElements = { if p.queryElementsCalls == 4 { p.elementsToReturn = [self.element("a"), self.element("b")] } }
        var clock: UInt64 = 0
        var sleeps: [Double] = []
        var executor = executor()
        executor.now = { clock }
        executor.sleep = { sleeps.append($0); clock += UInt64($0 * 1e9) }
        executor.tuning.fastPollInterval = 0.005
        executor.tuning.fastPollWindowMs = 8

        let outcomes = executor.run([
            .tap(selector: SelectorSpec(id: ["a"]), taps: 1, duration: 0),
            wait(.for, "b", timeoutMs: 1000),
        ])

        XCTAssertEqual(outcomes.map(\.status), [.ok, .ok])
        // Two reads inside the 8 ms window poll at 5 ms; the next falls back to the 35 ms cadence.
        XCTAssertEqual(sleeps, [0.005, 0.005, 0.035])
    }

    func testPublicKeepsTodaysExecutorAndEveryOtherModeTunesTogether() {
        XCTAssertEqual(ExecutorTuning(mode: .public), ExecutorTuning())
        XCTAssertFalse(ExecutorTuning().leanRead)
        XCTAssertNil(ExecutorTuning().fastPollInterval)
        for mode in [TapSynthesisMode.hid, .inApp] {
            let tuning = ExecutorTuning(mode: mode)
            XCTAssertTrue(tuning.leanRead, "\(mode)")
            XCTAssertEqual(tuning.fastPollInterval, 0.005, "\(mode)")
            XCTAssertEqual(tuning.fastPollWindowMs, 1000, "\(mode)")
        }
    }

    func testALeanTuningReadsTheResolvableTreeAndPublicReadsTheFullOne() {
        provider.elementsToReturn = [element("a")]
        provider.resolvableElementsToReturn = [element("lean")]

        let full = StepExecutor(actuators: .direct(provider)).run([wait(.for, "a", timeoutMs: 100)])
        let lean = StepExecutor(actuators: .direct(provider, tuning: ExecutorTuning(mode: .hid)))
            .run([wait(.for, "lean", timeoutMs: 100)])

        XCTAssertEqual(full.map(\.status), [.ok])
        XCTAssertEqual(lean.map(\.status), [.ok])
        XCTAssertEqual(provider.queryResolvableElementsCalls, 1)
    }

    // MARK: - Over the wire

    /// Replays the request half of `tests/fixtures/be0408/protocol/scenario_tap_then_wait.json`.
    func testScenarioBundleOverTheLiveServer() throws {
        let fixture = URL(fileURLWithPath: #filePath)
            .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent()
            .appendingPathComponent("tests/fixtures/be0408/protocol/scenario_tap_then_wait.json")
        let document = try XCTUnwrap(
            JSONSerialization.jsonObject(with: Data(contentsOf: fixture)) as? [String: Any]
        )
        let request = try XCTUnwrap(document["request"])

        provider.elementsToReturn = [element("settings.open", frame: (0, 0, 10, 10))]
        var tapped = false
        let p = provider!
        p.beforeQueryElements = {
            if !tapped, !p.tapCalls.isEmpty {
                tapped = true
                p.elementsToReturn = [self.element("settings.reindex", frame: (0, 40, 200, 40))]
            }
        }
        let server = RunnerServer(provider: provider, token: HTTPTestClient.token)
        let port = try server.start()
        defer { server.stop() }

        var urlRequest = URLRequest(url: URL(string: "http://127.0.0.1:\(port)/scenario")!)
        urlRequest.httpMethod = "POST"
        urlRequest.setValue("Bearer \(HTTPTestClient.token)", forHTTPHeaderField: "Authorization")
        urlRequest.setValue("application/json", forHTTPHeaderField: "Content-Type")
        urlRequest.httpBody = try JSONSerialization.data(withJSONObject: request)
        let arrived = expectation(description: "POST /scenario")
        var status: Int?
        var body = Data()
        URLSession.shared.dataTask(with: urlRequest) { data, response, _ in
            status = (response as? HTTPURLResponse)?.statusCode
            body = data ?? Data()
            arrived.fulfill()
        }.resume()
        wait(for: [arrived], timeout: 10)

        XCTAssertEqual(status, 200, String(decoding: body, as: UTF8.self))
        let reply = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
        let results = try XCTUnwrap(reply["results"] as? [[String: Any]])
        XCTAssertEqual(results.map { $0["status"] as? String }, ["ok", "ok", "ok"])
        XCTAssertEqual(provider.tapCalls.count, 1)
        XCTAssertEqual((results[0]["element"] as? [String: Any])?["identifier"] as? String, "settings.open")
        let timing = try XCTUnwrap(results[1]["timing"] as? [String: Any])
        XCTAssertEqual(Set(timing.keys), ["totalMs", "snapshotMs", "resolveMs", "actuateMs", "sleepMs", "polls"])
        XCTAssertNotNil((reply["timing"] as? [String: Any])?["queueMs"])
        XCTAssertNil(results[1]["elements"], "the executor keeps the tree off the reply")
        // The interruption drain folds in as on `/tap`, present and empty when nothing was tapped.
        XCTAssertEqual(reply["labels"] as? [String], [])
        XCTAssertEqual(reply["unmatched"] as? [[String]], [])
    }

    func testAMismatchedPayloadIsABadRequest() throws {
        let server = RunnerServer(provider: provider, token: HTTPTestClient.token)
        let port = try server.start()
        defer { server.stop() }
        var urlRequest = URLRequest(url: URL(string: "http://127.0.0.1:\(port)/scenario")!)
        urlRequest.httpMethod = "POST"
        urlRequest.setValue("Bearer \(HTTPTestClient.token)", forHTTPHeaderField: "Authorization")
        urlRequest.httpBody = try JSONSerialization.data(withJSONObject: [
            "steps": [["kind": "wait", "payload": ["mode": "for", "timeoutMs": 10, "pollBudgetMs": 10]]],
        ])
        let arrived = expectation(description: "POST /scenario")
        var status: Int?
        URLSession.shared.dataTask(with: urlRequest) { _, response, _ in
            status = (response as? HTTPURLResponse)?.statusCode
            arrived.fulfill()
        }.resume()
        wait(for: [arrived], timeout: 5)

        XCTAssertEqual(status, 400)
        XCTAssertEqual(provider.queryElementsCalls, 0)
    }
}
