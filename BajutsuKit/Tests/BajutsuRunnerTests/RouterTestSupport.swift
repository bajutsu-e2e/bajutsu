import Foundation
import XCTest

@testable import BajutsuRunner

internal func makeRouter() -> Router {
    makeRouter(FakeElementProvider())
}

internal func makeRouter(_ provider: FakeElementProvider) -> Router {
    Router(provider: provider)
}

internal func parseJSON(_ response: HTTPResponse) -> JSONObject? {
    try? JSONSerialization.jsonObject(with: response.body) as? JSONObject
}

internal func extractHandle(from router: Router) throws -> String {
    let response: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
    let elements: [[String: Any]] = try XCTUnwrap(parseJSON(response)?["elements"] as? [JSONObject])
    return try XCTUnwrap(elements.first?["handle"] as? String)
}
