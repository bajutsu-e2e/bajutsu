/// `fnmatch.fnmatchcase` evaluated directly over Unicode scalars (Python's code points) instead of
/// through a translated regex: the set parsing follows CPython 3.13's `fnmatch._translate`
/// step for step, including its range-chunking and empty-range removal.
internal enum Glob {
    private static let star = UInt32(UInt8(ascii: "*"))
    private static let question = UInt32(UInt8(ascii: "?"))
    private static let openBracket = UInt32(UInt8(ascii: "["))
    private static let closeBracket = UInt32(UInt8(ascii: "]"))
    internal static let bang = UInt32(UInt8(ascii: "!"))
    internal static let hyphen = UInt32(UInt8(ascii: "-"))

    internal static func matches(_ text: String, _ pattern: String) -> Bool {
        Self.match(scalars(text)[...], Self.tokenize(scalars(pattern))[...])
    }

    private static func match(_ text: ArraySlice<UInt32>, _ pattern: ArraySlice<GlobToken>) -> Bool {
        guard let first = pattern.first else {
            return text.isEmpty
        }
        if case .star = first {
            let rest: ArraySlice<GlobToken> = pattern.dropFirst()
            var tail: ArraySlice<UInt32> = text
            while true {
                if Self.match(tail, rest) {
                    return true
                }
                if tail.isEmpty {
                    return false
                }
                tail = tail.dropFirst()
            }
        }
        guard let scalar = text.first, Self.accepts(first, scalar) else {
            return false
        }
        return Self.match(text.dropFirst(), pattern.dropFirst())
    }

    private static func accepts(_ token: GlobToken, _ scalar: UInt32) -> Bool {
        switch token {
        case .star, .any, .anyChar:
            return true

        case .never:
            return false

        case .literal(let literal):
            return literal == scalar

        // swift-format's `UseLetInEveryBoundCaseVariable` requires the `let` on each binding.
        // swiftlint:disable:next pattern_matching_keywords
        case .set(let negated, let singles, let ranges):
            let hit: Bool = singles.contains(scalar) || ranges.contains { $0.contains(scalar) }
            return hit != negated
        }
    }

    private static func tokenize(_ pattern: [UInt32]) -> [GlobToken] {
        var out: [GlobToken] = []
        var position: Int = 0
        let end: Int = pattern.count
        while position < end {
            let scalar: UInt32 = pattern[position]
            position += 1
            if scalar == Self.star {
                if case .star? = out.last {
                    continue
                }
                out.append(.star)
            } else if scalar == Self.question {
                out.append(.any)
            } else if scalar == Self.openBracket {
                if let close = Self.setEnd(pattern, from: position) {
                    out.append(Self.setToken(pattern, position, close))
                    position = close + 1
                } else {
                    out.append(.literal(Self.openBracket))
                }
            } else {
                out.append(.literal(scalar))
            }
        }
        return out
    }

    /// The position of the `]` that closes the set opening before *start*, nil when none does.
    private static func setEnd(_ pattern: [UInt32], from start: Int) -> Int? {
        var close: Int = start
        let end: Int = pattern.count
        if close < end, pattern[close] == Self.bang {
            close += 1
        }
        if close < end, pattern[close] == Self.closeBracket {
            close += 1
        }
        while close < end, pattern[close] != Self.closeBracket {
            close += 1
        }
        return close >= end ? nil : close
    }
}
