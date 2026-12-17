/// One element of a tokenized `fnmatch` pattern.
internal enum GlobToken {
    case any
    case anyChar
    case literal(UInt32)
    case never
    case set(negated: Bool, singles: [UInt32], ranges: [ClosedRange<UInt32>])
    case star
}
