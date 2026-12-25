/// Which of the collector's two report streams a payload belongs to.
internal enum ReportStream: Equatable {
    case exchange
    case transition

    /// The path under the collector URL this stream posts to; nil for the collector URL itself.
    internal var path: String? {
        switch self {
        case .exchange:
            nil

        case .transition:
            "transitions"
        }
    }
}
