import Foundation
import XCTest

@testable import BajutsuRunner

/// Which tap route the runner starts with (BE-0409): `public` unless the environment names
/// another, and never a silent default for a value it does not know.
internal final class TapSynthesisModeTests: XCTestCase {
    internal func testAnUnsetVariableIsPublic() throws {
        XCTAssertEqual(try TapSynthesisMode.from(environment: [:]), .public)
    }

    internal func testEveryModeParsesFromItsOwnName() throws {
        for mode in TapSynthesisMode.allCases {
            XCTAssertEqual(try TapSynthesisMode.from(environment: ["BAJUTSU_TAP_SYNTHESIS": mode.rawValue]), mode)
        }
        XCTAssertEqual(TapSynthesisMode.allCases.map(\.rawValue), ["public", "hid", "inApp"])
    }

    internal func testAnUnknownValueIsRefusedByName() {
        for raw in ["eventPath", "eventpath", "", "fast", "PUBLIC"] {
            XCTAssertThrowsError(try TapSynthesisMode.from(environment: ["BAJUTSU_TAP_SYNTHESIS": raw])) { error in
                let message: String = "\(error)"
                XCTAssertTrue(message.contains("BAJUTSU_TAP_SYNTHESIS=\(raw) is not a tap synthesis mode"), message)
                XCTAssertTrue(message.contains("public, hid, inApp"), message)
            }
        }
    }

    internal func testEveryFastModeSendsTheTipScrimTapThroughXCUITest() {
        let scrim: String = TapSynthesisMode.tipDismissRegionID
        XCTAssertEqual(scrim, "PopoverDismissRegion")
        for mode in [TapSynthesisMode.hid, .inApp] {
            XCTAssertFalse(mode.takesOwnRoute(forHandleTapOn: scrim), "\(mode)")
            XCTAssertTrue(mode.takesOwnRoute(forHandleTapOn: "stable.refresh"), "\(mode)")
            XCTAssertTrue(mode.takesOwnRoute(forHandleTapOn: nil), "\(mode)")
        }
        for identifier in [scrim, "stable.refresh", nil] {
            XCTAssertFalse(TapSynthesisMode.public.takesOwnRoute(forHandleTapOn: identifier))
        }
    }

    internal func testTheServerAnswersHealthWithTheModeItWasStartedWith() throws {
        let server = RunnerServer(provider: FakeElementProvider(), tapSynthesis: .hid)
        let port: UInt16 = try server.start()
        defer { server.stop() }
        let url: URL = try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)/health"))
        let data: Data = try Data(contentsOf: url)
        let body: JSONObject = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? JSONObject)
        XCTAssertEqual(body["tapSynthesis"] as? String, "hid")
        XCTAssertEqual(body["status"] as? String, "ready")
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
