/// The status codes the runner's server writes.
internal enum HTTPStatusCode {
    internal static let success: Int = 200
    internal static let badRequest: Int = 400
    internal static let unauthorized: Int = 401
    internal static let notFound: Int = 404
    internal static let internalServerError: Int = 500
}
