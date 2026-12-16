/// Why a selector did not resolve to exactly one element; mirrors the host's `ElementNotFound` and
/// `AmbiguousSelector`.
public enum SelectorFailure: Error, Equatable {
    /// More than one element matched.
    case ambiguous(count: Int)
    /// The pattern in `labelMatches` is not one this resolver can evaluate.
    case invalidPattern(String)
    /// No element matched, or `index` fell outside the matches.
    case notFound(String)
}
