import XCTest
@testable import BajutsuRunner

/// Which tap route the runner starts with (BE-0409): `public` unless the environment names
/// another, and never a silent default for a value it does not know.
final class TapSynthesisModeTests: XCTestCase {
    func testAnUnsetVariableIsPublic() throws {
        XCTAssertEqual(try TapSynthesisMode.from(environment: [:]), .public)
    }

    func testEveryModeParsesFromItsOwnName() throws {
        for mode in TapSynthesisMode.allCases {
            XCTAssertEqual(try TapSynthesisMode.from(environment: ["BAJUTSU_TAP_SYNTHESIS": mode.rawValue]), mode)
        }
        XCTAssertEqual(TapSynthesisMode.allCases.map(\.rawValue), ["public", "hid", "inApp"])
    }

    func testAnUnknownValueIsRefusedByName() {
        for raw in ["eventPath", "eventpath", "", "fast", "PUBLIC"] {
            XCTAssertThrowsError(try TapSynthesisMode.from(environment: ["BAJUTSU_TAP_SYNTHESIS": raw])) { error in
                let message = "\(error)"
                XCTAssertTrue(message.contains("BAJUTSU_TAP_SYNTHESIS=\(raw) is not a tap synthesis mode"), message)
                XCTAssertTrue(message.contains("public, hid, inApp"), message)
            }
        }
    }

    func testOnlyHidSendsTheTipScrimTapThroughXCUITest() {
        let scrim = TapSynthesisMode.tipDismissRegionID
        XCTAssertEqual(scrim, "PopoverDismissRegion")
        XCTAssertFalse(TapSynthesisMode.hid.takesOwnRoute(forHandleTapOn: scrim))
        XCTAssertTrue(TapSynthesisMode.hid.takesOwnRoute(forHandleTapOn: "stable.refresh"))
        XCTAssertTrue(TapSynthesisMode.hid.takesOwnRoute(forHandleTapOn: nil))
        XCTAssertTrue(TapSynthesisMode.inApp.takesOwnRoute(forHandleTapOn: scrim))
        XCTAssertTrue(TapSynthesisMode.inApp.takesOwnRoute(forHandleTapOn: nil))
        for identifier in [scrim, "stable.refresh", nil] {
            XCTAssertFalse(TapSynthesisMode.public.takesOwnRoute(forHandleTapOn: identifier))
        }
    }

    func testTheServerAnswersHealthWithTheModeItWasStartedWith() throws {
        let server = RunnerServer(provider: FakeElementProvider(), tapSynthesis: .hid)
        let port = try server.start()
        defer { server.stop() }
        let url = try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)/health"))
        let data = try Data(contentsOf: url)
        let body = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(body["tapSynthesis"] as? String, "hid")
        XCTAssertEqual(body["status"] as? String, "ready")
    }
}
