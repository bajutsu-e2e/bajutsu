import Foundation
import XCTest

@testable import BajutsuRunner

/// The OpenAPI contract must describe the runner the Python driver already talks to, not a redesign of it.
///
/// These tests decode the exact JSON `bajutsu/common/drivers/xcuitest/xcuitest_driver.py` sends today into the
/// generated request types. `APIHandlerReplyTests` pins the reply side.
internal final class ContractConformanceTests: XCTestCase {
    private let decoder = JSONDecoder()

    // MARK: - Requests: the generated types must accept what the driver sends

    /// Each literal below is the body `bajutsu/common/drivers/xcuitest/xcuitest_driver.py` builds today.
    ///
    /// Decoding them into the generated request types is what proves the schema did not tighten the
    /// contract under the shipping driver.
    internal func testGeneratedRequestTypesDecodeTheDriversBodies() throws {
        let tap: Components.Schemas.TapRequest = try self.decoder.decode(
            Components.Schemas.TapRequest.self,
            from: Data(#"{"handle": "h1"}"#.utf8)
        )
        XCTAssertEqual(tap.handle, "h1")
        XCTAssertNil(tap.point)

        let doubleTap: Components.Schemas.TapRequest = try self.decoder.decode(
            Components.Schemas.TapRequest.self,
            from: Data(#"{"handle": "h1", "taps": 2}"#.utf8)
        )
        XCTAssertEqual(doubleTap.taps, 2)

        let longPress: Components.Schemas.TapRequest = try self.decoder.decode(
            Components.Schemas.TapRequest.self,
            from: Data(#"{"handle": "h1", "duration": 1.5}"#.utf8)
        )
        XCTAssertEqual(longPress.duration, 1.5)

        let pointTap: Components.Schemas.TapRequest = try self.decoder.decode(
            Components.Schemas.TapRequest.self,
            from: Data(#"{"point": [12.5, 34.0]}"#.utf8)
        )
        XCTAssertEqual(pointTap.point, [12.5, 34.0])
        XCTAssertNil(pointTap.handle)

        let hittable: Components.Schemas.HandleRequest = try self.decoder.decode(
            Components.Schemas.HandleRequest.self,
            from: Data(#"{"handle": "h1"}"#.utf8)
        )
        XCTAssertEqual(hittable.handle, "h1")

        let pinch: Components.Schemas.GestureRequest = try self.decoder.decode(
            Components.Schemas.GestureRequest.self,
            from: Data(#"{"handle": "h1", "kind": "pinch", "scale": 2.0}"#.utf8)
        )
        XCTAssertEqual(pinch.kind, .pinch)
        XCTAssertEqual(pinch.scale, 2.0)

        let rotate: Components.Schemas.GestureRequest = try self.decoder.decode(
            Components.Schemas.GestureRequest.self,
            from: Data(#"{"handle": "h1", "kind": "rotate", "radians": 1.57}"#.utf8)
        )
        XCTAssertEqual(rotate.kind, .rotate)

        try self.assertDecodesTheDriversEditingBodies()

        // `/app/leave`, `/systemAlert/query`, and `/notificationBanner/query` are sent an empty
        // object, not an absent body, so the schema has to accept `{}`.
        XCTAssertNoThrow(
            try self.decoder.decode(Components.Schemas.EmptyRequest.self, from: Data("{}".utf8))
        )
    }

    // MARK: - Helpers

    private func assertDecodesTheDriversEditingBodies() throws {
        let drag: Components.Schemas.DragRequest = try self.decoder.decode(
            Components.Schemas.DragRequest.self,
            from: Data(#"{"from": [1.0, 2.0], "to": [3.0, 4.0]}"#.utf8)
        )
        XCTAssertEqual(drag.from, [1, 2])
        XCTAssertEqual(drag.to, [3, 4])

        let type: Components.Schemas.TypeRequest = try self.decoder.decode(
            Components.Schemas.TypeRequest.self,
            from: Data(#"{"text": "hello"}"#.utf8)
        )
        XCTAssertEqual(type.text, "hello")

        let delete: Components.Schemas.DeleteTextRequest = try self.decoder.decode(
            Components.Schemas.DeleteTextRequest.self,
            from: Data(#"{"count": 3}"#.utf8)
        )
        XCTAssertEqual(delete.count, 3)

        let press: Components.Schemas.PressKeyRequest = try self.decoder.decode(
            Components.Schemas.PressKeyRequest.self,
            from: Data(#"{"key": "Escape", "count": 2}"#.utf8)
        )
        XCTAssertEqual(press.key, "Escape")
        XCTAssertEqual(press.count, 2)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
