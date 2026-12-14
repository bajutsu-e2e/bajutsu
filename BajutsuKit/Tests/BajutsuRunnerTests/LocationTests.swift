import XCTest

@testable import BajutsuRunner

/// `/location` (BE-0475) exercised against a fake `ElementProviding` conformer: each provider outcome becomes its own
/// reply status, and an out-of-range coordinate answers 400 without reaching it.
internal final class LocationTests: XCTestCase {
    private enum UnexpectedShape: Error { case output }

    private func status(_ reply: Components.Schemas.LocationReply) throws -> String? {
        let object: Any = try JSONSerialization.jsonObject(with: JSONEncoder().encode(reply))
        return (object as? JSONObject)?["status"] as? String
    }

    private func set(_ provider: FakeElementProvider, _ lat: Double, _ lon: Double) async throws
        -> Operations.setLocation.Output
    {
        try await APIHandler(provider: provider).setLocation(.init(body: .json(.init(lat: lat, lon: lon))))
    }

    internal func testSetLocationHandsTheCoordinateToTheProviderAndReportsOk() async throws {
        let provider = FakeElementProvider()
        guard case .ok(let success) = try await self.set(provider, 35.6812, 139.7671),
            case .json(let body) = success.body
        else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(try self.status(body), "ok")
        XCTAssertEqual(provider.locationCalls, [[35.6812, 139.7671]])
    }

    internal func testUnsupportedKeepsItsOwnStatusOnBothRoutes() async throws {
        let provider = FakeElementProvider()
        provider.locationResult = .unsupported
        guard case .ok(let setOk) = try await self.set(provider, 0, 0), case .json(let setBody) = setOk.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(try self.status(setBody), "unsupported")
        let cleared: Operations.clearLocation.Output = try await APIHandler(provider: provider).clearLocation(.init())
        guard case .ok(let clearOk) = cleared, case .json(let clearBody) = clearOk.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(try self.status(clearBody), "unsupported")
        XCTAssertEqual(provider.locationCalls, [[0, 0], nil])
    }

    internal func testARaisedAssignmentIsAnErrorRatherThanUnsupported() async throws {
        let provider = FakeElementProvider()
        provider.locationResult = .failed
        guard case .ok(let success) = try await self.set(provider, 1, 2), case .json(let body) = success.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(try self.status(body), "error")
    }

    internal func testClearLocationAssignsNil() async throws {
        let provider = FakeElementProvider()
        let cleared: Operations.clearLocation.Output = try await APIHandler(provider: provider).clearLocation(.init())
        guard case .ok(let success) = cleared, case .json(let body) = success.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(try self.status(body), "ok")
        XCTAssertEqual(provider.locationCalls, [nil])
    }

    internal func testOutOfRangeCoordinatesAnswer400WithoutReachingTheProvider() async throws {
        let provider = FakeElementProvider()
        let cases: [(Double, Double)] = [
            (90.5, 0.0), (-91.0, 0.0), (0.0, 180.5), (0.0, -181.0),
            (Double.nan, 0.0), (0.0, Double.infinity), (-Double.infinity, 0.0),
        ]
        for (lat, lon) in cases {
            guard case .badRequest = try await self.set(provider, lat, lon) else {
                XCTFail("(\(lat), \(lon)) should answer 400")
                continue
            }
        }
        XCTAssertEqual(provider.locationCalls, [])
    }

    internal func testTheBoundaryCoordinatesAreAccepted() async throws {
        let provider = FakeElementProvider()
        for (lat, lon) in [(90.0, 180.0), (-90.0, -180.0)] {
            guard case .ok = try await self.set(provider, lat, lon) else {
                XCTFail("(\(lat), \(lon)) should be accepted")
                continue
            }
        }
        XCTAssertEqual(provider.locationCalls, [[90, 180], [-90, -180]])
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
