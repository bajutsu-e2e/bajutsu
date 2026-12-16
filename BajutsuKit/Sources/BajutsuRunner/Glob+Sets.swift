extension Glob {
    /// Past a range's hyphen, the next hyphen that can form a range is at least this far on.
    private static let rangeStride: Int = 3
    /// The `!` and the first member of the set.
    private static let negatedSkip: Int = 2

    /// The body of the `[` branch of `fnmatch._translate`, for `pattern[start..<end]`.
    internal static func setToken(_ pattern: [UInt32], _ start: Int, _ end: Int) -> GlobToken {
        var chunks: [[UInt32]] = Self.chunks(pattern, start, end)
        let flat = Array(chunks.joined(separator: [Self.hyphen]))
        if flat.isEmpty {
            return .never
        }
        if flat == [Self.bang] {
            return .anyChar
        }
        var negated: Bool = false
        if chunks[0].first == Self.bang {
            negated = true
            chunks[0].removeFirst()
        }
        // Adjacent chunks were joined by a range-forming hyphen: the last scalar of one chunk and
        // the first of the next bound a range; every other scalar (a hyphen included) is literal.
        var singles: [UInt32] = []
        var ranges: [ClosedRange<UInt32>] = []
        for (index, chunk) in chunks.enumerated() {
            var body: ArraySlice<UInt32> = chunk[...]
            if index > 0, let low = chunks[index - 1].last, let high = body.first {
                // A reversed range the merge pass missed makes CPython's `re.compile` raise; here it
                // matches nothing rather than trapping.
                if low <= high {
                    ranges.append(low...high)
                }
                body = body.dropFirst()
            }
            if index < chunks.count - 1, !body.isEmpty {
                body = body.dropLast()
            }
            singles.append(contentsOf: body)
        }
        return .set(negated: negated, singles: singles, ranges: ranges)
    }

    /// The set body split at its range-forming hyphens, with empty ranges removed.
    private static func chunks(_ pattern: [UInt32], _ start: Int, _ end: Int) -> [[UInt32]] {
        guard pattern[start..<end].contains(Self.hyphen) else {
            return [Array(pattern[start..<end])]
        }
        var chunks: [[UInt32]] = []
        var chunkStart: Int = start
        // Past a leading `!` and the first member, which cannot open a range.
        var search: Int = pattern[start] == Self.bang ? start + Self.negatedSkip : start + 1
        while search < end, let hyphenAt = pattern[search..<end].firstIndex(of: Self.hyphen) {
            chunks.append(Array(pattern[chunkStart..<hyphenAt]))
            chunkStart = hyphenAt + 1
            search = hyphenAt + Self.rangeStride
        }
        let chunk = Array(pattern[chunkStart..<end])
        if chunk.isEmpty {
            chunks[chunks.count - 1].append(Self.hyphen)
        } else {
            chunks.append(chunk)
        }
        var later: Int = chunks.count - 1
        while later > 0 {
            // CPython would raise IndexError on an emptied chunk here; an emptied chunk is
            // left as-is instead.
            if let low = chunks[later - 1].last, let high = chunks[later].first, low > high {
                chunks[later - 1] = Array(chunks[later - 1].dropLast()) + Array(chunks[later].dropFirst())
                chunks.remove(at: later)
            }
            later -= 1
        }
        return chunks
    }
}
