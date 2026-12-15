import XCTest
@testable import BajutsuRunner

/// The executor's own enums mirror the contract's generated ones (BE-0409); a case added to one side
/// alone would otherwise turn into a rejected request or a mislabelled status at run time.
final class ExecutorEnumMirrorTests: XCTestCase {
    func testEveryStepStatusIsOneTheContractNames() {
        let wire = Set(Components.Schemas.ScenarioStepResult.statusPayload.allCases.map(\.rawValue))
        let executor: [StepStatus] = [.ok, .stale, .timeout, .failed, .notFound, .notHittable, .valueNotFound]
        XCTAssertEqual(Set(executor.map(\.rawValue)), wire)
        for status in executor {
            XCTAssertEqual(ScenarioEndpoint.wireStatus(status).rawValue, status.rawValue)
        }
    }

    func testEveryWaitModeIsOneTheExecutorRuns() {
        for mode in Components.Schemas.WaitRequest.modePayload.allCases {
            XCTAssertNotNil(WaitSpec.Mode(rawValue: mode.rawValue), mode.rawValue)
        }
    }

    func testEveryAssertKindIsOneTheExecutorRuns() {
        for kind in Components.Schemas.AssertRequest.kindPayload.allCases {
            XCTAssertNotNil(AssertSpec.Kind(rawValue: kind.rawValue), kind.rawValue)
        }
    }
}
