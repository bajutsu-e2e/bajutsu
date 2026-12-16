/// One operation compared across both implementations.
internal struct DragCase {
    internal let name: String
    internal let path: String
    internal let body: JSONObject
    internal let run: () async throws -> JSONObject
}
