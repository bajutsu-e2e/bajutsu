import Foundation
import XCTest

@testable import BajutsuRunner

/// The legacy reply for *method* and *path*, as a JSON object.
internal func legacy(
    _ method: String,
    _ path: String,
    provider: FakeElementProvider,
    body: JSONObject?
) throws -> JSONObject {
    let data: Data? = try body.map { try JSONSerialization.data(withJSONObject: $0) }
    let response: HTTPResponse = Router(provider: provider).handle(
        HTTPRequest(method: method, path: path, body: data)
    )
    return try XCTUnwrap(
        JSONSerialization.jsonObject(with: response.body) as? JSONObject,
        "legacy \(method) \(path) did not return a JSON object"
    )
}

/// The legacy reply to a request that carries no body.
internal func legacy(_ method: String, _ path: String, provider: FakeElementProvider) throws -> JSONObject {
    try legacy(method, path, provider: provider, body: nil)
}

/// The generated reply for the same operation, encoded back to JSON so the two are comparable.
internal func generated<T: Encodable>(_ value: T) throws -> JSONObject {
    let encoder = JSONEncoder()
    return try XCTUnwrap(
        JSONSerialization.jsonObject(with: encoder.encode(value)) as? JSONObject
    )
}

private func canonical(_ object: JSONObject) -> String? {
    (try? JSONSerialization.data(withJSONObject: object, options: .sortedKeys))
        .map { String(bytes: $0, encoding: .utf8) ?? "" }
}

// The default arguments capture the caller's location, so a failure points at it.
/// Sorted-key serialization is deep and order-independent.
///
/// That is exactly the comparison the wire contract calls for.
internal func assertSame(
    _ lhs: JSONObject,
    _ rhs: JSONObject,
    _ what: String,
    file: StaticString = #filePath,  // swiftlint:disable:this discouraged_default_parameter
    line: UInt = #line  // swiftlint:disable:this discouraged_default_parameter
) {
    XCTAssertEqual(
        canonical(lhs),
        canonical(rhs),
        "\(what): generated reply differs from the legacy one",
        file: file,
        line: line
    )
}

/// The tap reply without the interruption-drain fold.
///
/// `Router` never gains that fold (BE-0407 Unit 6), a deliberate difference the wire-shape parity below is not
/// testing for. `TapDrainFoldTests` is where the fold itself is pinned.
internal func withoutDrainFold(_ payload: JSONObject) -> JSONObject {
    var payload: JSONObject = payload
    payload["labels"] = nil
    payload["unmatched"] = nil
    payload["banners"] = nil
    payload["tappedAlerts"] = nil
    payload["tappedSurfaces"] = nil
    payload["unidentified"] = nil
    payload["gaveUp"] = nil
    payload["tappedSynthesisIds"] = nil
    payload["bannerSynthesisIds"] = nil
    return payload
}

internal func elementProvider(_ snapshots: [ElementSnapshot]) -> FakeElementProvider {
    let provider = FakeElementProvider()
    provider.elementsToReturn = snapshots
    return provider
}

internal func firstHandle(_ handler: APIHandler) async throws -> String {
    let out: Operations.queryElements.Output = try await handler.queryElements(.init())
    guard case .ok(let success) = out, case .json(let payload) = success.body,
        let handle = payload.elements.first?.handle
    else { throw ParityFixtures.ShapeError.shape }
    return handle
}

internal func legacyFirstHandle(_ router: Router) throws -> String {
    let response: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
    let json: JSONObject = try XCTUnwrap(JSONSerialization.jsonObject(with: response.body) as? JSONObject)
    let elements: [JSONObject] = try XCTUnwrap(json["elements"] as? [JSONObject])
    return try XCTUnwrap(elements.first?["handle"] as? String)
}
